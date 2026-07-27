"""Repository selection, migration orchestration, progress, and verification."""

from __future__ import annotations

import json
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .errors import CopierError, ValidationError
from .git import GitRunner
from .github import GitHubClient

REPOSITORY_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


def parse_repository_list(text: str, source_owner: str) -> list[str]:
    """Parse names, OWNER/NAME forms, and GitHub URLs without duplicates."""
    repositories: list[str] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        candidate = raw_line.split("#", 1)[0].strip()
        if not candidate:
            continue
        for prefix in (
            "https://github.com/",
            "http://github.com/",
            "git@github.com:",
        ):
            if candidate.lower().startswith(prefix.lower()):
                candidate = candidate[len(prefix) :]
                break
        if candidate.endswith(".git"):
            candidate = candidate[:-4]
        if "/" in candidate:
            parts = candidate.split("/")
            if len(parts) != 2:
                raise ValidationError(f"invalid repository reference: {candidate}")
            supplied_owner, candidate = parts
            if supplied_owner.casefold() != source_owner.casefold():
                raise ValidationError(
                    f"repository owner '{supplied_owner}' does not match "
                    f"source account '{source_owner}'"
                )
        if not REPOSITORY_NAME.fullmatch(candidate):
            raise ValidationError(f"invalid repository name: {candidate}")
        key = candidate.casefold()
        if key not in seen:
            seen.add(key)
            repositories.append(candidate)
    return repositories


@dataclass(frozen=True)
class CopyRequest:
    source_token: str
    destination_token: str
    repository_text: str
    copy_all: bool = False
    dry_run: bool = False


