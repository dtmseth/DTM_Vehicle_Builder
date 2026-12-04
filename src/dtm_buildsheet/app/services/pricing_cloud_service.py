"""Best-effort SharePoint durability for Pricing Center files.

The local SQLite database remains the working copy. In cloud-enabled Builder
sessions this module mirrors a transactionally copied database plus source and
export artifacts into the existing SharePoint-backed StorageProvider. A new
device can hydrate the working database before it is initialized.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from .shared_work_service import _cloud_storage

logger = logging.getLogger(__name__)

REMOTE_ROOT = "Pricing Center"
REMOTE_DATABASE = f"{REMOTE_ROOT}/pricing_center.sqlite3"

_queue_lock = threading.Lock()
_pending: dict[str, tuple[Path, str, bool]] = {}
_running = False
_database_sync_lock = threading.RLock()
_database_dirty: set[Path] = set()
_last_remote_check: dict[Path, float] = {}
_REMOTE_CHECK_SECONDS = 15.0

_SHARED_TABLES = (
    "rules", "presets", "import_sessions", "snapshots", "runs", "artifacts", "reference_cache",
)
_PRIMARY_KEYS = {
    "rules": "id", "presets": "id", "import_sessions": "id", "snapshots": "id",
    "runs": "id", "artifacts": "id", "reference_cache": "key",
}
_PATH_COLUMNS = {
    "import_sessions": {"source_path", "matrix_path", "normalized_path"},
    "snapshots": {"rows_path"},
    "runs": {"review_path", "artifact_path"},
    "artifacts": {"path"},
}


def hydrate_database_if_missing(database: Path) -> bool:
    """Restore the shared working database only when no local copy exists."""
    if database.exists():
        return False
    storage = _cloud_storage()
    if storage is None:
        return False
    try:
        content = storage.read_bytes(REMOTE_DATABASE)
        if not content.startswith(b"SQLite format 3\x00"):
            logger.warning("Pricing Center cloud database did not have a SQLite header")
            return False
        _write_database_atomically(database, content)
        return True
    except Exception:
        # A missing remote database is expected on first use. Local creation
        # proceeds and the next committed change will seed SharePoint.
        return False


def sync_database_from_cloud(database: Path) -> bool:
    """Merge the shared Pricing Center index into an existing user profile.

    The original one-time hydration left established profiles permanently
    stale. This bounded refresh keeps every signed-in user on the same set of
    imports and exports while retaining local-only rows until they can be
    mirrored back to SharePoint.
    """

    database = Path(database)
    database_key = database.resolve()
    storage = _cloud_storage()
    if storage is None:
        return False
    with _database_sync_lock:
        if database_key in _database_dirty:
            return False
        now = time.monotonic()
        if now - _last_remote_check.get(database_key, 0.0) < _REMOTE_CHECK_SECONDS:
            return False
        _last_remote_check[database_key] = now
        try:
            content = storage.read_bytes(REMOTE_DATABASE)
        except FileNotFoundError:
            return False
        except Exception:
            logger.warning("Pricing Center shared database could not be refreshed")
            return False
        if not content.startswith(b"SQLite format 3\x00"):
            logger.warning("Pricing Center cloud database did not have a SQLite header")
            return False
        if not database.exists():
            _write_database_atomically(database, content)
            return True
        try:
            changed, local_only = _merge_database_content(database, content)
        except (OSError, sqlite3.DatabaseError):
            logger.warning("Pricing Center shared database could not be merged")
            return False
    if local_only:
        mirror_database_in_background(database)
    return changed


def restore_file_if_missing(local_path: Path, remote_relative_path: str) -> bool:
    """Download one shared Pricing Center file without replacing local work."""

    local_path = Path(local_path)
    if local_path.is_file():
        return True
    storage = _cloud_storage()
    if storage is None:
        return False
    safe_relative = "/".join(
        segment for segment in str(remote_relative_path).replace("\\", "/").split("/")
        if segment not in {"", ".", ".."}
    )
    if not safe_relative:
        return False
    try:
        content = storage.read_bytes(f"{REMOTE_ROOT}/{safe_relative}")
        local_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = local_path.with_name(f".{local_path.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_bytes(content)
        temporary.replace(local_path)
        return True
    except Exception:
        return False


def _write_database_atomically(database: Path, content: bytes) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    temporary = database.with_name(f".{database.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_bytes(content)
    temporary.replace(database)


def _merge_database_content(database: Path, content: bytes) -> tuple[bool, bool]:
    remote_path = database.with_name(f".{database.name}.{uuid.uuid4().hex}.remote")
    remote_path.write_bytes(content)
    changed = False
    local_only = False
    try:
        with sqlite3.connect(database) as local, sqlite3.connect(remote_path) as remote:
            local.row_factory = sqlite3.Row
            remote.row_factory = sqlite3.Row
            remote_tables = {
                row[0] for row in remote.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            local_tables = {
                row[0] for row in local.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "import_sessions" not in local_tables:
                raise sqlite3.DatabaseError("local pricing database is not initialized")
            for table in _SHARED_TABLES:
                if table not in remote_tables or table not in local_tables:
                    continue
                primary_key = _PRIMARY_KEYS[table]
                remote_rows = [dict(row) for row in remote.execute(f"SELECT * FROM {table}")]
                local_rows = {
                    str(row[primary_key]): dict(row)
                    for row in local.execute(f"SELECT * FROM {table}")
                }
                remote_ids = {str(row[primary_key]) for row in remote_rows}
                if set(local_rows) - remote_ids:
                    local_only = True
                for row in remote_rows:
                    row_id = str(row[primary_key])
                    current = local_rows.get(row_id)
                    if current is not None and not _remote_row_wins(table, current, row):
                        continue
                    columns = list(row)
                    placeholders = ",".join("?" for _ in columns)
                    local.execute(
                        f"INSERT OR REPLACE INTO {table} ({','.join(columns)}) VALUES ({placeholders})",
                        [row[column] for column in columns],
                    )
                    changed = True
    finally:
        remote_path.unlink(missing_ok=True)
    return changed, local_only


def _remote_row_wins(table: str, local: dict, remote: dict) -> bool:
    ignored = _PATH_COLUMNS.get(table, set())
    local_logical = {key: value for key, value in local.items() if key not in ignored}
    remote_logical = {key: value for key, value in remote.items() if key not in ignored}
    if local_logical == remote_logical:
        return False
    timestamp = "updated_at" if "updated_at" in remote else "created_at" if "created_at" in remote else ""
    if timestamp and str(remote.get(timestamp) or "") < str(local.get(timestamp) or ""):
        return False
    return True


def mirror_database_in_background(database: Path) -> None:
    _queue(database, REMOTE_DATABASE, sqlite_snapshot=True)


def mirror_file_in_background(local_path: Path, remote_relative_path: str) -> None:
    safe_relative = "/".join(
        segment for segment in str(remote_relative_path).replace("\\", "/").split("/")
        if segment not in {"", ".", ".."}
    )
    if not safe_relative:
        return
    _queue(local_path, f"{REMOTE_ROOT}/{safe_relative}", sqlite_snapshot=False)


def _queue(local_path: Path, remote_path: str, *, sqlite_snapshot: bool) -> None:
    global _running
    local_path = Path(local_path)
    with _queue_lock:
        _pending[remote_path] = (local_path, remote_path, sqlite_snapshot)
        if remote_path == REMOTE_DATABASE:
            _database_dirty.add(local_path.resolve())
        if _running:
            return
        _running = True
    threading.Thread(target=_drain, daemon=True, name="pricing-sharepoint-mirror").start()


def _drain() -> None:
    global _running
    while True:
        with _queue_lock:
            if not _pending:
                _running = False
                return
            _remote_key, work = _pending.popitem()
        local_path, remote_path, sqlite_snapshot = work
        storage = _cloud_storage()
        if storage is None:
            continue
        try:
            content = _sqlite_bytes(local_path) if sqlite_snapshot else local_path.read_bytes()
            storage.write_bytes(remote_path, content)
            if remote_path == REMOTE_DATABASE:
                with _queue_lock:
                    if REMOTE_DATABASE not in _pending:
                        _database_dirty.discard(local_path.resolve())
                _last_remote_check[local_path.resolve()] = time.monotonic()
        except Exception:
            logger.warning("Pricing Center SharePoint mirror failed for %s", remote_path)


def _sqlite_bytes(database: Path) -> bytes:
    temporary = database.with_name(f".{database.name}.{uuid.uuid4().hex}.backup")
    try:
        with sqlite3.connect(database) as source, sqlite3.connect(temporary) as destination:
            source.backup(destination)
        return temporary.read_bytes()
    finally:
        temporary.unlink(missing_ok=True)
