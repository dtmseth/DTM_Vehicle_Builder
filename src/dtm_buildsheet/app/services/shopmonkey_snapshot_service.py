"""Durable, display-only snapshots for slow Shopmonkey read views."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from ...paths import AppPaths
from ...storage.local import LocalStorageProvider


logger = logging.getLogger(__name__)
_MAX_AGE_SECONDS = 6 * 60 * 60
_SNAPSHOT_NAMES = frozenset({"projects", "yard-tag-candidates"})


def _snapshot_path(paths: AppPaths, name: str):
    if name not in _SNAPSHOT_NAMES:
        raise ValueError("Unknown Shopmonkey snapshot")
    return paths.workspace_dir / ".cache" / "shopmonkey" / f"{name}.json"


def read_snapshot(paths: AppPaths, name: str) -> dict[str, Any]:
    """Return a recent local snapshot without contacting Shopmonkey."""
    path = _snapshot_path(paths, name)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        saved_at = float(document.get("saved_at") or 0)
        value = document.get("value")
        if not saved_at or value is None or time.time() - saved_at > _MAX_AGE_SECONDS:
            return {"ok": True, "cached": False}
        return {"ok": True, "cached": True, "saved_at": saved_at, "value": value}
    except (FileNotFoundError, OSError, ValueError, TypeError, json.JSONDecodeError):
        return {"ok": True, "cached": False}


def write_snapshot(paths: AppPaths, name: str, value: Any) -> bool:
    """Best-effort cache write; live Shopmonkey reads must never depend on it."""
    try:
        LocalStorageProvider().write_text(
            str(_snapshot_path(paths, name)),
            json.dumps({"saved_at": time.time(), "value": value}, separators=(",", ":")),
        )
        return True
    except (OSError, TypeError, ValueError):
        logger.warning("Could not write Shopmonkey %s display snapshot", name, exc_info=True)
        return False


def invalidate_snapshots(paths: AppPaths, *names: str) -> None:
    """Remove snapshots after an explicit Shopmonkey status write."""
    for name in names or tuple(_SNAPSHOT_NAMES):
        try:
            _snapshot_path(paths, name).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not invalidate Shopmonkey %s display snapshot", name)
