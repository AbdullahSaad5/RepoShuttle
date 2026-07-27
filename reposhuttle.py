#!/usr/bin/env python3
"""RepoShuttle.

Standard-library-only application for duplicating complete Git histories
between personal GitHub accounts without creating a fork or transfer.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable


APP_NAME = "RepoShuttle"
VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parent
GITHUB_API = "https://api.github.com"
REPOSITORY_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


class CopierError(RuntimeError):
    """A user-facing copier error."""


class ValidationError(CopierError):
    """Invalid user input."""


def default_config_root() -> Path:
    """Use portable files from a source archive, per-user files when installed."""
    if (ROOT / ".env.example").exists():
        return ROOT
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home()))
        return base / "RepoShuttle"
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "RepoShuttle"
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "reposhuttle"


def parse_repository_list(text: str, source_owner: str) -> list[str]:
    """Parse repository names, OWNER/NAME forms, and GitHub URLs."""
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


def require_json_boolean(
    payload: dict[str, Any],
    key: str,
    *,
    default: bool = False,
) -> bool:
    if key not in payload:
        return default
    value = payload[key]
    if type(value) is not bool:
        raise ValidationError(f"'{key}' must be a JSON boolean")
    return value


class ConfigStore:
    """Local token and repository-list persistence."""

    def __init__(self, root: Path | None = None):
        self.root = root or default_config_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self.env_path = self.root / ".env"
        self.repository_path = self.root / "repositories.txt"

    def load_tokens(self) -> tuple[str, str]:
        values: dict[str, str] = {}
        if self.env_path.exists():
            for raw_line in self.env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("\"'")
        return (
            values.get("SOURCE_GITHUB_TOKEN", ""),
            values.get("DESTINATION_GITHUB_TOKEN", ""),
        )

    def save_tokens(self, source_token: str, destination_token: str) -> None:
        content = (
            "# Keep this file private. Do not paste its contents into chat.\n"
            f"SOURCE_GITHUB_TOKEN={source_token}\n"
            f"DESTINATION_GITHUB_TOKEN={destination_token}\n"
        )
        self.env_path.write_text(content, encoding="utf-8")
        if os.name != "nt":
            self.env_path.chmod(stat.S_IRUSR | stat.S_IWUSR)

    def public_config(self) -> dict[str, bool]:
        source_token, destination_token = self.load_tokens()
        return {
            "source_token_configured": bool(source_token),
            "destination_token_configured": bool(destination_token),
        }

    def load_repository_text(self) -> str:
        if not self.repository_path.exists():
            return ""
        return self.repository_path.read_text(encoding="utf-8")

    def save_repository_text(self, text: str) -> None:
        self.repository_path.write_text(text.rstrip() + "\n", encoding="utf-8")


class AppState:
    """Thread-safe, token-free public migration state."""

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
                {
                    "running": True,
                    "phase": "preflight",
                    "current": "",
                    "completed": 0,
                    "total": total,
                    "source_owner": source_owner,
                    "destination_owner": destination_owner,
                    "logs": [],
                    "error": "",
                }
            )

    def reserve(self) -> None:
        with self._lock:
            if self._data["running"]:
                raise CopierError("a copy operation is already running")
            self._data.update(
                {
                    "running": True,
                    "phase": "validating",
                    "current": "",
                    "completed": 0,
                    "total": 0,
                    "source_owner": "",
                    "destination_owner": "",
                    "logs": ["Validating tokens and repository selection"],
                    "error": "",
                }
            )

    def log(self, message: str) -> None:
        with self._lock:
            self._data["logs"].append(message)
            self._data["logs"] = self._data["logs"][-500:]

    def progress(self, phase: str, current: str = "") -> None:
        with self._lock:
            self._data["phase"] = phase
            self._data["current"] = current

    def complete_one(self) -> None:
        with self._lock:
            self._data["completed"] += 1

    def finish(self, phase: str = "complete") -> None:
        with self._lock:
            self._data["running"] = False
            self._data["phase"] = phase
            self._data["current"] = ""

    def fail(self, message: str) -> None:
        with self._lock:
            self._data["running"] = False
            self._data["phase"] = "failed"
            self._data["error"] = message
            self._data["logs"].append(f"ERROR: {message}")

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data))


class GitHubAPI:
    """Minimal GitHub REST API client."""

    def __init__(self, token: str):
        self.token = token

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{GITHUB_API}{path}",
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "User-Agent": f"github-repo-copier/{VERSION}",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                body = response.read()
                return json.loads(body) if body else None
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                response_body = json.loads(error.read().decode("utf-8"))
                detail = response_body.get("message", "")
            except (ValueError, UnicodeDecodeError):
                pass
            message = f"GitHub API returned {error.code}"
            if detail:
                message += f": {detail}"
            raise CopierError(message) from error
        except urllib.error.URLError as error:
            raise CopierError(f"cannot reach GitHub: {error.reason}") from error

    def authenticated_user(self) -> str:
        return str(self.request("GET", "/user")["login"])

    def repository(self, owner: str, name: str) -> dict[str, Any]:
        encoded_owner = urllib.parse.quote(owner, safe="")
        encoded_name = urllib.parse.quote(name, safe="")
        return self.request("GET", f"/repos/{encoded_owner}/{encoded_name}")

    def repository_exists(self, owner: str, name: str) -> bool:
        try:
            self.repository(owner, name)
            return True
        except CopierError as error:
            if "returned 404" in str(error):
                return False
            raise

    def list_owned_repositories(self, owner: str) -> list[str]:
        names: list[str] = []
        page = 1
        while True:
            repositories = self.request(
                "GET",
                f"/user/repos?affiliation=owner&per_page=100&page={page}",
            )
            for repository in repositories:
                if repository["owner"]["login"].casefold() == owner.casefold():
                    names.append(repository["name"])
            if len(repositories) < 100:
                break
            page += 1
        return names

    def create_repository(self, metadata: dict[str, Any]) -> None:
        visibility = metadata.get("visibility", "private")
        if visibility == "internal":
            raise CopierError(
                "internal repositories cannot be created in a personal account"
            )
        self.request(
            "POST",
            "/user/repos",
            {
                "name": metadata["name"],
                "description": metadata.get("description") or "",
                "homepage": metadata.get("homepage") or "",
                "private": visibility == "private",
                "has_issues": metadata.get("has_issues", True),
                "has_projects": metadata.get("has_projects", True),
                "has_wiki": metadata.get("has_wiki", True),
                "auto_init": False,
            },
        )

    def update_repository(self, owner: str, name: str, **updates: Any) -> None:
        encoded_owner = urllib.parse.quote(owner, safe="")
        encoded_name = urllib.parse.quote(name, safe="")
        self.request(
            "PATCH",
            f"/repos/{encoded_owner}/{encoded_name}",
            updates,
        )


class CommandRunner:
    """Runs Git without putting tokens in arguments, remotes, or files."""

    credential_helper = (
        "!f() { printf 'username=x-access-token\\npassword=%s\\n' "
        '"$GITHUB_COPIER_TOKEN"; }; f'
    )

    def __init__(self, logger: Callable[[str], None]):
        self.logger = logger

    def git(
        self,
        arguments: list[str],
        *,
        token: str | None = None,
        cwd: Path | None = None,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        command = ["git"]
        environment = os.environ.copy()
        if token:
            command.extend(
                [
                    "-c",
                    "credential.helper=",
                    "-c",
                    f"credential.helper={self.credential_helper}",
                ]
            )
            environment["GITHUB_COPIER_TOKEN"] = token
            environment["GIT_TERMINAL_PROMPT"] = "0"
        command.extend(arguments)
        self.logger(f"$ git {' '.join(arguments)}")
        result = subprocess.run(
            command,
            cwd=cwd,
            env=environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        if result.stdout.strip():
            for line in result.stdout.rstrip().splitlines():
                self.logger(line)
        if check and result.returncode != 0:
            raise CopierError(
                f"Git command failed with exit code {result.returncode}"
            )
        return result


@dataclass(frozen=True)
class CopyRequest:
    source_token: str
    destination_token: str
    repository_text: str
    copy_all: bool = False
    dry_run: bool = False


class MigrationService:
    """Coordinates validation, mirroring, LFS transfer, and verification."""

    def __init__(self, state: AppState):
        self.state = state
        self.runner = CommandRunner(state.log)

    def execute(self, request: CopyRequest) -> None:
        try:
            source_api = GitHubAPI(request.source_token)
            destination_api = GitHubAPI(request.destination_token)
            source_owner = source_api.authenticated_user()
            destination_owner = destination_api.authenticated_user()
            if source_owner.casefold() == destination_owner.casefold():
                raise ValidationError("both tokens belong to the same GitHub account")

            if request.copy_all:
                repositories = source_api.list_owned_repositories(source_owner)
            else:
                repositories = parse_repository_list(
                    request.repository_text, source_owner
                )
            if not repositories:
                raise ValidationError("the repository list is empty")

            self.state.begin(len(repositories), source_owner, destination_owner)
            self.state.log(f"Source account: {source_owner}")
            self.state.log(f"Destination account: {destination_owner}")
            self.state.log(f"Preflighting {len(repositories)} repositories")

            metadata_by_name: dict[str, dict[str, Any]] = {}
            for name in repositories:
                try:
                    metadata_by_name[name] = source_api.repository(source_owner, name)
                except CopierError as error:
                    raise CopierError(
                        f"cannot read {source_owner}/{name}: {error}"
                    ) from error
                if destination_api.repository_exists(destination_owner, name):
                    raise CopierError(
                        f"{destination_owner}/{name} already exists; "
                        "refusing to overwrite it"
                    )
                source_url = f"https://github.com/{source_owner}/{name}.git"
                self.runner.git(
                    [
                        "ls-remote",
                        source_url,
                        "HEAD",
                        "refs/heads/*",
                        "refs/tags/*",
                    ],
                    token=request.source_token,
                )

            if request.dry_run:
                self.state.log("Dry run passed. No repositories were created.")
                self.state.finish("dry-run-complete")
                return

            with tempfile.TemporaryDirectory(prefix="github-repo-copier-") as temp:
                temporary_root = Path(temp)
                for name in repositories:
                    self._copy_one(
                        name=name,
                        metadata=metadata_by_name[name],
                        source_owner=source_owner,
                        destination_owner=destination_owner,
                        source_token=request.source_token,
                        destination_token=request.destination_token,
                        destination_api=destination_api,
                        temporary_root=temporary_root,
                    )
                    self.state.complete_one()

            self.state.log("All requested repositories were copied successfully.")
            self.state.finish()
        except Exception as error:
            self.state.fail(str(error))

    def _copy_one(
        self,
        *,
        name: str,
        metadata: dict[str, Any],
        source_owner: str,
        destination_owner: str,
        source_token: str,
        destination_token: str,
        destination_api: GitHubAPI,
        temporary_root: Path,
    ) -> None:
        self.state.progress("cloning", name)
        self.state.log(
            f"Copying {source_owner}/{name} -> {destination_owner}/{name}"
        )
        mirror_path = temporary_root / f"{name}.git"
        source_url = f"https://github.com/{source_owner}/{name}.git"
        destination_url = f"https://github.com/{destination_owner}/{name}.git"

        self.runner.git(
            ["clone", "--bare", source_url, str(mirror_path)],
            token=source_token,
        )
        has_refs = (
            self.runner.git(
                ["show-ref", "--quiet"],
                cwd=mirror_path,
                check=False,
            ).returncode
            == 0
        )
        if has_refs:
            self.state.progress("fetching-lfs", name)
            self.runner.git(
                ["lfs", "fetch", "--all"],
                token=source_token,
                cwd=mirror_path,
            )

        self.state.progress("creating", name)
        destination_api.create_repository(metadata)

        if has_refs:
            self.state.progress("pushing", name)
            self.runner.git(
                ["push", "--mirror", destination_url],
                token=destination_token,
                cwd=mirror_path,
            )
            self.state.progress("pushing-lfs", name)
            self.runner.git(
                ["lfs", "push", "--all", destination_url],
                token=destination_token,
                cwd=mirror_path,
            )
        else:
            self.state.log(
                f"{source_owner}/{name} is empty; created an empty destination"
            )

        default_branch = metadata.get("default_branch")
        if default_branch:
            destination_api.update_repository(
                destination_owner,
                name,
                default_branch=default_branch,
            )

        self.state.progress("verifying", name)
        local_result = self.runner.git(
            [
                "for-each-ref",
                "--format=%(objectname) %(refname)",
                "refs/heads",
                "refs/tags",
            ],
            cwd=mirror_path,
        )
        remote_result = self.runner.git(
            [
                "ls-remote",
                "--refs",
                destination_url,
                "refs/heads/*",
                "refs/tags/*",
            ],
            token=destination_token,
        )
        local_refs = {
            line.strip() for line in local_result.stdout.splitlines() if line.strip()
        }
        remote_refs = {
            " ".join(line.split(maxsplit=1))
            for line in remote_result.stdout.splitlines()
            if line.strip()
        }
        if local_refs != remote_refs:
            raise CopierError(
                f"branch/tag verification failed for {destination_owner}/{name}"
            )

        if metadata.get("archived"):
            destination_api.update_repository(destination_owner, name, archived=True)

        self.state.log(f"Verified https://github.com/{destination_owner}/{name}")


def dependency_status() -> dict[str, str | bool]:
    status: dict[str, str | bool] = {}
    for label, command in (
        ("git", ["git", "--version"]),
        ("git_lfs", ["git", "lfs", "version"]),
    ):
        try:
            result = subprocess.run(
                command,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=15,
                check=False,
            )
            status[label] = result.stdout.strip() if result.returncode == 0 else False
        except (FileNotFoundError, subprocess.TimeoutExpired):
            status[label] = False
    return status


def require_dependencies() -> None:
    status = dependency_status()
    missing = [name for name, value in status.items() if not value]
    if missing:
        raise CopierError(
            "missing dependencies: "
            + ", ".join(missing)
            + ". Run the platform installer/launcher first."
        )


HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="copier-key" content="__REQUEST_KEY__">
  <title>RepoShuttle</title>
  <style>
    :root {
      color-scheme: dark;
      --ink: #f6f7fb; --muted: #9ca6bd; --panel: #141925;
      --panel-2: #1b2231; --line: #2a3448; --accent: #8b7cff;
      --accent-2: #4de1c1; --danger: #ff7a90; --shadow: 0 24px 80px #0008;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; min-height: 100vh; color: var(--ink);
      font: 15px/1.5 Inter, ui-sans-serif, system-ui, -apple-system, sans-serif;
      background:
        radial-gradient(circle at 15% 0%, #33296c 0, transparent 35%),
        radial-gradient(circle at 90% 10%, #174a53 0, transparent 30%),
        #090c12;
    }
    .shell { width: min(1120px, calc(100% - 32px)); margin: 0 auto; padding: 42px 0 64px; }
    header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 28px; }
    .brand { display: flex; gap: 14px; align-items: center; }
    .mark {
      width: 46px; height: 46px; display: grid; place-items: center; border-radius: 14px;
      background: linear-gradient(135deg, var(--accent), var(--accent-2)); color: #0b0e14;
      font-weight: 900; font-size: 21px; box-shadow: 0 10px 35px #776bff55;
    }
    h1 { margin: 0; font-size: clamp(21px, 3vw, 30px); letter-spacing: -.03em; }
    .subtitle { margin: 3px 0 0; color: var(--muted); }
    .pill { padding: 7px 11px; border: 1px solid var(--line); border-radius: 999px; color: var(--muted); }
    .grid { display: grid; grid-template-columns: 1.05fr .95fr; gap: 20px; }
    .card { background: #141925e8; border: 1px solid var(--line); border-radius: 20px; padding: 22px; box-shadow: var(--shadow); backdrop-filter: blur(14px); }
    h2 { margin: 0 0 17px; font-size: 16px; letter-spacing: .01em; }
    label { display: block; color: #c9d0df; font-weight: 650; margin: 14px 0 7px; }
    input, textarea {
      width: 100%; color: var(--ink); background: #0d111a; border: 1px solid var(--line);
      border-radius: 11px; padding: 12px 13px; outline: none; transition: .18s border, .18s box-shadow;
      font: inherit;
    }
    input:focus, textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 3px #8b7cff22; }
    textarea { min-height: 208px; resize: vertical; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
    .hint { color: var(--muted); font-size: 13px; margin-top: 6px; }
    .token-row { position: relative; }
    .configured { position: absolute; right: 10px; top: 10px; color: var(--accent-2); font-size: 12px; }
    .checks { display: flex; flex-wrap: wrap; gap: 14px; margin: 17px 0; }
    .checks label { margin: 0; display: flex; gap: 8px; align-items: center; font-weight: 500; color: var(--muted); }
    .checks input { width: auto; accent-color: var(--accent); }
    .actions { display: flex; gap: 10px; flex-wrap: wrap; }
    button {
      border: 0; border-radius: 11px; padding: 12px 17px; font: inherit; font-weight: 750;
      cursor: pointer; color: #0b0e14; background: linear-gradient(135deg, var(--accent), #afa5ff);
      transition: .18s transform, .18s opacity;
    }
    button.secondary { color: var(--ink); background: var(--panel-2); border: 1px solid var(--line); }
    button:hover { transform: translateY(-1px); }
    button:disabled { opacity: .45; cursor: wait; transform: none; }
    .status-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; }
    .status { color: var(--accent-2); font-weight: 700; text-transform: capitalize; }
    .progress { height: 9px; border-radius: 99px; overflow: hidden; background: #0c1018; border: 1px solid var(--line); }
    .bar { width: 0; height: 100%; background: linear-gradient(90deg, var(--accent), var(--accent-2)); transition: width .25s; }
    .summary { display: flex; justify-content: space-between; color: var(--muted); font-size: 13px; margin: 9px 1px 17px; }
    pre {
      height: 425px; overflow: auto; margin: 0; padding: 15px; border-radius: 12px;
      color: #b9c3d9; background: #090c12; border: 1px solid var(--line);
      white-space: pre-wrap; word-break: break-word; font: 12px/1.55 ui-monospace, SFMono-Regular, Consolas, monospace;
    }
    .notice { display: none; margin-bottom: 18px; padding: 12px 14px; border-radius: 11px; background: #ff7a9018; border: 1px solid #ff7a9055; color: #ffc0cb; }
    footer { color: var(--muted); text-align: center; margin-top: 22px; font-size: 13px; }
    @media (max-width: 820px) { .grid { grid-template-columns: 1fr; } header { align-items: flex-start; } .pill { display: none; } pre { height: 300px; } }
  </style>
</head>
<body>
  <main class="shell">
    <header>
      <div class="brand"><div class="mark">↗</div><div><h1>RepoShuttle</h1><p class="subtitle">Full Git history. Independent destination. No forks or transfers.</p></div></div>
      <div class="pill">Local-only UI · v__VERSION__</div>
    </header>
    <div id="notice" class="notice"></div>
    <div class="grid">
      <section class="card">
        <h2>Migration setup</h2>
        <label for="sourceToken">Source access token</label>
        <div class="token-row"><input id="sourceToken" type="password" autocomplete="off" placeholder="Leave blank to use .env"><span id="sourceConfigured" class="configured"></span></div>
        <label for="destinationToken">Destination access token</label>
        <div class="token-row"><input id="destinationToken" type="password" autocomplete="off" placeholder="Leave blank to use .env"><span id="destinationConfigured" class="configured"></span></div>
        <label for="repositories">Repositories</label>
        <textarea id="repositories" spellcheck="false" placeholder="project-one&#10;project-two&#10;SourceUser/project-three"></textarea>
        <div class="hint">One repository per line. Names, OWNER/NAME, and GitHub URLs are accepted.</div>
        <div class="checks">
          <label><input id="copyAll" type="checkbox"> Copy every accessible source repository</label>
          <label><input id="saveTokens" type="checkbox"> Save tokens to local .env</label>
          <label><input id="dryRun" type="checkbox"> Preflight only</label>
        </div>
        <div class="actions">
          <button id="startButton">Validate &amp; start</button>
          <button id="saveListButton" class="secondary">Save repository list</button>
        </div>
      </section>
      <section class="card">
        <div class="status-head"><h2>Progress</h2><span id="phase" class="status">Idle</span></div>
        <div class="progress"><div id="bar" class="bar"></div></div>
        <div class="summary"><span id="current">Ready</span><span id="count">0 / 0</span></div>
        <pre id="logs">Waiting to begin…</pre>
      </section>
    </div>
    <footer>Tokens stay on this computer. Existing destination repositories are never overwritten.</footer>
  </main>
  <script>
    const key = document.querySelector('meta[name="copier-key"]').content;
    const $ = id => document.getElementById(id);
    const headers = {'Content-Type': 'application/json', 'X-Copier-Key': key};
    const showError = message => { $('notice').textContent = message; $('notice').style.display = 'block'; };
    const clearError = () => $('notice').style.display = 'none';
    async function api(path, options = {}) {
      const response = await fetch(path, {...options, headers: {...headers, ...(options.headers || {})}});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
      return data;
    }
    async function loadConfig() {
      const data = await api('/api/config');
      $('repositories').value = data.repository_text || '';
      $('sourceConfigured').textContent = data.source_token_configured ? 'configured' : '';
      $('destinationConfigured').textContent = data.destination_token_configured ? 'configured' : '';
      if (!data.dependencies.git || !data.dependencies.git_lfs) showError('Dependencies are missing. Close this window and run the platform launcher again.');
    }
    async function start() {
      clearError();
      $('startButton').disabled = true;
      try {
        await api('/api/start', {method: 'POST', body: JSON.stringify({
          source_token: $('sourceToken').value,
          destination_token: $('destinationToken').value,
          repository_text: $('repositories').value,
          copy_all: $('copyAll').checked,
          save_tokens: $('saveTokens').checked,
          dry_run: $('dryRun').checked
        })});
        $('sourceToken').value = ''; $('destinationToken').value = '';
      } catch (error) { showError(error.message); $('startButton').disabled = false; }
    }
    async function saveList() {
      clearError();
      try {
        await api('/api/repositories', {method: 'POST', body: JSON.stringify({repository_text: $('repositories').value})});
        $('saveListButton').textContent = 'Saved';
        setTimeout(() => $('saveListButton').textContent = 'Save repository list', 1300);
      } catch (error) { showError(error.message); }
    }
    async function poll() {
      try {
        const s = await api('/api/status');
        $('phase').textContent = s.phase.replaceAll('-', ' ');
        $('current').textContent = s.current || (s.running ? 'Working…' : 'Ready');
        $('count').textContent = `${s.completed} / ${s.total}`;
        $('bar').style.width = `${s.total ? Math.round(s.completed / s.total * 100) : 0}%`;
        $('logs').textContent = s.logs.length ? s.logs.join('\n') : 'Waiting to begin…';
        $('logs').scrollTop = $('logs').scrollHeight;
        $('startButton').disabled = s.running;
        if (s.error) showError(s.error);
      } catch (error) { showError(error.message); }
    }
    $('startButton').addEventListener('click', start);
    $('saveListButton').addEventListener('click', saveList);
    loadConfig().catch(error => showError(error.message));
    poll(); setInterval(poll, 900);
  </script>
</body>
</html>"""


