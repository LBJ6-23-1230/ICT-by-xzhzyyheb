"""Select the same persistence backend in Flask and the standalone MCP service."""

import os
from pathlib import Path

from .repository import Repository


DEFAULT_REPOSITORY_PATH = Path(__file__).resolve().parents[2] / "data" / "repository.json"


def repository_path(override: str | Path | None = None) -> Path:
    configured = override or os.getenv("ZHIXUE_REPOSITORY")
    return Path(configured) if configured else DEFAULT_REPOSITORY_PATH


def open_repository(path: Path) -> Repository:
    spec = (os.getenv("ZHIXUE_DB") or "json").strip()
    backend, _, explicit = spec.partition(":")
    backend = backend.strip().lower() or "json"

    if backend == "postgresql":
        database_url = os.getenv("DATABASE_URL")
        if not database_url:
            raise RuntimeError("DATABASE_URL is required for PostgreSQL")
        from .postgresql_repository import PostgreSQLRepository

        # Validate the migration revision on startup without running migrations.
        return PostgreSQLRepository(database_url)
    if backend == "sqlite":
        from .sqlite_repository import SQLiteRepository

        target = Path(explicit.strip()) if explicit.strip() else path.with_suffix(".sqlite")
        return SQLiteRepository(target)
    if backend == "json":
        from .json_repository import JsonRepository

        path.parent.mkdir(parents=True, exist_ok=True)
        return JsonRepository(path)
    raise ValueError("ZHIXUE_DB 仅支持 json、sqlite、sqlite:<path> 和 postgresql")
