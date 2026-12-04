"""Vehicle-owned temporary yard tags assembled into printable batches.

Each saved tag belongs to a Shopmonkey vehicle/order association. Batch JSON is
retained only as an output composition and legacy migration source. The supplied
PDF template remains unchanged; generated PDFs are flattened so duplicate form
field names cannot leak values between vehicle pages.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import fitz

from ...paths import AppPaths
from ..adapters import wiring
from ..adapters.cloud.graph_drive_gateway import GraphDriveGateway
from . import (
    shopmonkey_project_service,
    shopmonkey_snapshot_service,
    vehicle_sale_service,
    yard_tag_status_service,
)


logger = logging.getLogger(__name__)

LOCAL_RECORD_FOLDER = "temporary_vehicle_tags"
VEHICLE_TAG_FOLDER = "temporary_vehicle_tags_by_vehicle"
VEHICLE_TAG_SYNC_FILENAME = "temporary_vehicle_tags_sync.json"
SHAREPOINT_ROOT = "Yard Tags"
SHAREPOINT_DATA_FOLDER = f"{SHAREPOINT_ROOT}/Record Data"
OUTPUT_FOLDER = "Forms/Temporary Vehicle Tags"
TEMPLATE_RELATIVE_PATH = Path("forms/lot_vehicle_tag_letter_sheet_trim.pdf")
ICE_AGENCY = "US Immigration & Customs Enforcement (ICE)"
AUTO_SYNC_RETRY_MINUTES = 15
REQUIRED_FIELDS: tuple[tuple[str, str], ...] = (
    ("agency", "Agency"),
    ("vin", "VIN"),
    ("quote_number", "Quote number"),
    ("date_received", "Date received"),
)
CUPS_TAG_PRINT_OPTIONS: tuple[str, ...] = (
    "media=Letter",
    "orientation-requested=4",
    "fit-to-page",
)
# The physical yard-tag stock already supplies these holes and perforation.
# Removing the duplicate PDF guides keeps normal printer feed variation invisible.
SHEET_HOLE_GUIDE_RECTS: tuple[tuple[float, float, float, float], ...] = (
    (126.72, 28.8, 161.28, 43.2),
    (630.72, 28.8, 665.28, 43.2),
    (126.72, 388.8, 161.28, 403.2),
    (630.72, 388.8, 665.28, 403.2),
)

_save_lock = threading.RLock()
_cloud_sync_lock = threading.RLock()
_publish_lock = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_id(value: Any, *, label: str) -> str:
    raw = str(value or "").strip()
    if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", raw):
        raise ValueError(f"{label} is invalid")
    return raw


def _normalized_vin(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())[:17]


def _clean(value: Any, *, limit: int = 4000) -> str:
    return str(value or "").strip()[:limit]


def _input_date(value: Any) -> str:
    raw = str(value or "").strip()
    for pattern in (
        "%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%m%d%Y",
        "%m/%d/%y", "%m-%d-%y", "%m%d%y",
    ):
        try:
            return datetime.strptime(raw, pattern).strftime("%m/%d/%y")
        except ValueError:
            pass
    return raw[:8]


def _valid_input_date(value: Any) -> bool:
    normalized = _input_date(value)
    if not re.fullmatch(r"\d{2}/\d{2}/\d{2}", normalized):
        return False
    try:
        datetime.strptime(normalized, "%m/%d/%y")
        return True
    except ValueError:
        return False


def _record_dir(paths: AppPaths) -> Path:
    target = paths.workspace_dir / LOCAL_RECORD_FOLDER
    target.mkdir(parents=True, exist_ok=True)
    return target


def _record_path(paths: AppPaths, batch_id: str) -> Path:
    return _record_dir(paths) / f"{_safe_id(batch_id, label='Temporary tag batch ID')}.json"


def _record_printed_vins(
    batch: dict[str, Any], paths: AppPaths, *, printer_name: str,
) -> None:
    yard_tag_status_service.record_printed_batch(batch, paths, printer_name=printer_name)
    for item in batch.get("items") or []:
        state = yard_tag_status_service.printed_item_state(
            batch.get("batch_id"), item.get("item_id"), paths,
        )
        printed_at = (
            str(state.get("last_printed_at") or "")
            if isinstance(state, dict) else ""
        ) or _now()
        _upsert_vehicle_tag_record(
            item, batch, paths, printed_confirmed=True, printed_at=printed_at,
        )


def _tag_confirmation(batch: dict[str, Any], *, printer_name: str) -> dict[str, Any]:
    vehicles = []
    for item in batch.get("items") or []:
        vin = _normalized_vin(item.get("vin"))
        source_ids = list(dict.fromkeys(
            str(value or "").strip()
            for value in (item.get("source_ids") or [item.get("source_id")])
            if str(value or "").strip()
        ))
        vehicles.append({
            "item_id": str(item.get("item_id") or ""),
            "agency": _clean(item.get("agency"), limit=200),
            "vehicle_summary": _clean(item.get("vehicle_summary"), limit=240),
            "unit_number": _clean(item.get("unit_number"), limit=120),
            "quote_number": _clean(item.get("quote_number"), limit=80),
            "vin": vin,
            "order_ids": source_ids,
            "trackable": len(vin) == 17 and bool(source_ids),
        })
    return {
        "batch_id": str(batch.get("batch_id") or ""),
        "printer_name": _clean(printer_name, limit=160),
        "vehicles": vehicles,
        "item_ids": [vehicle["item_id"] for vehicle in vehicles],
        "trackable_count": sum(1 for vehicle in vehicles if vehicle["trackable"]),
        "printed": True,
    }


def confirm_batch_tagged(
    batch_id: str, paths: AppPaths, *, item_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Explicitly mark selected saved-tag vehicles in Shopmonkey."""
    batch = get_batch(batch_id, paths)
    selected_ids = {str(value or "").strip() for value in (item_ids or [])}
    selected = [
        item for item in batch.get("items") or []
        if not selected_ids or str(item.get("item_id") or "") in selected_ids
    ]
    order_ids = list(dict.fromkeys(
        str(order_id or "").strip()
        for item in selected
        for order_id in (item.get("source_ids") or [item.get("source_id")])
        if str(order_id or "").strip()
    ))
    result = shopmonkey_project_service.mark_orders_yard_tagged(order_ids)
    if result.get("ok"):
        shopmonkey_snapshot_service.invalidate_snapshots(paths)
    return result


def mark_vehicle_tagged(
    order_ids: list[str], paths: AppPaths, *, record_id: str = "",
) -> dict[str, Any]:
    result = shopmonkey_project_service.mark_orders_yard_tagged(order_ids)
    if result.get("ok"):
        shopmonkey_snapshot_service.invalidate_snapshots(paths)
    if not result.get("ok") or not record_id:
        return result
    try:
        record = _get_vehicle_tag_record(record_id, paths)
        now = _now()
        record.update({
            "physical_tag_confirmed": True,
            "physical_tag_confirmation_source": "shopmonkey_order_tag",
            "shopmonkey_tag_status_sync_pending": False,
            "shopmonkey_tag_status_synced_at": now,
            "updated_at": now,
        })
        _write_vehicle_tag_record(paths, record)
        _queue_vehicle_tag_publish(record)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("Shopmonkey tag status synced but local vehicle tag could not update: %s", exc)
    return result