class CopierRequestHandler(BaseHTTPRequestHandler):
    server_version = "GitHubRepoCopier/1.0"

    @property
    def app(self) -> "CopierHTTPServer":
        return self.server  # type: ignore[return-value]

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _security_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline'; connect-src 'self'; "
            "img-src 'self' data:; frame-ancestors 'none'",
        )

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self._security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        return secrets.compare_digest(
            self.headers.get("X-Copier-Key", ""),
            self.app.request_key,
        )

    def _read_json(self) -> dict[str, Any]:
        if self.headers.get("Content-Type", "").split(";", 1)[0] != "application/json":
            raise ValidationError("Content-Type must be application/json")
        length = int(self.headers.get("Content-Length", "0"))
        if length > 2_000_000:
            raise ValidationError("request is too large")
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self) -> None:
        if self.path == "/":
            body = (
                HTML.replace("__REQUEST_KEY__", self.app.request_key)
                .replace("__VERSION__", VERSION)
                .encode("utf-8")
            )
            self.send_response(HTTPStatus.OK)
            self._security_headers()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if not self._authorized():
            self._send_json({"error": "unauthorized"}, HTTPStatus.FORBIDDEN)
            return
        if self.path == "/api/config":
            payload: dict[str, Any] = self.app.config.public_config()
            payload.update(
                {
                    "repository_text": self.app.config.load_repository_text(),
                    "dependencies": dependency_status(),
                    "version": VERSION,
                }
            )
            self._send_json(payload)
        elif self.path == "/api/status":
            self._send_json(self.app.state.snapshot())
        else:
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if not self._authorized():
            self._send_json({"error": "unauthorized"}, HTTPStatus.FORBIDDEN)
            return
        try:
            payload = self._read_json()
            if self.path == "/api/repositories":
                text = str(payload.get("repository_text", ""))
                self.app.config.save_repository_text(text)
                self._send_json({"ok": True})
                return
            if self.path != "/api/start":
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                return
            if self.app.state.snapshot()["running"]:
                raise CopierError("a copy operation is already running")

            configured_source, configured_destination = self.app.config.load_tokens()
            source_token = str(payload.get("source_token", "")).strip()
            destination_token = str(payload.get("destination_token", "")).strip()
            source_token = source_token or configured_source
            destination_token = destination_token or configured_destination
            if not source_token or not destination_token:
                raise ValidationError("both account tokens are required")

            repository_text = str(payload.get("repository_text", ""))
            self.app.config.save_repository_text(repository_text)
            copy_all = require_json_boolean(payload, "copy_all")
            save_tokens = require_json_boolean(payload, "save_tokens")
            dry_run = require_json_boolean(payload, "dry_run")

            if save_tokens:
                self.app.config.save_tokens(source_token, destination_token)

            request = CopyRequest(
                source_token=source_token,
                destination_token=destination_token,
                repository_text=repository_text,
                copy_all=copy_all,
                dry_run=dry_run,
            )
            self.app.state.reserve()
            thread = threading.Thread(
                target=self.app.service.execute,
                args=(request,),
                daemon=True,
                name="repository-copy",
            )
            thread.start()
            self._send_json({"ok": True}, HTTPStatus.ACCEPTED)
        except (CopierError, ValueError, json.JSONDecodeError) as error:
            self._send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)


