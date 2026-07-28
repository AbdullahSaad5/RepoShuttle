"""GitHub REST adapter."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import VERSION
from .errors import CopierError

GITHUB_API = "https://api.github.com"


def authorization_header(token: str) -> str:
    """Select the GitHub-supported scheme for each personal access token type."""
    scheme = "Bearer" if token.startswith("github_pat_") else "token"
    return f"{scheme} {token}"


class GitHubClient:
    """Small interface over all GitHub behavior the migration module needs."""

    def __init__(self, token: str):
        self.token = token

    def request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            f"{GITHUB_API}{path}",
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": authorization_header(self.token),
                "User-Agent": f"reposhuttle/{VERSION}",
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
                detail = json.loads(error.read().decode("utf-8")).get("message", "")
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
        owner = urllib.parse.quote(owner, safe="")
        name = urllib.parse.quote(name, safe="")
        return self.request("GET", f"/repos/{owner}/{name}")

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
                "GET", f"/user/repos?affiliation=owner&per_page=100&page={page}"
            )
            names.extend(
                repository["name"]
                for repository in repositories
                if repository["owner"]["login"].casefold() == owner.casefold()
            )
            if len(repositories) < 100:
                return names
            page += 1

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
        owner = urllib.parse.quote(owner, safe="")
        name = urllib.parse.quote(name, safe="")
        self.request("PATCH", f"/repos/{owner}/{name}", updates)
