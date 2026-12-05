"""Real browser regression checks with offline, disposable Git repositories.

Run: python tests/browser_smoke.py
Screenshots: build/verification/
"""

import json
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server, WSGIRequestHandler

from dashboard.web import create_app
from tests.helpers import git, repository, cleanup_fixture, wait_tasks


class QuietHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


def fixture(parent):
    primary = repository(parent, "git-folder-dashboard")
    (primary / "app.py").write_text('from dashboard.cli import main\n\nif __name__ == "__main__":\n    raise SystemExit(main())\n' + "".join("# Workspace check {0}\n".format(index) for index in range(80)), encoding="utf-8")
    (primary / "README.md").write_text("# Git Folder Dashboard\n\nA clear view of every repository.\n", encoding="utf-8")
    git(primary, "add", "README.md")
    (primary / "src").mkdir()
    (primary / "src" / "workspace.py").write_text("# Stable repository identities\n", encoding="utf-8")
    design = repository(parent, "design-system")
    remote = Path(parent).parent / (Path(parent).name + "-remote.git")
    remote.mkdir()
    git(remote, "init", "--bare", "--quiet")
    git(design, "remote", "add", "origin", str(remote))
    git(design, "push", "-u", "origin", "main")
    (design / "README.md").write_text("# New tokens\n", encoding="utf-8")
    git(design, "add", ".")
    git(design, "commit", "--quiet", "-m", "Update tokens")
    broken = repository(parent, "api-gateway")
    git(broken, "remote", "add", "origin", str(Path(parent).parent / "nonexistent-dashboard-test-remote.git"))
    repository(parent, "website")
    docs = repository(parent, "product-docs")
    (docs / "README.md").write_text("# Documentation updates\n", encoding="utf-8")
    (Path(parent) / "assets").mkdir()
    return primary, remote


def workspace_tasks(snapshot):
    return [task for task in snapshot["tasks"] if task["generation"] == snapshot["generation"]]


def completed_task(app, task_id):
    return next(task for task in wait_tasks(app.extensions["tasks"]) if task["id"] == task_id)


