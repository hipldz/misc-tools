# Architecture

The source entry point and the packaged executable use the same CLI and application factory. Runtime source does not import build or browser-test dependencies.

```text
app.py → dashboard.cli
  ├─ snapshot export/import → services.snapshots → services.git
  └─ server → web.create_app → api → services.workspace / services.tasks

dashboard/templates/index.html
  └─ dashboard/static/js/app.js (interactions)
       ├─ api.js   (timeouts, HTTP errors, cancellation)
       ├─ state.js (repository revisions, preferences, drafts)
       ├─ ui.js    (incremental regions, errors, diff rendering)
       ├─ tree.js  (directory hierarchy and file counts)
       └─ i18n.js  (Chinese / English)
```

## Workspace lifecycle

1. Validate the `paths` array, deduplicate roots, and discover immediate child directories. A selected Git repository is included directly. Accept `.git` directories and worktree `.git` files. Invalid roots leave the existing workspace intact.
2. Derive repository IDs from normalized absolute paths. Re-scans retain identities and known fetch metadata.
3. Increment the workspace generation. Responses from an earlier generation cannot replace the current workspace.
4. Start a bounded background task. Inspect all local repositories first, publishing results as they complete.
5. When remote fetching is requested, fetch configured remotes with the same worker limit. A failed remote contributes an individual failure and local data stays available.
6. Poll `/api/state` for incremental repositories and task history. The browser polls frequently while jobs are active and less frequently when idle/hidden.

Each repository has a reentrant lock. Local checks and mutations serialize with fetches for that repository; different repositories run concurrently. Read-only diff previews remain available during fetch. Server state is protected separately and contains plain JSON data. Request handlers never use shell command interpolation.

`checked_at` records a local check. `fetched_at` records only successful fetches; `fetch_attempted_at` and `fetch_error` record the most recent attempt. Dirty state, conflicts, ahead, behind, upstream, and remotes are independent fields. Local status alone never proves that remote information is current.

Repository revisions increase when state is saved. The browser rejects earlier revisions and uses cancellation plus selection tokens for file previews. Refreshes preserve drafts, selected files, and existing diff scroll positions. A successful commit clears only the draft submitted by that operation. Failed writes are not automatically retried.

A positive `--sync-interval` enables server-side periodic fetches, initial workspace fetches, and on-selection fetches for repositories with stale remote information. At `0`, local checks and explicit fetch requests remain available. Pull is fast-forward only.

Each repository records its source `root` and `fetch_paused` state. With automatic fetch enabled, all fetch entry points skip paused repositories, and local checks still run. At `0`, explicit fetch requests can include repositories with a saved pause. A pause sets the active fetch's cancellation event without waiting for the repository lock. The Git runner polls that event and terminates the process tree. Cancelled fetches finish as `paused` and preserve the last successful remote timestamp. Resuming permits a new task even while an earlier cancelled task is winding down. The browser stores roots and paused repository paths locally and supplies them when restoring a workspace.

The frontend builds separate sorted directory trees for each Git scope. Collapse keys include repository ID, scope, and directory path. Folder bulk actions are restricted to paths in both the requested scope and directory subtree.

## Error placement

| Scope | Location | Recovery |
| --- | --- | --- |
| Workspace path / picker | Workspace dialog | Correct path and retry |
| Commit validation / Git hook | Commit panel | Retain draft and index; retry explicitly |
| Fetch / pull / push / branch / snapshot | Repository header | Detailed Git output and scoped retry |
| Workspace batch | Task drawer | Per-repository status and retry |
| Diff | Diff pane | Retry the current selection |
| Server unavailable | Main connection notice | Preserve existing content and reconnect |

## HTTP API

All API responses use JSON and `Cache-Control: no-store`, except snapshot downloads. Git command failures return `success: false` with the refreshed repository; validation uses 400, missing repositories use 404, and superseded workspace operations use 409.

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/api/config` | Startup settings and version |
| GET | `/api/state` | Workspace, repository snapshots, recent tasks, and current sync interval |
| POST | `/api/workspace` | Select/discover `paths: string[]` with optional `paused_paths: string[]` and `fetch_remote: boolean`. By default, fetch when the sync interval is positive. |
| POST | `/api/workspace/refresh` | Start a local or remote batch check |
| POST | `/api/select-folder` | Open the server-side folder picker |
| POST | `/api/repos/{id}/refresh` | Read local status |
| POST | `/api/repos/{id}/fetch` | Start/reuse a background fetch task |
| POST | `/api/repos/{id}/sync` | Set `paused: boolean`; stop the current fetch when pausing |
| POST | `/api/repos/{id}/pull` | Fast-forward pull |
| POST | `/api/repos/{id}/push` | Push the current branch using Git configuration |
| POST | `/api/repos/{id}/commit` | Commit the index; `stage_all: true` is explicit |
| POST | `/api/repos/{id}/checkout` | Switch to a named local or tracking branch |
| POST | `/api/repos/{id}/open` | Open the repository folder |
| POST | `/api/repos/{id}/files/preview` | Staged/unstaged diff or untracked text preview |
| POST | `/api/repos/{id}/files/action` | Stage, unstage, discard, delete, ignore, open |
| POST | `/api/repos/{id}/files/bulk-action` | Apply an action to the current scope; optional `directory` restricts the subtree |
| POST | `/api/repos/{id}/export-state` | Download a working-tree changes zip |
| POST | `/api/repos/{id}/import-state` | Apply a multipart snapshot |

## Boundaries

One process has one shared workspace containing multiple roots. State and task history are in memory; the browser stores drafts/preferences locally. Git itself and credentials must be installed/configured on the server. There is no automatic merge, force-push, recursive repository discovery, or persistent job database. Snapshot imports restore working-tree entries, not the exact index layout.
