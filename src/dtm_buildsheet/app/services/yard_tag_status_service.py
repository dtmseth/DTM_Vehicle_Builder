"""Yard-tag print history; tagged status remains authoritative in Shopmonkey."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from typing import Any

from ...paths import AppPaths


PRINT_REGISTRY_FILENAME = "temporary_vehicle_tag_prints.json"
_lock = threading.RLock()


def normalize_vin(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())[:17]


def _path(paths: AppPaths):
    return paths.workspace_dir / PRINT_REGISTRY_FILENAME


def load_registry(paths: AppPaths) -> dict[str, Any]:
    try:
        value = json.loads(_path(paths).read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {"schema_version": 2, "vins": {}, "items": {}}
    vins = value.get("vins") if isinstance(value, dict) else None
    items = value.get("items") if isinstance(value, dict) else None
    return {
        "schema_version": 2,
        "vins": vins if isinstance(vins, dict) else {},
        "items": items if isinstance(items, dict) else {},
    }


def printed_state(vin: Any, paths: AppPaths) -> dict[str, Any] | None:
    normalized = normalize_vin(vin)
    if len(normalized) != 17:
        return None
    state = load_registry(paths)["vins"].get(normalized)
    return state if isinstance(state, dict) else None


def printed_item_state(
    batch_id: Any, item_id: Any, paths: AppPaths,
) -> dict[str, Any] | None:
    key = f"{str(batch_id or '').strip()}:{str(item_id or '').strip()}"
    state = load_registry(paths)["items"].get(key)
    if isinstance(state, dict):
        return state
    return None


def print_fingerprint(item: dict[str, Any]) -> str:
    fields = {
        "agency": str(item.get("agency") or "").strip(),
        "vin": normalize_vin(item.get("vin")),
        "quote_number": str(item.get("quote_number") or "").strip(),
        "date_received": str(item.get("date_received") or "").strip(),
    }
    encoded = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def record_printed_batch(
    batch: dict[str, Any], paths: AppPaths, *, printer_name: str,
) -> None:
    """Record an accepted print job without changing tagged status."""
    with _lock:
        registry = load_registry(paths)
        printed_at = datetime.now(timezone.utc).isoformat()
        for item in batch.get("items") or []:
            vin = normalize_vin(item.get("vin"))
            item_id = str(item.get("item_id") or "").strip()
            batch_id = str(batch.get("batch_id") or "").strip()
            if item_id and batch_id:
                item_key = f"{batch_id}:{item_id}"
                prior_item = registry["items"].get(item_key)
                item_count = (
                    int(prior_item.get("print_count") or 0)
                    if isinstance(prior_item, dict) else 0
                )
                registry["items"][item_key] = {
                    "last_printed_at": printed_at,
                    "print_count": item_count + 1,
                    "vin": vin,
                    "last_printer": str(printer_name or "")[:160],
                    "fingerprint": print_fingerprint(item),
                }
            if len(vin) == 17:
                prior = registry["vins"].get(vin)
                count = int(prior.get("print_count") or 0) if isinstance(prior, dict) else 0
                registry["vins"][vin] = {
                    "last_printed_at": printed_at,
                    "print_count": count + 1,
                    "last_batch_id": str(batch.get("batch_id") or ""),
                    "last_printer": str(printer_name or "")[:160],
                }
        target = _path(paths)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(registry, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(target)