class CopierHTTPServer(ThreadingHTTPServer):
    def __init__(
        self,
        address: tuple[str, int],
        config: ConfigStore,
        state: AppState,
    ):
        super().__init__(address, CopierRequestHandler)
        self.config = config
        self.state = state
        self.service = MigrationService(state)
        self.request_key = secrets.token_urlsafe(32)


def run_ui(port: int, open_browser: bool) -> None:
    require_dependencies()
    config = ConfigStore()
    state = AppState()
    server = CopierHTTPServer(("127.0.0.1", port), config, state)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    print(f"{APP_NAME} {VERSION}")
    print(f"Local UI: {url}")
    print("Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        server.server_close()


def run_cli(arguments: argparse.Namespace) -> int:
    require_dependencies()
    config = ConfigStore()
    source_token, destination_token = config.load_tokens()
    if not source_token or not destination_token:
        raise CopierError("add both tokens to .env before using CLI mode")
    if arguments.all:
        repository_text = ""
    else:
        repository_file = Path(arguments.file or config.repository_path)
        repository_text = repository_file.read_text(encoding="utf-8")
    state = AppState()
    service = MigrationService(state)
    service.execute(
        CopyRequest(
            source_token,
            destination_token,
            repository_text,
            copy_all=arguments.all,
            dry_run=arguments.dry_run,
        )
    )
    for line in state.snapshot()["logs"]:
        print(line)
    return 1 if state.snapshot()["error"] else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--ui", action="store_true", help="launch the local web UI")
    parser.add_argument("--cli", action="store_true", help="run without the UI")
    parser.add_argument("--port", type=int, default=0, help="UI port; 0 chooses one")
    parser.add_argument("--no-browser", action="store_true", help="do not open browser")
    parser.add_argument("--file", help="repository-list file for CLI mode")
    parser.add_argument("--all", action="store_true", help="copy all source repositories")
    parser.add_argument("--dry-run", action="store_true", help="preflight without copying")
    return parser


def main() -> int:
    arguments = build_parser().parse_args()
    try:
        if arguments.cli:
            return run_cli(arguments)
        run_ui(arguments.port, not arguments.no_browser)
        return 0
    except CopierError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
