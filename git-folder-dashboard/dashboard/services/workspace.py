"""Thread-safe workspace data and per-repository operation locks."""

import copy
import hashlib
import os
import threading
from pathlib import Path

from .git import get_repo_status, run_git, timestamp


class WorkspaceChanged(Exception):
    pass


class Workspace:
    def __init__(self):
        self._lock = threading.RLock()
        self._repo_locks = {}
        self._repos = {}
        self.paths = []
        self._fetch_cancel = {}
        self.generation = 0
        self.non_git_dirs = []

    def select(self, values, preserve_generation=False, paused_paths=None):
        if not isinstance(values, list) or not values:
            raise ValueError("Select at least one workspace folder.")
        parents, candidates, seen = [], [], set()
        for value in values:
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Workspace paths must be non-empty strings.")
            parent = Path(value).expanduser().resolve()
            if not parent.is_dir():
                raise ValueError("Folder does not exist: " + str(parent))
            identity = os.path.normcase(str(parent))
            if identity in seen:
                continue
            seen.add(identity)
            parents.append(str(parent))
            children = [parent] if (parent / ".git").exists() else sorted(parent.iterdir(), key=lambda item: item.name.casefold())
            candidates.extend((child, str(parent)) for child in children)
        paused = {os.path.normcase(str(Path(path).expanduser().resolve())) for path in (paused_paths or [])}
        with self._lock:
            repos, non_git = {}, []
            non_git_seen = set()
            for child, root in candidates:
                if child.name == ".git" or not child.is_dir():
                    continue
                if not (child / ".git").exists():
                    if str(child) not in non_git_seen:
                        non_git.append({"name": child.name, "path": str(child), "root": root})
                        non_git_seen.add(str(child))
                    continue
                identity = os.path.normcase(str(child.resolve()))
                repo_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
                if repo_id in repos:
                    continue
                previous = self._repos.get(repo_id, {})
                repos[repo_id] = dict(previous, id=repo_id, name=child.name, path=str(child), root=root,
                                      fetch_paused=previous.get("fetch_paused", identity in paused),
                                      pending=not bool(previous.get("checked_at")))
                self._repo_locks.setdefault(repo_id, threading.RLock())
            if not preserve_generation or self.paths != parents or set(repos) != set(self._repos):
                self.generation += 1
                for event in self._fetch_cancel.values():
                    event.set()
            self.paths = parents
            self._repos = repos
            self.non_git_dirs = non_git
        return self.snapshot()

    def snapshot(self):
        with self._lock:
            return copy.deepcopy({"paths": self.paths, "generation": self.generation,
                                  "repos": list(self._repos.values()), "non_git_dirs": self.non_git_dirs})

    def require(self, repo_id, generation=None):
        with self._lock:
            if generation is not None and generation != self.generation:
                raise WorkspaceChanged()
            if repo_id not in self._repos:
                raise LookupError("Repository is no longer in this workspace. Scan again.")
            path = Path(self._repos[repo_id]["path"])
        if not path.is_dir():
            raise LookupError("Repository folder no longer exists.")
        return path

    def repo_lock(self, repo_id):
        with self._lock:
            if repo_id not in self._repos:
                raise LookupError("Repository is no longer in this workspace. Scan again.")
            return self._repo_locks[repo_id]

    def save(self, repo, generation, **metadata):
        with self._lock:
            if generation != self.generation or repo["id"] not in self._repos:
                raise WorkspaceChanged()
            previous = self._repos[repo["id"]]
            merged = dict(previous, **repo)
            merged["fetch_paused"] = previous["fetch_paused"]
            merged.update(metadata)
            merged["revision"] = previous.get("revision", 0) + 1
            merged["pending"] = False
            self._repos[repo["id"]] = merged
            return copy.deepcopy(merged)

    def record_error(self, repo_id, generation, message):
        with self._lock:
            if generation == self.generation and repo_id in self._repos:
                self.save(dict(self._repos[repo_id], status="error", message=message), generation)

    def refresh(self, repo_id, generation=None):
        with self.repo_lock(repo_id):
            generation = self.generation if generation is None else generation
            path = self.require(repo_id, generation)
            return self.save(get_repo_status(repo_id, path), generation)

    def set_fetch_paused(self, repo_id, paused):
        with self._lock:
            if repo_id not in self._repos:
                raise LookupError("Repository is no longer in this workspace.")
            repo = self._repos[repo_id]
            repo.update(fetch_paused=paused, revision=repo.get("revision", 0) + 1)
            if paused and repo_id in self._fetch_cancel:
                self._fetch_cancel[repo_id].set()
            return copy.deepcopy(repo)

    def cancel_fetches(self):
        with self._lock:
            for event in self._fetch_cancel.values():
                event.set()

    def fetch(self, repo_id, generation, progress=None, refresh_first=True, *, ignore_paused=False):
        with self.repo_lock(repo_id):
            if refresh_first:
                repo = self.refresh(repo_id, generation)
            else:
                self.require(repo_id, generation)
                with self._lock:
                    repo = copy.deepcopy(self._repos[repo_id])
            with self._lock:
                if not ignore_paused and self._repos[repo_id]["fetch_paused"]:
                    return repo, {"success": True, "skipped": True, "paused": True}
            if repo["status"] == "error":
                return repo, {"success": False, "stderr": repo["message"]}
            if not repo["has_remote"]:
                return repo, {"success": True, "stderr": "", "skipped": True}
            with self._lock:
                if not ignore_paused and self._repos[repo_id]["fetch_paused"]:
                    return repo, {"success": True, "skipped": True, "paused": True}
                cancel = threading.Event()
                self._fetch_cancel[repo_id] = cancel
            if progress:
                progress("fetching")
            try:
                result = run_git(self.require(repo_id, generation), ["fetch", "--all", "--prune"], cancel=cancel)
            finally:
                with self._lock:
                    self._fetch_cancel.pop(repo_id, None)
            if result.get("cancelled"):
                self.require(repo_id, generation)
                with self._lock:
                    return copy.deepcopy(self._repos[repo_id]), dict(result, paused=True)
            metadata = {"fetch_error": "" if result["success"] else result["stderr"] or result["stdout"],
                        "fetch_attempted_at": timestamp()}
            if result["success"]:
                metadata["fetched_at"] = timestamp()
            latest = get_repo_status(repo_id, self.require(repo_id, generation))
            return self.save(latest, generation, **metadata), result

    def mutate(self, repo_id, operation):
        with self.repo_lock(repo_id):
            generation = self.generation
            result = operation(self.require(repo_id, generation))
            repo = self.refresh(repo_id, generation)
            return result, repo
