"""Portable token and repository-list persistence."""

from __future__ import annotations

import os
import platform
import stat
from pathlib import Path


def default_config_root() -> Path:
    """Use source-folder files when portable, otherwise per-user configuration."""
    source_root = Path(__file__).resolve().parents[1]
    if (source_root / ".env.example").exists():
        return source_root
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", Path.home())) / "RepoShuttle"
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "RepoShuttle"
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "reposhuttle"


class ConfigStore:
    """Owns the complete local configuration lifecycle."""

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
        self.env_path.write_text(
            "# Keep this file private. Do not paste its contents into chat.\n"
            f"SOURCE_GITHUB_TOKEN={source_token}\n"
            f"DESTINATION_GITHUB_TOKEN={destination_token}\n",
            encoding="utf-8",
        )
        if os.name != "nt":
            self.env_path.chmod(stat.S_IRUSR | stat.S_IWUSR)

    def public_config(self) -> dict[str, bool | str]:
        source_token, destination_token = self.load_tokens()
        return {
            "source_token_configured": bool(source_token),
            "destination_token_configured": bool(destination_token),
            "source_token_hint": self._token_hint(source_token),
            "destination_token_hint": self._token_hint(destination_token),
        }

    @staticmethod
    def _token_hint(token: str) -> str:
        if not token:
            return ""
        if len(token) <= 8:
            return "saved token"
        return f"{token[:4]}…{token[-4:]}"

    def load_repository_text(self) -> str:
        if not self.repository_path.exists():
            return ""
        return self.repository_path.read_text(encoding="utf-8")

    def save_repository_text(self, text: str) -> None:
        self.repository_path.write_text(text.rstrip() + "\n", encoding="utf-8")