def mark_vehicle_untagged(
    order_ids: list[str], paths: AppPaths, *, record_id: str = "",
) -> dict[str, Any]:
    """Clear physical-tag confirmation while preserving the saved/printed tag."""
    result = shopmonkey_project_service.mark_orders_yard_untagged(order_ids)
    if result.get("ok"):
        shopmonkey_snapshot_service.invalidate_snapshots(paths)
    if not result.get("ok") or not record_id:
        return result
    try:
        record = _get_vehicle_tag_record(record_id, paths)
        now = _now()
        record.update({
            "physical_tag_confirmed": False,
            "physical_tag_confirmation_source": "",
            "shopmonkey_tag_status_sync_pending": False,
            "shopmonkey_tag_status_sync_error": "",
            "shopmonkey_tag_status_synced_at": "",
            "updated_at": now,
        })
        _write_vehicle_tag_record(paths, record)
        _queue_vehicle_tag_publish(record)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("Shopmonkey tag status cleared but local vehicle tag could not update: %s", exc)
    return result


def _auto_sync_pending_tag_records(
    records: list[dict[str, Any]], saved_records: list[dict[str, Any]], paths: AppPaths,
) -> None:
    """Synchronize explicit local confirmations whenever an order becomes available."""
    saved_by_id = {
        str(saved.get("tag_record_id") or ""): saved
        for saved in saved_records
        if str(saved.get("tag_record_id") or "")
    }
    now = datetime.now(timezone.utc)
    eligible: list[tuple[dict[str, Any], dict[str, Any], list[str]]] = []
    for record in records:
        saved = saved_by_id.get(str(record.get("yard_tag_record_id") or ""))
        order_ids = list(dict.fromkeys(
            str(value or "").strip()
            for value in (record.get("source_ids") or [])
            if str(value or "").strip()
        ))
        if not (
            saved
            and saved.get("physical_tag_confirmed")
            and saved.get("shopmonkey_tag_status_sync_pending")
            and order_ids
            and not record.get("yard_tag_order_tagged")
        ):
            continue
        attempted_at = str(saved.get("shopmonkey_tag_status_sync_attempted_at") or "")
        try:
            attempted = datetime.fromisoformat(attempted_at.replace("Z", "+00:00"))
        except ValueError:
            attempted = None
        if attempted and attempted > now - timedelta(minutes=AUTO_SYNC_RETRY_MINUTES):
            continue
        eligible.append((record, saved, order_ids))
    if not eligible:
        return

    all_order_ids = list(dict.fromkeys(
        order_id for _record, _saved, order_ids in eligible for order_id in order_ids
    ))
    updated_order_ids: set[str] = set()
    errors: list[str] = []
    for index in range(0, len(all_order_ids), 20):
        result = shopmonkey_project_service.mark_orders_yard_tagged(
            all_order_ids[index:index + 20]
        )
        updated_order_ids.update(
            str(value)
            for key in ("updated_order_ids", "unchanged_order_ids")
            for value in result.get(key) or []
        )
        if result.get("error"):
            errors.append(str(result["error"]))

    attempted_at = _now()
    for record, saved, order_ids in eligible:
        synchronized = all(order_id in updated_order_ids for order_id in order_ids)
        saved.update({
            "shopmonkey_tag_status_sync_pending": not synchronized,
            "shopmonkey_tag_status_sync_attempted_at": attempted_at,
            "shopmonkey_tag_status_sync_error": "" if synchronized else (errors[0] if errors else "pending"),
            "updated_at": attempted_at,
        })
        if synchronized:
            saved.update({
                "physical_tag_confirmation_source": "shopmonkey_order_tag",
                "shopmonkey_tag_status_synced_at": attempted_at,
            })
            record.update({
                "yard_tag_order_tagged": True,
                "yard_tag_tagged": True,
                "yard_tag_status_source": "shopmonkey_order_tag",
                "yard_tag_shopmonkey_sync_pending": False,
            })
        else:
            record["yard_tag_shopmonkey_sync_pending"] = True
        _write_vehicle_tag_record(paths, saved)
        _queue_vehicle_tag_publish(saved)


def _pdf_filename(batch: dict[str, Any]) -> str:
    saved = str(batch.get("pdf_filename") or "").strip()
    if saved and Path(saved).name == saved and saved.casefold().endswith(".pdf"):
        return saved
    created = str(batch.get("created_at") or _now())[:10].replace("-", "")
    suffix = str(batch["batch_id"]).replace("-", "")[-6:].upper()
    return f"Temporary Vehicle Tags - {created} - {suffix}.pdf"


def _pdf_path(paths: AppPaths, batch: dict[str, Any]) -> Path:
    year = str(batch.get("created_at") or _now())[:4]
    if not re.fullmatch(r"20\d{2}", year):
        year = str(datetime.now().year)
    target = paths.workspace_output_dir / OUTPUT_FOLDER / year / _pdf_filename(batch)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _normalize_item(payload: dict[str, Any]) -> dict[str, Any]:
    item_id = _safe_id(
        payload.get("item_id") or str(uuid.uuid4()), label="Temporary tag item ID",
    )
    source_id = _clean(payload.get("source_id"), limit=300)
    raw_source_ids = payload.get("source_ids")
    source_id_values = raw_source_ids if isinstance(raw_source_ids, list) else [source_id]
    source_ids = list(dict.fromkeys(
        _clean(value, limit=300)
        for value in source_id_values
        if _clean(value, limit=300)
    ))
    return {
        "item_id": item_id,
        "source_type": _clean(payload.get("source_type"), limit=40),
        "source_id": source_id,
        "source_ids": source_ids,
        "vehicle_id": _clean(payload.get("vehicle_id"), limit=128),
        "customer_id": _clean(payload.get("customer_id"), limit=128),
        "source_label": _clean(payload.get("source_label"), limit=200),
        "agency": _clean(payload.get("agency"), limit=200),
        "vin": _normalized_vin(payload.get("vin")),
        "quote_number": _clean(payload.get("quote_number"), limit=80),
        "date_received": _input_date(payload.get("date_received")),
        "vehicle_summary": _clean(payload.get("vehicle_summary"), limit=240),
        "unit_number": _clean(payload.get("unit_number"), limit=120),
    }


def _automatic_batch_name(items: list[dict[str, str]], created_at: str) -> str:
    agencies: list[str] = []
    seen: set[str] = set()
    for item in items:
        agency = _clean(item.get("agency"), limit=200)
        key = agency.casefold()
        if agency and key not in seen:
            seen.add(key)
            agencies.append(agency)
    try:
        created_label = datetime.fromisoformat(
            created_at.replace("Z", "+00:00")
        ).astimezone().strftime("%m-%d-%Y")
    except ValueError:
        created_label = created_at[:10] or datetime.now().strftime("%m-%d-%Y")
    prefix = " + ".join(agencies) if agencies else "Yard Tags"
    suffix = f" - {created_label}"
    return f"{prefix[:max(1, 160 - len(suffix))]}{suffix}"