class MigrationState:
    """Thread-safe progress interface that never exposes credentials."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {
            "running": False,
            "phase": "idle",
            "current": "",
            "completed": 0,
            "total": 0,
            "source_owner": "",
            "destination_owner": "",
            "logs": [],
            "error": "",
        }

    def begin(self, total: int, source_owner: str, destination_owner: str) -> None:
        with self._lock:
            if self._data["running"] and self._data["phase"] != "validating":
                raise CopierError("a copy operation is already running")
            self._data.update(
                running=True,
                phase="preflight",
                current="",
                completed=0,
                total=total,
                source_owner=source_owner,
                destination_owner=destination_owner,
                logs=[],
                error="",
            )

    def reserve(self) -> None:
        with self._lock:
            if self._data["running"]:
                raise CopierError("a copy operation is already running")
            self._data.update(
                running=True,
                phase="validating",
                current="",
                completed=0,
                total=0,
                source_owner="",
                destination_owner="",
                logs=["Validating tokens and repository selection"],
                error="",
            )

    def log(self, message: str) -> None:
        with self._lock:
            self._data["logs"] = [*self._data["logs"], message][-500:]

    def progress(self, phase: str, current: str = "") -> None:
        with self._lock:
            self._data.update(phase=phase, current=current)

    def complete_one(self) -> None:
        with self._lock:
            self._data["completed"] += 1

    def finish(self, phase: str = "complete") -> None:
        with self._lock:
            self._data.update(running=False, phase=phase, current="")

    def fail(self, message: str) -> None:
        with self._lock:
            self._data.update(running=False, phase="failed", error=message)
            self._data["logs"].append(f"ERROR: {message}")

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data))


@dataclass(frozen=True)
class _CopyContext:
    source_owner: str
    destination_owner: str
    source_token: str
    destination_token: str
    destination: Any
    temporary_root: Path


class MigrationService:
    """Deep module for preflight, copy, LFS transfer, and SHA verification."""

    def __init__(
        self,
        state: MigrationState,
        *,
        github_factory: Callable[[str], Any] = GitHubClient,
        git: GitRunner | None = None,
    ):
        self.state = state
        self.github_factory = github_factory
        self.git = git or GitRunner(state.log)

    def execute(self, request: CopyRequest) -> None:
        try:
            self._execute(request)
        except Exception as error:
            self.state.fail(str(error))

    def _execute(self, request: CopyRequest) -> None:
        source = self.github_factory(request.source_token)
        destination = self.github_factory(request.destination_token)
        source_owner = source.authenticated_user()
        destination_owner = destination.authenticated_user()
        if source_owner.casefold() == destination_owner.casefold():
            raise ValidationError("both tokens belong to the same GitHub account")

        repositories = (
            source.list_owned_repositories(source_owner)
            if request.copy_all
            else parse_repository_list(request.repository_text, source_owner)
        )
        if not repositories:
            raise ValidationError("the repository list is empty")

        self.state.begin(len(repositories), source_owner, destination_owner)
        self.state.log(f"Source account: {source_owner}")
        self.state.log(f"Destination account: {destination_owner}")
        self.state.log(f"Preflighting {len(repositories)} repositories")

        metadata_by_name = self._preflight(
            repositories,
            source,
            destination,
            source_owner,
            destination_owner,
            request.source_token,
        )
        if request.dry_run:
            self.state.log("Dry run passed. No repositories were created.")
            self.state.finish("dry-run-complete")
            return

        with tempfile.TemporaryDirectory(prefix="reposhuttle-") as temporary:
            context = _CopyContext(
                source_owner,
                destination_owner,
                request.source_token,
                request.destination_token,
                destination,
                Path(temporary),
            )
            for name in repositories:
                self._copy_one(name, metadata_by_name[name], context)
                self.state.complete_one()

        self.state.log("All requested repositories were copied successfully.")
        self.state.finish()

    def _preflight(
        self,
        repositories: list[str],
        source: Any,
        destination: Any,
        source_owner: str,
        destination_owner: str,
        source_token: str,
    ) -> dict[str, dict[str, Any]]:
        metadata_by_name: dict[str, dict[str, Any]] = {}
        for name in repositories:
            try:
                metadata_by_name[name] = source.repository(source_owner, name)
            except CopierError as error:
                raise CopierError(
                    f"cannot read {source_owner}/{name}: {error}"
                ) from error
            if destination.repository_exists(destination_owner, name):
                raise CopierError(
                    f"{destination_owner}/{name} already exists; "
                    "refusing to overwrite it"
                )
            self.git.run(
                [
                    "ls-remote",
                    f"https://github.com/{source_owner}/{name}.git",
                    "HEAD",
                    "refs/heads/*",
                    "refs/tags/*",
                ],
                token=source_token,
            )
        return metadata_by_name

    def _copy_one(
        self, name: str, metadata: dict[str, Any], context: _CopyContext
    ) -> None:
        self.state.progress("cloning", name)
        self.state.log(
            f"Copying {context.source_owner}/{name} -> "
            f"{context.destination_owner}/{name}"
        )
        mirror = context.temporary_root / f"{name}.git"
        source_url = f"https://github.com/{context.source_owner}/{name}.git"
        destination_url = (
            f"https://github.com/{context.destination_owner}/{name}.git"
        )
        self.git.run(
            ["clone", "--bare", source_url, str(mirror)],
            token=context.source_token,
        )
        has_refs = (
            self.git.run(["show-ref", "--quiet"], cwd=mirror, check=False).returncode
            == 0
        )
        if has_refs:
            self.state.progress("fetching-lfs", name)
            self.git.run(
                ["lfs", "fetch", "--all"],
                token=context.source_token,
                cwd=mirror,
            )

        self.state.progress("creating", name)
        context.destination.create_repository(metadata)
        if has_refs:
            self.state.progress("pushing", name)
            self.git.run(
                ["push", "--mirror", destination_url],
                token=context.destination_token,
                cwd=mirror,
            )
            self.state.progress("pushing-lfs", name)
            self.git.run(
                ["lfs", "push", "--all", destination_url],
                token=context.destination_token,
                cwd=mirror,
            )
        else:
            self.state.log(
                f"{context.source_owner}/{name} is empty; "
                "created an empty destination"
            )

        default_branch = metadata.get("default_branch")
        if default_branch:
            context.destination.update_repository(
                context.destination_owner, name, default_branch=default_branch
            )
        self._verify(name, mirror, destination_url, context)
        if metadata.get("archived"):
            context.destination.update_repository(
                context.destination_owner, name, archived=True
            )
        self.state.log(
            f"Verified https://github.com/{context.destination_owner}/{name}"
        )

    def _verify(
        self,
        name: str,
        mirror: Path,
        destination_url: str,
        context: _CopyContext,
    ) -> None:
        self.state.progress("verifying", name)
        local = self.git.run(
            [
                "for-each-ref",
                "--format=%(objectname) %(refname)",
                "refs/heads",
                "refs/tags",
            ],
            cwd=mirror,
        )
        remote = self.git.run(
            [
                "ls-remote",
                "--refs",
                destination_url,
                "refs/heads/*",
                "refs/tags/*",
            ],
            token=context.destination_token,
        )
        local_refs = {
            line.strip() for line in local.stdout.splitlines() if line.strip()
        }
        remote_refs = {
            " ".join(line.split(maxsplit=1))
            for line in remote.stdout.splitlines()
            if line.strip()
        }
        if local_refs != remote_refs:
            raise CopierError(
                f"branch/tag verification failed for "
                f"{context.destination_owner}/{name}"
            )
