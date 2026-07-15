"""Local-only, allowlisted environment settings."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

REQUIRED_KEYS = ("OPENAI_API_KEY", "DATABASE_URL")
OPTIONAL_DEFAULTS = {
    "MEM01_LLM_MODEL": "gpt-5.6-sol",
    "MEM01_EMBEDDING_MODEL": "text-embedding-3-small",
    "MEM01_EMBEDDING_DIM": "1536",
}
ALLOWED_KEYS = frozenset((*REQUIRED_KEYS, *OPTIONAL_DEFAULTS))


def _database_url_is_valid(value: str) -> bool:
    return value.startswith(("postgresql://", "postgres://"))


def _dimension_is_valid(value: str) -> bool:
    return value.isdigit() and int(value) > 0


def _dotenv_assignment(name: str, value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"{name}='{escaped}'"


def sanitize_error(error: BaseException) -> str:
    """Map unsafe exception text to one stable public message."""
    message = str(error).lower()
    if "sk-" in message or "openai" in message or "api key" in message:
        return "OpenAI configuration failed"
    if "postgres" in message or "database" in message or re.search(r"\w+://", message):
        return "Database configuration failed"
    return "Memory operation failed"


class SettingsService:
    """Validate and atomically update the project's fixed `.env` file."""

    def __init__(
        self,
        project_root: Path,
        environment: MutableMapping[str, str] | None = None,
    ) -> None:
        self.project_root = Path(project_root)
        self.env_file = self.project_root / ".env"
        self.environment = os.environ if environment is None else environment
        self.reload()

    def reload(self) -> None:
        if not self.env_file.exists():
            return
        for key, value in dotenv_values(self.env_file, interpolate=False).items():
            if (
                key in ALLOWED_KEYS
                and value is not None
                and value != ""
                and key not in self.environment
            ):
                self.environment[key] = value

    def status(self) -> dict[str, Any]:
        required = [
            {"name": name, "configured": bool(self.environment.get(name, "").strip())}
            for name in REQUIRED_KEYS
        ]
        optional = [
            {
                "name": name,
                "value": self.environment.get(name, default),
                "default": default,
            }
            for name, default in OPTIONAL_DEFAULTS.items()
        ]
        database_url = self.environment.get("DATABASE_URL", "")
        dimension = self.environment.get(
            "MEM01_EMBEDDING_DIM", OPTIONAL_DEFAULTS["MEM01_EMBEDDING_DIM"]
        )
        optional_models_valid = all(
            self.environment.get(name, default).strip()
            for name, default in OPTIONAL_DEFAULTS.items()
            if name != "MEM01_EMBEDDING_DIM"
        )
        return {
            "ready": (
                all(item["configured"] for item in required)
                and _database_url_is_valid(database_url)
                and _dimension_is_valid(dimension)
                and optional_models_valid
            ),
            "required": required,
            "optional": optional,
        }

    def update(
        self, values: dict[str, str], *, remove: list[str] | None = None
    ) -> dict[str, Any]:
        remove = remove or []
        unknown = (set(values) | set(remove)) - ALLOWED_KEYS
        if unknown:
            raise ValueError(f"Unsupported setting: {sorted(unknown)[0]}")
        effective = dict(values)
        for key in REQUIRED_KEYS:
            if key in effective and not effective[key].strip():
                effective.pop(key)
        database_url = effective.get("DATABASE_URL")
        if database_url and not _database_url_is_valid(database_url):
            raise ValueError("DATABASE_URL must use postgresql:// or postgres://")
        dimension = effective.get("MEM01_EMBEDDING_DIM")
        if dimension is not None and not _dimension_is_valid(dimension):
            raise ValueError("MEM01_EMBEDDING_DIM must be a positive integer")
        for key, value in effective.items():
            if not value.strip():
                raise ValueError(f"{key} cannot be blank")
            if "\n" in value or "\r" in value or "\x00" in value:
                raise ValueError(f"{key} contains unsupported characters")

        existing = (
            self.env_file.read_text(encoding="utf-8").splitlines()
            if self.env_file.exists()
            else []
        )
        updated: list[str] = []
        written: set[str] = set()
        for line in existing:
            name = line.split("=", 1)[0].strip() if "=" in line else ""
            if name in remove:
                continue
            if name in effective:
                updated.append(_dotenv_assignment(name, effective[name]))
                written.add(name)
            else:
                updated.append(line)
        for name, value in effective.items():
            if name not in written:
                updated.append(_dotenv_assignment(name, value))

        self.project_root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.project_root, delete=False
        ) as temporary:
            temporary.write("\n".join(updated).rstrip() + "\n")
            temporary_path = Path(temporary.name)
        os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, self.env_file)
        os.chmod(self.env_file, 0o600)
        for name in remove:
            self.environment.pop(name, None)
        for name, value in effective.items():
            self.environment[name] = value
        return self.status()