def _normalize_batch(
    payload: dict[str, Any], *, existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    current = dict(existing or {})
    batch_id = _safe_id(
        payload.get("batch_id") or current.get("batch_id") or str(uuid.uuid4()),
        label="Temporary tag batch ID",
    )
    created_at = str(current.get("created_at") or payload.get("created_at") or _now())
    raw_items = payload.get("items", current.get("items", []))
    if not isinstance(raw_items, list):
        raise ValueError("Temporary tag items must be a list")
    items = [_normalize_item(item) for item in raw_items if isinstance(item, dict)]
    batch: dict[str, Any] = {
        "schema_version": 1,
        "batch_id": batch_id,
        "name": _automatic_batch_name(items, created_at),
        "created_at": created_at,
        "updated_at": _now(),
        "items": items,
    }
    batch["pdf_filename"] = _pdf_filename({**current, **batch})
    batch["pdf_path"] = str(current.get("pdf_path") or "")
    return batch


def _write_record(paths: AppPaths, batch: dict[str, Any]) -> None:
    target = _record_path(paths, batch["batch_id"])
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(batch, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(target)


def _load_records(paths: AppPaths) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(_record_dir(paths).glob("*.json")):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                records.append(value)
        except (OSError, json.JSONDecodeError):
            logger.warning("Could not read temporary tag batch %s", path.name)
    records.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    return records


def _vehicle_tag_dir(paths: AppPaths) -> Path:
    target = paths.workspace_dir / VEHICLE_TAG_FOLDER
    target.mkdir(parents=True, exist_ok=True)
    return target


def _load_vehicle_tag_records(paths: AppPaths) -> list[dict[str, Any]]:
    records = []
    for path in sorted(_vehicle_tag_dir(paths).glob("*.json")):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict) and value.get("tag_record_id"):
                records.append(value)
        except (OSError, json.JSONDecodeError):
            logger.warning("Could not read vehicle yard-tag record %s", path.name)
    records.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    return records


def _get_vehicle_tag_record(record_id: str, paths: AppPaths) -> dict[str, Any]:
    safe_record_id = _safe_id(record_id, label="Vehicle tag record ID")
    path = _vehicle_tag_dir(paths) / f"{safe_record_id}.json"
    if not path.is_file():
        raise FileNotFoundError("The saved vehicle tag was not found")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("tag_record_id") != safe_record_id:
        raise ValueError("The saved vehicle tag is invalid")
    return value


def _write_vehicle_tag_record(paths: AppPaths, record: dict[str, Any]) -> None:
    record_id = _safe_id(record.get("tag_record_id"), label="Vehicle tag record ID")
    target = _vehicle_tag_dir(paths) / f"{record_id}.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(target)


def _cloud_gateway() -> GraphDriveGateway | None:
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("DTM_ALLOW_CLOUD_IN_TESTS"):
        return None
    if not wiring._cloud_flag_enabled():  # noqa: SLF001
        return None
    try:
        from ..adapters.cloud.config import load_cloud_config_from_env

        config = load_cloud_config_from_env()
        return GraphDriveGateway.from_active_cloud(config, library_names=(
            config.company_library_name,
            config.company_library_internal_name,
            config.exports_library_name,
            config.exports_library_internal_name,
        ))
    except Exception:
        logger.warning("Yard Tag SharePoint library is unavailable")
        return None


def _sync_metadata_path(paths: AppPaths) -> Path:
    return paths.workspace_dir / VEHICLE_TAG_SYNC_FILENAME


def _load_sync_metadata(paths: AppPaths) -> dict[str, Any]:
    try:
        value = json.loads(_sync_metadata_path(paths).read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {"schema_version": 1, "records": {}}
    if not isinstance(value, dict) or not isinstance(value.get("records"), dict):
        return {"schema_version": 1, "records": {}}
    return value


def _write_sync_metadata(paths: AppPaths, metadata: dict[str, Any]) -> None:
    target = _sync_metadata_path(paths)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(metadata, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(target)


def _upload_vehicle_tag_record(
    gateway: GraphDriveGateway, record: dict[str, Any],
) -> dict[str, Any]:
    record_id = _safe_id(record.get("tag_record_id"), label="Vehicle tag record ID")
    gateway.ensure_folder(SHAREPOINT_DATA_FOLDER)
    payload = json.dumps(record, indent=2, sort_keys=True).encode("utf-8")
    return gateway.upload_file(f"{SHAREPOINT_DATA_FOLDER}/{record_id}.json", payload)


def _publish_vehicle_tag_record(record: dict[str, Any]) -> None:
    with _publish_lock:
        gateway = _cloud_gateway()
        if gateway is None:
            return
        try:
            _upload_vehicle_tag_record(gateway, record)
        except Exception:
            logger.exception(
                "Could not publish Yard Tag record %s", record.get("tag_record_id"),
            )


def _queue_vehicle_tag_publish(record: dict[str, Any]) -> None:
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("DTM_ALLOW_CLOUD_IN_TESTS"):
        return
    if not wiring._cloud_flag_enabled():  # noqa: SLF001
        return
    record_copy = json.loads(json.dumps(record))
    threading.Thread(
        target=_publish_vehicle_tag_record,
        args=(record_copy,),
        name=f"yard-tag-{str(record.get('tag_record_id') or '')[-6:]}",
        daemon=True,
    ).start()


def sync_vehicle_tag_records(paths: AppPaths) -> dict[str, int]:
    """Merge canonical Yard Tag records with the shared SharePoint registry."""
    result = {"downloaded": 0, "uploaded": 0}
    gateway = _cloud_gateway()
    if gateway is None:
        return result
    with _cloud_sync_lock:
        local_records = {
            str(record.get("tag_record_id") or ""): record
            for record in _load_vehicle_tag_records(paths)
            if str(record.get("tag_record_id") or "")
        }
        metadata = _load_sync_metadata(paths)
        metadata_records = metadata["records"]
        try:
            children = gateway.list_children(SHAREPOINT_DATA_FOLDER)
        except FileNotFoundError:
            children = []
        except Exception:
            logger.warning("Could not list shared Yard Tag records")
            return result

        remote_ids: set[str] = set()
        for item in children:
            name = str(item.get("name") or "")
            item_id = str(item.get("id") or "")
            if not name.casefold().endswith(".json") or not item_id:
                continue
            try:
                record_id = _safe_id(Path(name).stem, label="Vehicle tag record ID")
            except ValueError:
                continue
            remote_ids.add(record_id)
            last_modified = str(item.get("lastModifiedDateTime") or "")
            cached = metadata_records.get(record_id)
            local = local_records.get(record_id)
            if (
                local is not None
                and isinstance(cached, dict)
                and last_modified
                and cached.get("last_modified") == last_modified
            ):
                if str(local.get("updated_at") or "") <= str(
                    cached.get("record_updated_at") or ""
                ):
                    continue
                uploaded = _upload_vehicle_tag_record(gateway, local)
                metadata_records[record_id] = {
                    "last_modified": str(uploaded.get("lastModifiedDateTime") or ""),
                    "record_updated_at": str(local.get("updated_at") or ""),
                }
                result["uploaded"] += 1
                continue
            try:
                remote = json.loads(gateway.download_item(item_id).decode("utf-8"))
                if not isinstance(remote, dict):
                    continue
                remote_id = _safe_id(
                    remote.get("tag_record_id"), label="Vehicle tag record ID",
                )
                if remote_id != record_id:
                    continue
                if local is None or str(remote.get("updated_at") or "") > str(
                    local.get("updated_at") or ""
                ):
                    _write_vehicle_tag_record(paths, remote)
                    local_records[record_id] = remote
                    result["downloaded"] += 1
                    authoritative = remote
                else:
                    authoritative = local
                    if str(local.get("updated_at") or "") > str(
                        remote.get("updated_at") or ""
                    ):
                        uploaded = _upload_vehicle_tag_record(gateway, local)
                        last_modified = str(uploaded.get("lastModifiedDateTime") or "")
                        result["uploaded"] += 1
                metadata_records[record_id] = {
                    "last_modified": last_modified,
                    "record_updated_at": str(authoritative.get("updated_at") or ""),
                }
            except Exception:
                logger.warning("Could not merge shared Yard Tag record %s", name)

        for record_id, local in local_records.items():
            if record_id in remote_ids:
                continue
            try:
                uploaded = _upload_vehicle_tag_record(gateway, local)
                metadata_records[record_id] = {
                    "last_modified": str(uploaded.get("lastModifiedDateTime") or ""),
                    "record_updated_at": str(local.get("updated_at") or ""),
                }
                result["uploaded"] += 1
            except Exception:
                logger.warning("Could not seed shared Yard Tag record %s", record_id)
        _write_sync_metadata(paths, metadata)
    return result


def _vehicle_tag_matches_item(record: dict[str, Any], item: dict[str, Any]) -> bool:
    record_item = record.get("item") if isinstance(record.get("item"), dict) else {}
    item_id = _clean(item.get("item_id"), limit=128)
    if item_id and item_id == _clean(record_item.get("item_id"), limit=128):
        return True
    vehicle_id = _clean(item.get("vehicle_id"), limit=128)
    if vehicle_id and vehicle_id == _clean(record.get("vehicle_id"), limit=128):
        return True
    vin = _normalized_vin(item.get("vin"))
    record_vin = _normalized_vin(record_item.get("vin"))
    return len(vin) == 17 and vin == record_vin


def _upsert_vehicle_tag_record(
    item: dict[str, Any],
    batch: dict[str, Any],
    paths: AppPaths,
    *,
    printed_confirmed: bool = False,
    printed_at: str = "",
    physical_tag_confirmed: bool = False,
    shopmonkey_sync_pending: bool = False,
    migration_source: dict[str, str] | None = None,
) -> dict[str, Any]:
    normalized = _normalize_item(item)
    records = _load_vehicle_tag_records(paths)
    existing = next(
        (record for record in records if _vehicle_tag_matches_item(record, normalized)), None,
    )
    if existing is None and migration_source:
        existing = next((
            record for record in records
            if any(
                source.get("legacy_item_id") == migration_source.get("legacy_item_id")
                for source in (record.get("migration_sources") or [])
                if isinstance(source, dict)
            )
        ), None)
    now = _now()
    record = dict(existing or {})
    existing_item = record.get("item") if isinstance(record.get("item"), dict) else {}
    if migration_source and record.get("vehicle_id") and not normalized.get("vehicle_id"):
        for field in ("source_type", "source_id", "source_ids"):
            normalized[field] = existing_item.get(field, [] if field == "source_ids" else "")
        for field in ("vehicle_id", "customer_id", "vin", "vehicle_summary", "unit_number"):
            if existing_item.get(field):
                normalized[field] = existing_item[field]
    record_id = str(record.get("tag_record_id") or uuid.uuid4())
    migration_sources = [
        value for value in (record.get("migration_sources") or []) if isinstance(value, dict)
    ]
    if migration_source and migration_source not in migration_sources:
        migration_sources.append(migration_source)
    record.update({
        "schema_version": 1,
        "tag_record_id": record_id,
        "vehicle_id": normalized.get("vehicle_id", ""),
        "order_ids": (
            normalized.get("source_ids", [])
            if normalized.get("source_type") == "shopmonkey_order"
            else list(record.get("order_ids") or []) if migration_source else []
        ),
        "item": normalized,
        "latest_batch_id": str(batch.get("batch_id") or ""),
        "latest_batch_name": _clean(batch.get("name"), limit=200),
        "created_at": str(record.get("created_at") or now),
        "updated_at": now,
        "printed_confirmed": bool(record.get("printed_confirmed") or printed_confirmed),
        "last_printed_at": printed_at or str(record.get("last_printed_at") or ""),
        "printed_at_unknown": bool(
            (record.get("printed_at_unknown") or printed_confirmed) and not (
                printed_at or record.get("last_printed_at")
            )
        ),
        "physical_tag_confirmed": bool(
            record.get("physical_tag_confirmed") or physical_tag_confirmed
        ),
        "physical_tag_confirmation_source": (
            str(record.get("physical_tag_confirmation_source") or "")
            or ("owner_migration_confirmation" if physical_tag_confirmed else "")
        ),
        "shopmonkey_tag_status_sync_pending": bool(
            record.get("shopmonkey_tag_status_sync_pending") or shopmonkey_sync_pending
        ),
        "migration_sources": migration_sources,
    })
    _write_vehicle_tag_record(paths, record)
    _queue_vehicle_tag_publish(record)
    return record


def migrate_legacy_vehicle_tags(
    paths: AppPaths, candidates: list[dict[str, Any]],
) -> dict[str, int]:
    """Idempotently convert legacy batch items into vehicle-owned tag records."""
    migrated = matched = unmatched = skipped = 0
    existing_records = _load_vehicle_tag_records(paths)
    for batch in _load_records(paths):
        batch_name = _clean(batch.get("name"), limit=200)
        lowered_name = batch_name.casefold()
        if "immigration & customs enforcement" in lowered_name and "ice" in lowered_name:
            skipped += len(batch.get("items") or [])
            continue
        owner_confirmed_print = (
            "stock arrivals" in lowered_name
            or ("tat" in lowered_name and "wright" in lowered_name)
        )
        owner_confirmed_physical = (
            "cavalier county" in lowered_name or "hubbard county" in lowered_name
        )
        owner_confirmed_print = owner_confirmed_print or owner_confirmed_physical
        for raw_item in batch.get("items") or []:
            if not isinstance(raw_item, dict):
                continue
            # Current saves create their vehicle-owned record immediately. Do not
            # reinterpret those batches through the one-time legacy heuristics
            # (which intentionally confirmed known pre-migration agencies).
            if any(
                _vehicle_tag_matches_item(record, raw_item)
                for record in existing_records
            ):
                skipped += 1
                continue
            item_agency = _clean(raw_item.get("agency"), limit=200).casefold()
            stock_tag = item_agency == "stock" or "stock arrivals" in lowered_name
            item_owner_confirmed_physical = owner_confirmed_physical or (
                "cavalier county" in item_agency or "hubbard county" in item_agency
            ) or "stock arrivals" in lowered_name or item_agency == "tat"
            vin = _normalized_vin(raw_item.get("vin"))
            if not vin and not stock_tag:
                skipped += 1
                continue
            possible = []
            for candidate in candidates:
                candidate_vin = _normalized_vin(candidate.get("vin"))
                if (
                    (len(vin) == 17 and candidate_vin == vin)
                    or (len(vin) == 4 and candidate_vin.endswith(vin))
                ):
                    possible.append(candidate)
            distinct: dict[str, dict[str, Any]] = {}
            for candidate in possible:
                key = _clean(candidate.get("vehicle_id"), limit=128) or _normalized_vin(
                    candidate.get("vin")
                )
                if key:
                    distinct[key] = candidate
            item = dict(raw_item)
            if stock_tag:
                item["agency"] = ICE_AGENCY
            if len(distinct) == 1:
                candidate = next(iter(distinct.values()))
                candidate_order_ids = [
                    _clean(value, limit=128)
                    for value in (candidate.get("source_ids") or [candidate.get("source_id")])
                    if _clean(value, limit=128)
                ]
                item.update({
                    "source_type": "shopmonkey_order" if candidate_order_ids else "shopmonkey_vehicle",
                    "source_id": candidate_order_ids[0] if candidate_order_ids else "",
                    "source_ids": candidate_order_ids,
                    "vehicle_id": _clean(candidate.get("vehicle_id"), limit=128),
                    "customer_id": _clean(candidate.get("customer_id"), limit=128),
                    "vin": _normalized_vin(candidate.get("vin")),
                    "vehicle_summary": _clean(candidate.get("vehicle_summary"), limit=240),
                    "unit_number": _clean(candidate.get("unit_number"), limit=120),
                })
                matched += 1
            else:
                unmatched += 1
            state = yard_tag_status_service.printed_item_state(
                batch.get("batch_id"), raw_item.get("item_id"), paths,
            )
            printed_at = (
                str(state.get("last_printed_at") or "") if isinstance(state, dict) else ""
            )
            migrated_record = _upsert_vehicle_tag_record(
                item,
                batch,
                paths,
                printed_confirmed=(
                    owner_confirmed_print or item_owner_confirmed_physical or bool(printed_at)
                ),
                printed_at=printed_at,
                physical_tag_confirmed=item_owner_confirmed_physical,
                shopmonkey_sync_pending=item_owner_confirmed_physical,
                migration_source={
                    "legacy_batch_id": str(batch.get("batch_id") or ""),
                    "legacy_item_id": str(raw_item.get("item_id") or ""),
                    "legacy_batch_name": batch_name,
                },
            )
            existing_records.append(migrated_record)
            migrated += 1
    return {"migrated": migrated, "matched": matched, "unmatched": unmatched, "skipped": skipped}


def list_batches(paths: AppPaths) -> dict[str, Any]:
    records = _load_records(paths)
    for batch in records:
        printed_dates = []
        items = batch.get("items") or []
        for item in items:
            state = yard_tag_status_service.printed_item_state(
                batch.get("batch_id"), item.get("item_id"), paths,
            )
            fingerprint = str(state.get("fingerprint") or "") if isinstance(state, dict) else ""
            if (
                isinstance(state, dict)
                and state.get("last_printed_at")
                and (not fingerprint or fingerprint == yard_tag_status_service.print_fingerprint(item))
            ):
                printed_dates.append(str(state["last_printed_at"]))
        batch["printed_item_count"] = len(printed_dates)
        batch["batch_printed"] = bool(items) and len(printed_dates) == len(items)
        batch["last_printed_at"] = max(printed_dates, default="")
    return {"ok": True, "records": records}


def new_batch() -> dict[str, Any]:
    return _normalize_batch({})


def get_batch(batch_id: str, paths: AppPaths) -> dict[str, Any]:
    path = _record_path(paths, batch_id)
    if not path.is_file():
        raise FileNotFoundError("Temporary tag batch was not found")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Temporary tag batch is invalid")
    return _normalize_batch(value, existing=value)


def validate_batch(batch: dict[str, Any]) -> dict[str, Any]:
    items = batch.get("items") if isinstance(batch.get("items"), list) else []
    item_warnings: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        required_fields = [
            (field, label) for field, label in REQUIRED_FIELDS
            if not (field == "quote_number" and item.get("source_type") == "shopmonkey_vehicle")
        ]
        missing = [
            label for field, label in required_fields if not str(item.get(field) or "").strip()
        ]
        normalized_vin = _normalized_vin(item.get("vin"))
        if len(normalized_vin) != 17:
            missing.append("Full 17-character VIN")
        if item.get("date_received") and not _valid_input_date(item.get("date_received")):
            missing.append("Date received (MM/DD/YY)")
        if missing:
            item_warnings.append({
                "item_id": item.get("item_id", ""),
                "index": index,
                "label": _item_label(item, index),
                "missing_fields": missing,
            })
    return {
        "complete": bool(items) and not item_warnings,
        "empty": not items,
        "item_warnings": item_warnings,
        "warning_count": sum(len(item["missing_fields"]) for item in item_warnings),
    }


def _item_label(item: dict[str, Any], index: int) -> str:
    return (
        str(item.get("vehicle_summary") or "").strip()
        or str(item.get("agency") or "").strip()
        or f"Tag {index + 1}"
    )


def _display_date(value: Any) -> str:
    return _input_date(value)


def _template_values(item: dict[str, Any]) -> dict[str, str]:
    return {
        "agency": str(item.get("agency") or "").strip(),
        "vin_last_4": _normalized_vin(item.get("vin"))[-4:],
        "quote_number": str(item.get("quote_number") or "").strip(),
        "date_received": _display_date(item.get("date_received")),
    }


def _largest_text_layout(value: str, rect: fitz.Rect, *, max_lines: int) -> tuple[list[str], float]:
    """Choose the largest centered one- or two-line layout that fits ``rect``."""
    words = value.split()
    candidates = [[value]]
    if max_lines > 1 and len(words) > 1:
        candidates.extend([
            [" ".join(words[:split]), " ".join(words[split:])]
            for split in range(1, len(words))
        ])
    available_width = max(1.0, rect.width - 14.0)
    available_height = max(1.0, rect.height - 12.0)
    layouts: list[tuple[list[str], float, float]] = []
    for lines in candidates:
        widths = [fitz.get_text_length(line, fontname="hebo", fontsize=1) for line in lines]
        widest_at_one_point = max(widths)
        width_size = available_width / max(widest_at_one_point, 0.01)
        height_size = available_height / (len(lines) * 1.08)
        size = min(width_size, height_size)
        balance = min(widths) / max(widths) if len(widths) > 1 else 1.0
        layouts.append((lines, max(9.0, size), balance))
    single = layouts[0]
    if len(layouts) == 1:
        return single[0], single[1]
    best_wrapped = max(layouts[1:], key=lambda item: item[1] * (0.75 + 0.25 * item[2]))
    if best_wrapped[1] >= single[1] * 1.1:
        return best_wrapped[0], best_wrapped[1]
    return single[0], single[1]


def _single_line_fitted_size(
    value: str,
    rect: fitz.Rect,
    *,
    preferred_size: float,
    maximum_growth: float = 1.1,
) -> float:
    """Fit one line, allowing modest growth while always preventing clipping."""
    available_width = max(1.0, rect.width - 14.0)
    available_height = max(1.0, rect.height - 12.0)
    width_at_one_point = fitz.get_text_length(value, fontname="hebo", fontsize=1)
    width_size = available_width / max(width_at_one_point, 0.01)
    height_size = available_height / 1.08
    return max(9.0, min(width_size, height_size, preferred_size * maximum_growth))


def _draw_widget_value(page: fitz.Page, widget: fitz.Widget, value: str) -> None:
    if not value:
        return
    rect = widget.rect
    if widget.field_name == "agency":
        lines, size = _largest_text_layout(value, rect, max_lines=2)
    elif widget.field_name in {"vin_last_4", "date_received"}:
        lines = [value]
        size = _single_line_fitted_size(
            value,
            rect,
            preferred_size=float(widget.text_fontsize or 12),
        )
    else:
        lines = [value]
        base_size = float(widget.text_fontsize or 12)
        available = max(1.0, rect.width - 12.0)
        width = fitz.get_text_length(value, fontname="hebo", fontsize=base_size)
        size = base_size if width <= available else max(9.0, base_size * available / width)
    line_height = size * 1.08
    top = rect.y0 + max(0.0, (rect.height - line_height * len(lines)) / 2)
    for index, line in enumerate(lines):
        width = fitz.get_text_length(line, fontname="hebo", fontsize=size)
        x = rect.x0 + max(0.0, (rect.width - width) / 2)
        baseline = top + size + index * line_height
        page.insert_text((x, baseline), line, fontsize=size, fontname="hebo", color=(0, 0, 0))


def _remove_redundant_sheet_guides(page: fitz.Page) -> None:
    """Hide guides already supplied by the pre-punched and perforated stock."""
    white = (1.0, 1.0, 1.0)
    for coords in SHEET_HOLE_GUIDE_RECTS:
        old_rect = fitz.Rect(coords)
        page.draw_rect(
            fitz.Rect(old_rect.x0 - 2, old_rect.y0 - 2, old_rect.x1 + 2, old_rect.y1 + 2),
            color=None,
            fill=white,
            overlay=True,
        )

    page.draw_rect(
        fitz.Rect(10.0, 427.0, 782.0, 437.0),
        color=None,
        fill=white,
        overlay=True,
    )


def render_batch_pdf(batch: dict[str, Any], target: Path, paths: AppPaths) -> None:
    template = paths.resources_dir / TEMPLATE_RELATIVE_PATH
    if not template.is_file():
        raise FileNotFoundError("Temporary vehicle tag PDF template is missing")
    items = batch.get("items") if isinstance(batch.get("items"), list) else []
    if not items:
        raise ValueError("Add at least one vehicle before creating a tag PDF")

    output = fitz.open()
    source = fitz.open(template)
    try:
        template_page = source[0]
        widgets = list(template_page.widgets() or [])
        found = {widget.field_name for widget in widgets}
        expected = {"agency", "vin_last_4", "quote_number", "date_received"}
        missing = expected - found
        if missing:
            raise ValueError(
                f"Temporary tag template fields are missing: {', '.join(sorted(missing))}"
            )
        for item in items:
            values = _template_values(item)
            output.insert_pdf(source, from_page=0, to_page=0, annots=False, widgets=False)
            page = output[-1]
            _remove_redundant_sheet_guides(page)
            for widget in widgets:
                if widget.field_name in values:
                    _draw_widget_value(page, widget, values[widget.field_name])
        output.set_metadata({
            "title": str(batch.get("name") or "Temporary Vehicle Tags"),
            "subject": "DTM temporary yard vehicle tags",
            "author": "DTM Fleet Service",
        })
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".tmp.pdf")
        output.save(temporary, garbage=4, deflate=True)
        temporary.replace(target)
    finally:
        source.close()
        output.close()

    check = fitz.open(target)
    try:
        if check.page_count != len(items):
            raise ValueError("Temporary tag PDF page count did not match the saved batch")
        if any(list(page.widgets() or []) for page in check):
            raise ValueError("Temporary tag batch PDF was not flattened correctly")
    finally:
        check.close()


def save_batch(payload: dict[str, Any], paths: AppPaths) -> dict[str, Any]:
    requested_id = str(payload.get("batch_id") or "").strip()
    existing = None
    if requested_id:
        path = _record_path(paths, requested_id)
        if path.is_file():
            value = json.loads(path.read_text(encoding="utf-8"))
            existing = value if isinstance(value, dict) else None
    with _save_lock:
        batch = _normalize_batch(payload, existing=existing)
        if any(len(_normalized_vin(item.get("vin"))) != 17 for item in batch["items"]):
            raise ValueError("Every yard tag requires a full 17-character VIN before it can be saved.")
        target = _pdf_path(paths, batch)
        batch["pdf_path"] = str(target)
        render_batch_pdf(batch, target, paths)
        _write_record(paths, batch)
        for item in batch.get("items") or []:
            _upsert_vehicle_tag_record(item, batch, paths)
    return {"ok": True, "record": batch, "validation": validate_batch(batch)}


def _require_print_confirmation(batch: dict[str, Any], allow_incomplete: bool) -> dict[str, Any]:
    validation = validate_batch(batch)
    if validation["empty"]:
        raise ValueError("Add at least one vehicle before creating tags")
    if any(len(_normalized_vin(item.get("vin"))) != 17 for item in batch.get("items") or []):
        raise ValueError("Every yard tag requires a full 17-character VIN before output.")
    if not validation["complete"] and not allow_incomplete:
        raise ValueError("Some temporary tags are missing data; confirm before continuing")
    return validation


def open_batch_pdf(
    batch_id: str, paths: AppPaths, *, allow_incomplete: bool = False,
) -> dict[str, Any]:
    batch = get_batch(batch_id, paths)
    validation = _require_print_confirmation(batch, allow_incomplete)
    target = _pdf_path(paths, batch)
    render_batch_pdf(batch, target, paths)
    from .export_service import open_file

    result = open_file({"path": str(target)}, paths)
    return {**result, "validation": validation}


def download_batch_pdf(batch_id: str, paths: AppPaths) -> tuple[bytes, str, str]:
    batch = get_batch(batch_id, paths)
    _require_print_confirmation(batch, allow_incomplete=False)
    target = _pdf_path(paths, batch)
    render_batch_pdf(batch, target, paths)
    return target.read_bytes(), "application/pdf", target.name


def _submit_printed_pdf(
    batch: dict[str, Any], target: Path, validation: dict[str, Any], paths: AppPaths,
) -> dict[str, Any]:
    if sys.platform in {"darwin", "linux"}:
        try:
            printer_check = subprocess.run(
                ["lpstat", "-d"], capture_output=True, text=True, timeout=10, check=False,
            )
            if printer_check.returncode != 0:
                return {
                    "ok": False,
                    "error": "No default printer is configured. Open the PDF to choose a printer.",
                    "validation": validation,
                }
            printer_name = printer_check.stdout.strip().split(":", 1)[-1].strip() or "default printer"
            print_command = ["lp"]
            for option in CUPS_TAG_PRINT_OPTIONS:
                print_command.extend(["-o", option])
            print_command.append(str(target))
            submitted = subprocess.run(
                print_command, capture_output=True, text=True, timeout=20, check=False,
            )
            if submitted.returncode != 0:
                return {
                    "ok": False,
                    "error": submitted.stderr.strip() or "The default printer did not accept the PDF.",
                    "validation": validation,
                }
            _record_printed_vins(batch, paths, printer_name=printer_name)
            return {
                "ok": True,
                "path": str(target),
                "printer_name": printer_name,
                "message": f"Sent {len(batch['items'])} tag sheet(s) to {printer_name}",
                "validation": validation,
                "tag_confirmation": _tag_confirmation(batch, printer_name=printer_name),
            }
        except Exception as exc:
            logger.exception("Could not print temporary vehicle tags")
            return {"ok": False, "error": str(exc), "validation": validation}

    if sys.platform == "win32":
        try:
            printer_name = vehicle_sale_service._print_pdf_windows(target)  # noqa: SLF001
            _record_printed_vins(batch, paths, printer_name=printer_name)
            return {
                "ok": True,
                "path": str(target),
                "printer_name": printer_name,
                "message": f"Sent {len(batch['items'])} tag sheet(s) to {printer_name}",
                "validation": validation,
                "tag_confirmation": _tag_confirmation(batch, printer_name=printer_name),
            }
        except Exception as exc:
            logger.exception("Could not print temporary vehicle tags")
            return {"ok": False, "error": str(exc), "validation": validation}

    return {
        "ok": False,
        "error": "Direct printing is unavailable on this platform. Open the PDF to print it.",
        "validation": validation,
    }


def print_batch_pdf(
    batch_id: str, paths: AppPaths, *, allow_incomplete: bool = False,
) -> dict[str, Any]:
    batch = get_batch(batch_id, paths)
    validation = _require_print_confirmation(batch, allow_incomplete)
    target = _pdf_path(paths, batch)
    render_batch_pdf(batch, target, paths)
    return _submit_printed_pdf(batch, target, validation, paths)


def print_saved_tag(
    batch_id: str, item_id: str, paths: AppPaths, *, record_id: str = "",
) -> dict[str, Any]:
    vehicle_record = _get_vehicle_tag_record(record_id, paths) if record_id else None
    if vehicle_record:
        item = vehicle_record.get("item")
        if not isinstance(item, dict):
            raise ValueError("The saved vehicle tag is invalid")
        saved_batch_id = str(vehicle_record.get("latest_batch_id") or batch_id)
        try:
            batch = get_batch(saved_batch_id, paths)
        except FileNotFoundError:
            batch = new_batch()
        item_id = _safe_id(item.get("item_id"), label="Temporary tag item ID")
    else:
        batch = get_batch(batch_id, paths)
        item_id = _safe_id(item_id, label="Temporary tag item ID")
        item = next((
            value for value in batch.get("items") or []
            if str(value.get("item_id") or "") == item_id
        ), None)
    if item is None:
        raise FileNotFoundError("The saved temporary tag was not found")
    individual = {**batch, "items": [item]}
    stem = Path(_pdf_filename(batch)).stem
    suffix = _normalized_vin(item.get("vin"))[-4:] or item_id[-4:].upper()
    individual["pdf_filename"] = f"{stem} - {suffix}.pdf"
    validation = _require_print_confirmation(individual, allow_incomplete=False)
    target = _pdf_path(paths, individual)
    render_batch_pdf(individual, target, paths)
    return _submit_printed_pdf(individual, target, validation, paths)


def list_vehicle_candidates(paths: AppPaths) -> dict[str, Any]:
    sync_vehicle_tag_records(paths)
    shopmonkey = shopmonkey_project_service.shopmonkey_order_candidates(paths)
    if not shopmonkey.get("ok"):
        return shopmonkey
    candidates: list[dict[str, Any]] = list(shopmonkey.get("records") or [])
    for candidate in candidates:
        candidate["vin"] = _normalized_vin(candidate.get("vin"))
        candidate["date_received"] = _input_date(candidate.get("date_received"))
        candidate_source_ids = candidate.get("source_ids")
        if not candidate_source_ids and candidate.get("source_type") == "shopmonkey_order":
            candidate_source_ids = [candidate.get("source_id")]
        candidate["source_ids"] = list(dict.fromkeys(
            str(value or "").strip()
            for value in (candidate_source_ids or [])
            if str(value or "").strip()
        ))
        customer_id = str(candidate.get("customer_id") or "")
        candidate["customer_ids"] = [customer_id] if customer_id else []

    merged: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        vin = _normalized_vin(candidate.get("vin"))
        key = (
            f"vin:{vin}"
            if len(vin) == 17
            else f"{candidate['source_type']}:{candidate['source_id']}"
        )
        existing = merged.get(key)
        if existing is None:
            merged[key] = candidate
            continue
        for field in (
            "agency", "vin", "quote_number", "date_received", "vehicle_summary",
            "unit_number", "order_label", "delivered_at",
        ):
            if not existing.get(field) and candidate.get(field):
                existing[field] = candidate[field]
        labels = [part.strip() for part in existing["source_label"].split(" + ") if part.strip()]
        if candidate["source_label"] not in labels:
            labels.append(candidate["source_label"])
            existing["source_label"] = " + ".join(labels)
        existing["source_ids"] = list(dict.fromkeys([
            *(existing.get("source_ids") or []), *(candidate.get("source_ids") or []),
        ]))
        existing["customer_ids"] = list(dict.fromkeys([
            *(existing.get("customer_ids") or []), *(candidate.get("customer_ids") or []),
        ]))
        existing["vehicle_at_dtm"] = bool(
            existing.get("vehicle_at_dtm") or candidate.get("vehicle_at_dtm")
        )
        existing["archived"] = bool(
            existing.get("archived") and candidate.get("archived")
        )
        existing["delivered"] = bool(
            existing.get("delivered") and candidate.get("delivered")
        )
        for field in ("order_tags", "customer_tags", "vehicle_tags"):
            existing[field] = list(dict.fromkeys([
                *(existing.get(field) or []), *(candidate.get(field) or []),
            ]))
        existing["yard_tag_inspection_passed"] = bool(
            existing.get("yard_tag_inspection_passed")
            or candidate.get("yard_tag_inspection_passed")
        )
        existing["yard_tag_order_tagged"] = bool(
            existing.get("yard_tag_order_tagged")
            or candidate.get("yard_tag_order_tagged")
        )
        existing["yard_tag_inspection_available"] = bool(
            existing.get("yard_tag_inspection_available")
            or candidate.get("yard_tag_inspection_available")
        )
        if not existing.get("yard_tag_printed_at") and candidate.get("yard_tag_printed_at"):
            existing["yard_tag_printed_at"] = candidate["yard_tag_printed_at"]
        if not existing.get("yard_tag_status_source") and candidate.get("yard_tag_status_source"):
            existing["yard_tag_status_source"] = candidate["yard_tag_status_source"]

    records = list(merged.values())
    migrate_legacy_vehicle_tags(paths, records)
    saved_records = _load_vehicle_tag_records(paths)
    matched_saved_record_ids: set[str] = set()
    for record in records:
        order_tagged = bool(record.get("yard_tag_order_tagged"))
        record["yard_tag_tagged"] = order_tagged
        record["yard_tag_printed"] = order_tagged  # compatibility alias
        record["yard_tag_status_source"] = "shopmonkey_order_tag" if order_tagged else ""
        saved = next((
            value for value in saved_records
            if _vehicle_tag_matches_item(value, record)
        ), None)
        if saved:
            saved_before = json.dumps(saved, sort_keys=True)
            saved_item = dict(saved.get("item") or {})
            saved_item["vehicle_id"] = str(
                record.get("vehicle_id") or saved_item.get("vehicle_id") or ""
            )
            if record.get("source_ids"):
                saved_item.update({
                    "source_type": "shopmonkey_order",
                    "source_id": str(record["source_ids"][0]),
                    "source_ids": list(record["source_ids"]),
                    "customer_id": str(
                        record.get("customer_id") or saved_item.get("customer_id") or ""
                    ),
                })
            elif record.get("source_type") == "shopmonkey_vehicle":
                saved_item.update({
                    "source_type": "shopmonkey_vehicle",
                    "source_id": str(record.get("vehicle_id") or ""),
                    "source_ids": [],
                })
            if record.get("vehicle_summary"):
                saved_item["vehicle_summary"] = record["vehicle_summary"]
            if record.get("unit_number"):
                saved_item["unit_number"] = record["unit_number"]
            for field in ("agency", "quote_number"):
                if not saved_item.get(field) and record.get(field):
                    saved_item[field] = record[field]
            saved.update({
                "vehicle_id": saved_item.get("vehicle_id", ""),
                "order_ids": list(record.get("source_ids") or saved.get("order_ids") or []),
                "item": _normalize_item(saved_item),
            })
            if order_tagged and (
                not saved.get("physical_tag_confirmed")
                or saved.get("physical_tag_confirmation_source") != "shopmonkey_order_tag"
                or saved.get("shopmonkey_tag_status_sync_pending")
            ):
                saved.update({
                    "physical_tag_confirmed": True,
                    "physical_tag_confirmation_source": "shopmonkey_order_tag",
                    "shopmonkey_tag_status_sync_pending": False,
                    "shopmonkey_tag_status_synced_at": _now(),
                })
            if json.dumps(saved, sort_keys=True) != saved_before:
                saved["updated_at"] = _now()
                _write_vehicle_tag_record(paths, saved)
                _queue_vehicle_tag_publish(saved)
        saved_item = saved.get("item") if isinstance(saved, dict) else None
        if saved:
            matched_saved_record_ids.add(str(saved.get("tag_record_id") or ""))
        record.update({
            "yard_tag_record_id": str(saved.get("tag_record_id") or "") if saved else "",
            "yard_tag_item": saved_item if isinstance(saved_item, dict) else None,
            "yard_tag_printed_confirmed": bool(saved and saved.get("printed_confirmed")),
            "yard_tag_printed_at_unknown": bool(saved and saved.get("printed_at_unknown")),
            "yard_tag_physical_confirmed": bool(saved and saved.get("physical_tag_confirmed")),
            "yard_tag_vin_correction_required": bool(
                saved and len(_normalized_vin((saved_item or {}).get("vin"))) != 17
            ),
            "yard_tag_shopmonkey_sync_pending": bool(
                saved and saved.get("shopmonkey_tag_status_sync_pending")
            ),
            **({
                "yard_tag_exists": True,
                "yard_tag_batch_id": str(saved.get("latest_batch_id") or ""),
                "yard_tag_item_id": str((saved_item or {}).get("item_id") or ""),
                "yard_tag_last_printed_at": str(saved.get("last_printed_at") or ""),
            } if saved else {
            "yard_tag_exists": False,
            "yard_tag_batch_id": "",
            "yard_tag_item_id": "",
            "yard_tag_last_printed_at": "",
            }),
        })
        if record.get("yard_tag_physical_confirmed"):
            record["yard_tag_tagged"] = True
            record["yard_tag_status_source"] = (
                "shopmonkey_order_tag" if order_tagged else "app_confirmation"
            )

    _auto_sync_pending_tag_records(records, saved_records, paths)

    for saved in saved_records:
        record_id = str(saved.get("tag_record_id") or "")
        saved_item = saved.get("item") if isinstance(saved.get("item"), dict) else {}
        if (
            not record_id
            or record_id in matched_saved_record_ids
            or (
                not saved.get("physical_tag_confirmed")
                and len(_normalized_vin(saved_item.get("vin"))) == 17
            )
        ):
            continue
        records.append({
            **saved_item,
            "source_type": "vehicle_tag_record",
            "source_id": record_id,
            "source_ids": list(saved.get("order_ids") or []),
            "source_label": "Confirmed vehicle tag · not linked to Shopmonkey",
            "customer_ids": [],
            "order_label": "",
            "project_status": "Not linked to Shopmonkey",
            "archived": False,
            "delivered": False,
            "delivered_at": "",
            "vehicle_at_dtm": False,
            "yard_tag_inspection_available": False,
            "yard_tag_inspection_passed": False,
            "yard_tag_order_tagged": False,
            "yard_tag_tagged": bool(saved.get("physical_tag_confirmed")),
            "yard_tag_printed": bool(saved.get("physical_tag_confirmed")),
            "yard_tag_status_source": (
                "app_confirmation" if saved.get("physical_tag_confirmed") else ""
            ),
            "yard_tag_record_id": record_id,
            "yard_tag_item": saved_item,
            "yard_tag_exists": True,
            "yard_tag_batch_id": str(saved.get("latest_batch_id") or ""),
            "yard_tag_item_id": str(saved_item.get("item_id") or ""),
            "yard_tag_last_printed_at": str(saved.get("last_printed_at") or ""),
            "yard_tag_printed_confirmed": bool(saved.get("printed_confirmed")),
            "yard_tag_printed_at_unknown": bool(saved.get("printed_at_unknown")),
            "yard_tag_physical_confirmed": bool(saved.get("physical_tag_confirmed")),
            "yard_tag_vin_correction_required": (
                len(_normalized_vin(saved_item.get("vin"))) != 17
            ),
            "yard_tag_shopmonkey_sync_pending": bool(
                saved.get("shopmonkey_tag_status_sync_pending")
            ),
            "order_tags": [],
            "customer_tags": [],
            "vehicle_tags": [],
        })
    records.sort(key=lambda item: (
        str(item.get("agency") or "").casefold(),
        str(item.get("vehicle_summary") or "").casefold(),
        str(item.get("unit_number") or "").casefold(),
        str(item.get("vin") or ""),
    ))
    result = {"ok": True, "records": records}
    shopmonkey_snapshot_service.write_snapshot(
        paths, "yard-tag-candidates", result["records"],
    )
    return result
