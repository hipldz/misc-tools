# Git Folder Dashboard

English | [中文](docs/README.zh-CN.md)

A local workspace for managing multiple Git repositories. See local changes and remote differences independently, stage exactly what you intend to commit, and follow background fetch progress without blocking the interface.

- Workspace overview, searchable repository list, changes, and file diffs
- Multiple parent folders or individual repositories in one workspace, with source filters and deduplication
- Collapsible file trees for staged, unstaged, and untracked files; stage or unstage a folder at once
- Local checks when opening a repository, returning to the window, and every 10 seconds while viewing it
- Initial local checks and optional background fetches, with per-repository progress and retry
- Pause an individual repository's fetch, stop its running process, and skip future fetches until resumed
- Independent local and remote timestamps; failed fetches preserve previous results and display an error
- Commits respect the index; **Stage all and commit** is a separate, explicit operation
- Inline errors, persistent commit drafts, light/dark themes, English/Chinese, and responsive layouts
- Working-tree snapshot export/import through the UI or CLI
- Optional Basic Auth, URL subpath hosting, periodic workspace fetch, and a Git HTTP proxy
- All interface resources are local; no CDN or frontend compilation is required

## Run from source

Use Python 3.12 or newer, with Git installed and available on `PATH`. Development and Windows packaging are verified with Python 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
.\.venv\Scripts\python.exe app.py --default-path D:\Workspace\Git
```

On Linux/macOS use `.venv/bin/python` instead. Default address: `http://127.0.0.1:8765`.

```powershell
# Fetch all repositories every five minutes; optional local proxy
python app.py --default-path D:\Workspace\Git --sync-interval 300 --git-proxy http://127.0.0.1:7890

# Subpath hosting and HTTP Basic authentication
python app.py --base-path /git --authorize admin:change-me --no-open

# Combine multiple folders; repeat --default-path for each
python app.py --default-path D:\Workspace\Git --default-path E:\Projects --no-open
```

| Option | Default | Purpose |
| --- | --- | --- |
| `--host` | `127.0.0.1` | Bind address |
| `--port` | `8765` | Listen port, from 1 to 65535 |
| `--default-path` | empty | Initial parent folder or repository; repeat for multiple folders |
| `--sync-interval` | `0` | Workspace fetch interval in seconds. `0` disables automatic fetch |
| `--fetch-workers` | `3` | Concurrent local checks/fetches, from 1 to 8 |
| `--git-proxy` | empty | HTTP proxy used by Git |
| `--base-path` | empty | URL prefix such as `/git` |
| `--authorize` | disabled | Basic Auth as `username:password` |
| `--no-open` | `false` | Do not open the browser on startup |
| `-h`, `--help` | — | Show command-line help and exit |
| `-V`, `--version` | — | Show the application version and exit |

The browser opens automatically on startup. Add `--no-open` to disable it. This flag takes no value; use the full option names shown in `--help`.

Use **Manage folders** to add or remove roots without replacing the other folders. Parent folders are scanned one level deep; selecting a Git repository directly includes that repository. Overlapping roots are deduplicated by repository path, and same-name repositories remain separate. The sidebar groups repositories by source and can filter to one root.

With automatic fetch enabled, **Pause fetch** in the repository toolbar or task drawer stops the active fetch and skips the repository in later fetches. **Resume fetch** starts a new attempt. The browser remembers paused repository paths for automatic mode. In manual mode, those preferences have no effect on manual fetches.

Changed files appear in separate staged, unstaged, and untracked directory trees. Folder rows expand/collapse and show file counts. The plus/minus on a folder stages/unstages only that subtree within its group, without affecting other groups. The file pane also has expand-all and collapse-all controls.

Set `--sync-interval` to a positive number to fetch when opening a workspace, when selecting a repository with stale remote information, and at the configured interval. The default `0` keeps local checks active and leaves remote fetching to **Fetch remote** or **Fetch all remotes**. Fetch updates remote-tracking references. **Pull into branch** uses `--ff-only` to update the current branch with upstream commits.

The folder picker opens on the machine running the server. Windows uses the native Common Item Dialog and does not need Tk; Linux/macOS use Tk. On a headless/remote server, paste the server-side path instead. Linux folder selection may require `python3-tk`. Git is required separately by the executable too. For external access, place Basic Auth behind HTTPS; the default listener is local.

## Windows one-file release

```powershell
.\.venv\Scripts\python.exe scripts/build.py --install-dependencies
```

With dependencies already installed:

```powershell
.\.venv\Scripts\python.exe scripts/build.py
# Cross-platform entry point, using the current Python environment:
python scripts/build.py
```

The build runs the backend regression suite, bundles the application's static assets and templates, and writes:

```text
dist/
  git-folder-dashboard.exe
  git-folder-dashboard-2.0.0-windows-amd64.zip
  SHA256SUMS.txt
```

`build/` holds temporary PyInstaller files and verification screenshots. The executable runs from any directory; it does not need source files beside it. Packaging needs a modern Python/PyInstaller environment. An optional PowerShell wrapper is available at `scripts/build.ps1`. See [development and release checks](docs/development.md).

## Snapshots

```powershell
python app.py --export ./ --output ./changes.zip
python app.py --import ./ ./changes.zip --force
```

A snapshot contains **changed working-tree files**, including new files, binary contents, and deletions. It is not a full repository backup and does not reconstruct index staging. Import applies only recorded entries and requires explicit confirmation. Export refuses to overwrite an existing archive without `--force`.

## Repository structure

```text
git-folder-dashboard/
├── app.py                     Source and executable entry point
├── dashboard/                 Application package
│   ├── cli.py                 Server and snapshot command-line options
│   ├── runtime.py             Resource paths and URL-prefix middleware
│   ├── web.py                 Application factory, authentication, server lifecycle
│   ├── api.py                 HTTP validation and orchestration
│   ├── http.py                JSON/download helpers
│   ├── services/              Git, folder picker, snapshots, workspace, background jobs
│   ├── templates/index.html   Application shell and dialogs
│   └── static/
│       ├── css/app.css        Themes, layouts, components, responsive rules
│       ├── js/                Requests, state, localization, rendering, interactions
│       └── icons/brand.svg    Local branding asset
├── scripts/                   Build scripts and PyInstaller spec
├── tests/                     Git, HTTP, CLI, concurrency, browser checks
├── docs/                      Chinese guide and engineering documentation
├── requirements*.txt          Runtime, build, development dependencies
├── build/                     Ignored temporary build/verification output
└── dist/                      Ignored release artifacts
```

The directory and executable use `git-folder-dashboard`; application code and web resources live together in the `dashboard/` package. `scripts/` contains build tooling, and `docs/` is the single documentation directory.

[Architecture and API](docs/architecture.md) · [Development and packaging](docs/development.md)

The workspace combines multiple roots, including worktrees with a `.git` file. Workspace/task data is held in server memory; browser preferences and commit drafts are stored locally. Restarting the server re-discovers repositories when the browser reconnects. One server instance shares one workspace across connected browser clients.