def main():
    temporary = tempfile.mkdtemp(prefix="gfd-browser-")
    remote = None
    app = None
    server = None
    errors = []
    output = ROOT / "build" / "verification"
    output.mkdir(parents=True, exist_ok=True)
    try:
        primary, remote = fixture(temporary)
        app = create_app({"DEFAULT_WORKSPACES": [temporary], "BASE_PATH": "/git"})
        server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = "http://127.0.0.1:{0}/git/".format(server.server_port)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
            paused_path = json.dumps(str(Path(temporary) / "api-gateway"))
            context.add_init_script(f"""
                localStorage.setItem('gfd.language', '\"zh\"');
                localStorage.setItem('gfd.theme', '\"light\"');
                if (localStorage.getItem('gfd.pausedRepoPaths') === null)
                    localStorage.setItem('gfd.pausedRepoPaths', JSON.stringify([{paused_path}]));
            """)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            fetch_requests = []
            page.on("request", lambda request: fetch_requests.append(request.url) if request.url.endswith("/fetch") else None)
            with page.expect_response("**/api/workspace") as startup:
                page.goto(url)
            assert [task["fetch_remote"] for task in workspace_tasks(startup.value.json())] == [False]
            expect(page.locator(".repo-table tbody tr")).to_have_count(5, timeout=20000)
            page.wait_for_function("async () => { const data = await (await fetch('/git/api/state')).json(); return data.tasks.length && data.tasks.every(task => task.status !== 'running'); }", timeout=20000)
            expect(page.locator(".repo-table tbody tr").filter(has_text="git-folder-dashboard")).to_contain_text("3 个文件", timeout=10000)
            expect(page.locator("#statusRight")).to_contain_text("完成 5/5", timeout=10000)
            expect(page.locator("#repoList")).to_contain_text("api-gateway")
            page.screenshot(path=str(output / "overview.png"), full_page=True)

            sync_filter = page.locator('#repoFilters [data-filter="sync"]')
            expect(sync_filter).to_have_text("待推送/拉取")
            sync_filter.click()
            expect(page.locator(".repo-table tbody tr")).to_have_count(1)
            expect(page.locator(".repo-table tbody tr")).to_contain_text("design-system")
            page.locator('.stat-card[data-filter="pull"]').click()
            expect(sync_filter).not_to_have_class("active")
            page.locator('#repoFilters [data-filter="all"]').click()

            page.locator('#repoList button[data-action="select-repo"]').filter(has_text="git-folder-dashboard").click()
            expect(page.locator("#repoHeader h1")).to_have_text("git-folder-dashboard")
            page.wait_for_function("!document.querySelector('#commitButton').disabled")
            page.locator("#commitMessage").fill("Keep this draft while refreshing")
            page.locator('#changesList [data-action="preview"][data-path="app.py"]').click()
            expect(page.locator("#diffContent")).to_contain_text("dashboard.cli")
            page.locator("#themeButton").click()
            expect(page.locator("#commitMessage")).to_have_value("Keep this draft while refreshing")
            page.screenshot(path=str(output / "repository-dark.png"), full_page=True)
            page.locator("#themeButton").click()

            page.locator("#diffContent").evaluate("node => { node.scrollTop = 300; }")
            page.locator("#commitMessage").evaluate("node => { node.focus(); node.setSelectionRange(3, 7); }")
            (primary / "src" / "external-change.py").write_text("# Modified in an editor\n", encoding="utf-8")
            page.evaluate("""() => {
                const originalFetch = window.fetch;
                window.fetch = async (...args) => {
                    const response = await originalFetch(...args);
                    if (String(args[0]).endsWith('/refresh')) {
                        await new Promise(resolve => { window.releaseLocalRefresh = resolve; });
                        window.fetch = originalFetch;
                    }
                    return response;
                };
            }""")
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            page.wait_for_function("typeof window.releaseLocalRefresh === 'function'")
            assert page.locator("#commitButton").is_enabled(), "Background local refresh disabled the commit button"
            expect(page.locator("#repoHeader .task-label")).to_have_count(0)
            page.evaluate("window.releaseLocalRefresh()")
            expect(page.locator('#changesList [data-path="src/external-change.py"][data-action="preview"]')).to_be_visible(timeout=15000)
            expect(page.locator("#commitMessage")).to_have_value("Keep this draft while refreshing")
            assert page.evaluate("document.activeElement.id === 'commitMessage' && document.activeElement.selectionStart === 3")
            assert page.locator("#diffContent").evaluate("node => node.scrollTop >= 250"), "Diff scroll was lost during refresh"
            page.locator("#diffContent").evaluate("node => { node.scrollTop = 0; }")
            page.screenshot(path=str(output / "repository.png"), full_page=True)

            # A slow response for an older selection cannot replace the new preview.
            page.evaluate("""() => {
                window.originalFetch = window.fetch;
                window.fetch = async (...args) => {
                    const response = await window.originalFetch(...args);
                    let body;
                    try { body = JSON.parse(args[1]?.body || '{}'); } catch {}
                    if (String(args[0]).endsWith('/files/preview') && body?.path === 'app.py') {
                        const contents = await response.text();
                        await new Promise(resolve => setTimeout(resolve, 700));
                        return new Response(contents, {status: response.status, headers: response.headers});
                    }
                    return response;
                };
            }""")
            page.locator('#changesList [data-action="preview"][data-path="app.py"]').click()
            page.wait_for_timeout(150)
            page.locator('#changesList [data-action="preview"][data-path="src/workspace.py"]').click()
            expect(page.locator("#diffContent")).to_contain_text("Stable repository identities")
            page.wait_for_timeout(800)
            expect(page.locator("#diffToolbar")).to_contain_text("src/workspace.py")
            expect(page.locator("#diffContent")).to_contain_text("Stable repository identities")
            page.evaluate("window.fetch = window.originalFetch")

            page.route("**/api/state", lambda route: route.abort())
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(page.locator("#connectionNotice")).to_be_visible(timeout=15000)
            expect(page.locator("#commitMessage")).to_have_value("Keep this draft while refreshing")
            page.unroute("**/api/state")
            page.locator('[data-action="reconnect"]').click()
            expect(page.locator("#connectionNotice")).to_be_hidden(timeout=15000)

            hook = primary / ".git" / "test-hooks" / "pre-commit"
            hook.parent.mkdir()
            hook.write_text("#!/bin/sh\necho 'Test hook: rejected commit' >&2\nexit 1\n", encoding="utf-8")
            hook.chmod(0o755)
            page.locator("#commitButton").click()
            expect(page.locator("#commitError")).to_be_visible(timeout=15000)
            expect(page.locator("#commitError")).to_contain_text("Test hook: rejected commit")
            expect(page.locator("#commitMessage")).to_have_value("Keep this draft while refreshing")
            expect(page.locator("#repoNotice")).to_be_hidden()
            hook.unlink()
            page.locator("#commitMessage").fill("Updated message after failure")
            page.locator('#commitError [data-action="retry-action"]').click()
            expect(page.locator("#commitMessage")).to_have_value("", timeout=15000)
            assert git(primary, "log", "-1", "--format=%s").strip() == "Updated message after failure"
            assert git(primary, "show", "HEAD:app.py").startswith("def hello")
            expect(page.locator('#changesList [data-action="preview"][data-path="app.py"]')).to_be_visible()

            broken_repo = page.locator('#repoList button[data-action="select-repo"]').filter(has_text="api-gateway")
            fetch_button = page.locator('#repoToolbar [data-action="fetch"]')
            pull_button = page.locator('#repoToolbar [data-action="pull"]')
            sync_button = page.locator('#repoToolbar [data-action="toggle-sync"]')
            with page.expect_response("**/api/repos/*/refresh"):
                broken_repo.click()
            repo_id = broken_repo.get_attribute("data-id")
            expect(sync_button).to_have_count(0)
            expect(fetch_button).to_have_text("抓取远端")
            expect(fetch_button.locator("use")).to_have_attribute("href", "#i-fetch")
            expect(fetch_button).to_be_enabled()
            expect(pull_button).to_have_text("拉取到本地")
            expect(pull_button.locator("use")).to_have_attribute("href", "#i-down")
            expect(pull_button).to_be_disabled()
            expect(page.locator("#repoHeader")).not_to_contain_text("已暂停抓取")
            expect(page.locator("#repoNotice")).to_be_hidden()
            assert not fetch_requests, "Repository selection requested a fetch in manual mode"
            fetch_button.click()
            expect(page.locator("#repoNotice")).to_be_visible(timeout=15000)
            expect(page.locator("#repoNotice")).to_contain_text("远端抓取失败")
            page.locator("#tasksButton").click()
            expect(page.locator("#taskDrawer")).to_be_visible()
            expect(page.locator("#taskList")).to_contain_text("api-gateway")
            expect(page.locator('#taskList [data-action="toggle-sync"]')).to_have_count(0)
            expect(page.locator("#taskList")).not_to_contain_text("暂停抓取")
            expect(page.locator(f'#taskList [data-action="retry-task"][data-id="{repo_id}"]')).to_be_visible()
            page.screenshot(path=str(output / "tasks.png"), full_page=True)
            page.locator("#closeTasks").click()

            # Manual batches can attempt a repository with a saved automatic-fetch pause.
            with page.expect_response("**/api/workspace/refresh") as batch_fetch:
                page.locator("#fetchAll").click()
            task = batch_fetch.value.json()["task"]
            assert task["fetch_remote"]
            result = next(item for item in completed_task(app, task["id"])["items"] if item["repo_id"] == repo_id)
            assert result["status"] == "error", "Manual batch skipped the repository with a saved pause"

            # Multiple roots, including same-name repositories, can be added and removed in the UI.
            extra = Path(temporary) / "another-workspace"
            extra.mkdir()
            extra_repo = repository(extra, "git-folder-dashboard")
            page.locator("#workspaceButton").click()
            page.locator("#pathInput").fill(str(extra))
            page.locator("#addPathButton").click()
            expect(page.locator(".workspace-root-row")).to_have_count(2)
            with page.expect_response("**/api/workspace") as scan:
                page.locator("#scanButton").click()
            assert [task["fetch_remote"] for task in workspace_tasks(scan.value.json())] == [False]
            expect(page.locator(".repo-table tbody tr")).to_have_count(6, timeout=20000)
            expect(page.locator("#workspaceName")).to_have_text("2 个目录")
            page.locator("#rootFilter").select_option(str(extra))
            expect(page.locator('#repoList button[data-action="select-repo"]')).to_have_count(1)
            page.locator('#repoList button[data-action="select-repo"]').click()
            expect(page.locator("#repoHeader .repo-path")).to_have_text(str(extra_repo))
            page.locator("#rootFilter").select_option("")
            page.wait_for_function("async () => (await (await fetch('/git/api/state')).json()).tasks.every(task => task.status !== 'running')")
            page.screenshot(path=str(output / "multiple-roots.png"), full_page=True)
            page.locator("#workspaceButton").click()
            page.locator('[data-action="remove-workspace-root"][data-index="1"]').click()
            page.locator("#scanButton").click()
            expect(page.locator(".repo-table tbody tr")).to_have_count(5, timeout=20000)

            # Tree expansion is retained across refreshes; folder staging affects only that subtree.
            nested = primary / "src" / "components" / "deep" / "文件.txt"
            nested.parent.mkdir(parents=True)
            nested.write_text("Nested tree preview", encoding="utf-8")
            page.locator('#repoList button[data-action="select-repo"]').filter(has_text="git-folder-dashboard").click()
            leaf = page.locator('#changesList [data-action="preview"][data-scope="untracked"][data-path="src/components/deep/文件.txt"]')
            expect(leaf).to_be_visible(timeout=15000)
            leaf.click()
            expect(page.locator("#diffContent")).to_contain_text("Nested tree preview")
            folder = page.locator('[data-action="toggle-directory"][data-scope="untracked"][data-path="src/components"]')
            folder.focus()
            page.keyboard.press("Enter")
            expect(leaf).to_have_count(0)
            expect(folder).to_be_focused()
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(folder).to_have_attribute("aria-expanded", "false")
            page.keyboard.press("Enter")
            expect(leaf).to_be_visible()
            expect(folder).to_be_focused()
            page.locator('[data-action="bulk"][data-scope="untracked"][data-directory="src/components"]').click()
            staged_leaf = page.locator('#changesList [data-action="preview"][data-scope="staged"][data-path="src/components/deep/文件.txt"]')
            expect(staged_leaf).to_be_visible(timeout=15000)
            assert git(primary, "diff", "--cached", "--name-only").strip() == "src/components/deep/文件.txt"
            page.locator('[data-action="bulk"][data-scope="staged"][data-directory="src/components"]').click()
            expect(leaf).to_be_visible(timeout=15000)
            expect(staged_leaf).to_have_count(0)
            page.locator('[data-action="collapse-tree"]').click()
            expect(leaf).to_have_count(0)
            page.locator('[data-action="expand-tree"]').click()
            expect(leaf).to_be_visible()
            sibling = page.locator('#changesList [data-action="preview"][data-path="src/workspace.py"]')
            assert leaf.bounding_box()["y"] < sibling.bounding_box()["y"], "Nested rows should stack vertically"
            expect(page.locator("#toast")).to_be_hidden(timeout=6000)
            page.screenshot(path=str(output / "file-tree.png"), full_page=True)

            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(output / "mobile.png"), full_page=True)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Mobile page overflows horizontally"
            page.locator("#languageButton").click()
            expect(page.locator("#changesHeading")).to_contain_text("Changes")
            page.set_viewport_size({"width": 320, "height": 740})
            expect(sync_filter).to_have_text("To push / pull")
            expect(fetch_button).to_have_text("Fetch remote")
            expect(pull_button).to_have_text("Pull into branch")
            expect(fetch_button.locator("svg")).to_be_visible()
            expect(pull_button.locator("svg")).to_be_visible()
            page.locator('#repoToolbar summary[aria-label="More actions"]').click()
            for action in ("export", "import"):
                snapshot_action = page.locator(f'#repoToolbar [data-action="{action}"]')
                expect(snapshot_action).to_be_in_viewport(ratio=0.99)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Snapshot menu overflows at 320 px"

            # Automatic fetch honors the saved pause and can be resumed from the toolbar.
            app.config["SYNC_INTERVAL"] = 300
            page.set_viewport_size({"width": 1440, "height": 1000})
            page.reload()
            expect(page.locator("#syncPolicy")).to_contain_text("300")
            page.locator("#workspaceButton").click()
            with page.expect_response("**/api/workspace") as automatic_scan:
                page.locator("#scanButton").click()
            [task] = workspace_tasks(automatic_scan.value.json())
            assert task["fetch_remote"]
            expect(page.locator("#statusRight")).to_contain_text("完成 5/5", timeout=15000)
            result = next(item for item in completed_task(app, task["id"])["items"] if item["repo_id"] == repo_id)
            assert result["status"] == "paused", "Automatic scan ignored the saved pause"
            page.locator("#tasksButton").click()
            expect(page.locator(f'#taskList [data-action="toggle-sync"][data-id="{repo_id}"]')).to_have_text("恢复抓取")
            page.locator("#closeTasks").click()
            broken_repo.click()
            expect(sync_button).to_have_text("恢复抓取")
            expect(fetch_button).to_be_disabled()
            fetch_actions = page.locator("#repoToolbar .repo-fetch-actions")
            expect(fetch_actions.locator('[data-action="toggle-sync"]')).to_be_visible()
            expect(fetch_actions.locator('[data-action="fetch"]')).to_be_visible()
            with page.expect_response("**/api/repos/*/fetch") as resume_fetch:
                sync_button.click()
            expect(sync_button).to_have_text("暂停抓取")
            completed_task(app, resume_fetch.value.json()["task"]["id"])
            expect(fetch_button).to_be_enabled()
            page.locator("#overviewButton").click()
            with page.expect_response("**/api/repos/*/fetch") as automatic_fetch:
                broken_repo.click()
            completed_task(app, automatic_fetch.value.json()["task"]["id"])
            sync_button.click()
            expect(sync_button).to_have_text("恢复抓取")
            expect(fetch_button).to_be_disabled()
            assert page.evaluate("JSON.parse(localStorage.getItem('gfd.pausedRepoPaths')).some(path => path.endsWith('api-gateway'))")
            assert not errors, errors
            browser.close()
        print("Browser checks passed: manual and automatic fetch, multiple roots, duplicate names, pause/resume fetch, nested file trees, folder stage/unstage, workspace progress, drafts, scoped errors, themes, mobile, localization, subpath assets.")
        print("Screenshots: {0}".format(output))
    finally:
        if server:
            server.shutdown()
        if app:
            app.extensions["tasks"].close()
        cleanup_fixture(temporary)
        if remote:
            cleanup_fixture(remote)


if __name__ == "__main__":
    main()
