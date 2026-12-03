"""Shopmonkey-authoritative Projects and minimal build-sheet workspaces.

Customer, order, vehicle, workflow, and tag fields are always hydrated from
Shopmonkey.  The only app-owned record is the small order-to-draft attachment
needed by the existing build-sheet editor.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ...config.loader import resolve_vehicle_type
from ...config.store import load_bundled_config, load_config
from ...inputs.project_drafts import load_draft, new_draft, save_draft
from ...naming import safe_project_id
from ...paths import AppPaths
from ...storage.local import LocalStorageProvider
from . import shopmonkey_service, shopmonkey_snapshot_service
from .draft_service import handle_generate_from_draft, load_draft_for_request
from .project_service import _load_preset_draft_parts

_PROVIDER_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_WORKSPACE_VERSION = 1
_LINKS_VERSION = 1
_LINKS_FILENAME = "shopmonkey_order_links.json"
_AT_DTM_TAGS = frozenset({"at dtm", "vehicle at dtm"})
_DELIVERED_WORKFLOW = "delivered"
_INTAKE_INSPECTION_NAME = "vehicle — intake"
_TAGGED_INSPECTION_ITEM = "temporary tag printed and mounted to front"

logger = logging.getLogger(__name__)


def _clean(value: Any, limit: int = 500) -> str:
    return str(value or "").strip()[:limit]


def _is_at_dtm_tag(value: Any) -> bool:
    return str(value or "").strip().casefold() in _AT_DTM_TAGS


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _order_label(order: dict[str, Any]) -> str:
    prefix = {
        "Estimate": "EST",
        "RepairOrder": "RO",
        "Invoice": "INV",
    }.get(str(order.get("status") or ""), "ORD")
    number = _clean(order.get("number") or order.get("public_id"), 80).lstrip("#")
    if not number:
        return prefix
    if re.match(rf"^{re.escape(prefix)}[-\s]", number, flags=re.IGNORECASE):
        return number.upper()
    return f"{prefix}-{number}"


def _workspace_dir(paths: AppPaths) -> Path:
    return paths.workspace_dir / "shopmonkey_builds"


def _workspace_path(paths: AppPaths, order_id: str) -> Path:
    if not _PROVIDER_ID.fullmatch(order_id):
        raise ValueError("Invalid Shopmonkey order ID")
    return _workspace_dir(paths) / f"{order_id}.json"


def _draft_id_for_order(order_id: str) -> str:
    """Stable attachment key so a shared draft can be found on another device."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"dtm:shopmonkey-order:{order_id}"))


def _read_workspace(paths: AppPaths, order_id: str) -> dict[str, Any] | None:
    path = _workspace_path(paths, order_id)
    try:
        data = json.loads(LocalStorageProvider().read_text(str(path)))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict) or data.get("shopmonkey_order_id") != order_id:
        return None
    return data


def _write_workspace(paths: AppPaths, workspace: dict[str, Any]) -> None:
    order_id = _clean(workspace.get("shopmonkey_order_id"), 128)
    LocalStorageProvider().write_text(
        str(_workspace_path(paths, order_id)),
        json.dumps(workspace, indent=2) + "\n",
    )


def _workspace_index(paths: AppPaths) -> dict[str, dict[str, Any]]:
    directory = _workspace_dir(paths)
    if not directory.exists():
        return {}
    result: dict[str, dict[str, Any]] = {}
    for path in directory.glob("*.json"):
        order_id = path.stem
        if not _PROVIDER_ID.fullmatch(order_id):
            continue
        workspace = _read_workspace(paths, order_id)
        if workspace:
            result[order_id] = workspace
    return result


def _links_path(paths: AppPaths) -> Path:
    return paths.workspace_dir / _LINKS_FILENAME


def _read_order_links(paths: AppPaths) -> dict[str, dict[str, str]]:
    try:
        value = json.loads(LocalStorageProvider().read_text(str(_links_path(paths))))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    raw_links = value.get("links") if isinstance(value, dict) else None
    if not isinstance(raw_links, dict):
        return {}
    links: dict[str, dict[str, str]] = {}
    for build_order_id, raw in raw_links.items():
        strip_order_id = _clean(raw.get("strip_order_id"), 128) if isinstance(raw, dict) else ""
        if _PROVIDER_ID.fullmatch(str(build_order_id)) and _PROVIDER_ID.fullmatch(strip_order_id):
            links[str(build_order_id)] = {
                "strip_order_id": strip_order_id,
                "linked_at": _clean(raw.get("linked_at"), 80),
            }
    return links


def _write_order_links(paths: AppPaths, links: dict[str, dict[str, str]]) -> None:
    LocalStorageProvider().write_text(
        str(_links_path(paths)),
        json.dumps({"schema_version": _LINKS_VERSION, "links": links}, indent=2) + "\n",
    )


def _strip_link_summary(
    relation: dict[str, str] | None, orders_by_id: dict[str, dict[str, Any]],
) -> dict[str, str] | None:
    if not relation:
        return None
    strip_order = orders_by_id.get(relation.get("strip_order_id", ""))
    if strip_order is None:
        return None
    return {
        "order_id": strip_order["id"],
        "order_number": strip_order["number"],
        "order_status": strip_order["status"],
        "customer_name": strip_order["customer"]["name"],
        "vehicle_name": strip_order["vehicle"]["name"],
        "linked_at": relation.get("linked_at", ""),
    }


def _label_ids(value: Any, known_ids: set[str], found: set[str]) -> None:
    """Collect label ids from Shopmonkey's polymorphic labels object."""
    if isinstance(value, dict):
        direct = _clean(value.get("id"), 128)
        if direct in known_ids:
            found.add(direct)
        for key, nested in value.items():
            clean_key = _clean(key, 128)
            if clean_key in known_ids:
                found.add(clean_key)
            _label_ids(nested, known_ids, found)
    elif isinstance(value, (list, tuple, set)):
        for nested in value:
            _label_ids(nested, known_ids, found)
    elif isinstance(value, str) and value in known_ids:
        found.add(value)


def _tags(value: Any, labels: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    ids: set[str] = set()
    _label_ids(value, set(labels), ids)
    result = []
    for label_id in ids:
        raw = labels[label_id]
        result.append({
            "id": label_id,
            "name": _clean(raw.get("name")) or "Unnamed tag",
            "color": _clean(raw.get("color"), 40),
        })
    return sorted(result, key=lambda tag: tag["name"].casefold())


def _customer_name(raw: dict[str, Any]) -> str:
    return (
        _clean(raw.get("companyName"))
        or _clean(f"{_clean(raw.get('firstName'))} {_clean(raw.get('lastName'))}")
        or _clean(raw.get("coalescedFirstNameOrCompanyName"))
        or "Unassigned customer"
    )


def _vehicle_name(raw: dict[str, Any]) -> str:
    summary = " ".join(filter(None, [
        _clean(raw.get("year"), 10),
        _clean(raw.get("make"), 80),
        _clean(raw.get("model"), 120),
        _clean(raw.get("submodel"), 120),
    ]))
    return summary or _clean(raw.get("name")) or "No vehicle assigned"


def _inspection_name(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _temporary_tag_inspection_items(
    raw_inspections: list[dict[str, Any]],
) -> dict[str, dict[str, str]]:
    """Return the newest exact tag item from each order's Vehicle — Intake inspection."""
    found: dict[str, dict[str, str]] = {}
    for inspection in raw_inspections:
        if not isinstance(inspection, dict):
            continue
        order_id = _clean(inspection.get("orderId"), 128)
        if not order_id or _inspection_name(inspection.get("name")) != _INTAKE_INSPECTION_NAME:
            continue
        items = inspection.get("items")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            name = _inspection_name(item.get("name"))
            if name != _TAGGED_INSPECTION_ITEM:
                continue
            updated_at = _clean(
                item.get("inspectionDate")
                or item.get("updatedDate")
                or inspection.get("completedDate")
                or inspection.get("updatedDate")
                or item.get("createdDate")
                or inspection.get("createdDate"),
                80,
            )
            record = {
                "inspection_id": _clean(inspection.get("id"), 128),
                "item_id": _clean(item.get("id"), 128),
                "status": _clean(item.get("status"), 40),
                "updated_at": updated_at,
            }
            prior = found.get(order_id)
            if record["inspection_id"] and record["item_id"] and (
                prior is None or updated_at >= prior["updated_at"]
            ):
                found[order_id] = record
    return found


def _inspection_tagged_orders(raw_inspections: list[dict[str, Any]]) -> dict[str, str]:
    """Map orders whose exact temporary-tag intake item is explicitly passed."""
    tagged: dict[str, str] = {}
    for order_id, item in _temporary_tag_inspection_items(raw_inspections).items():
        if item["status"].casefold() == "green":
            tagged[order_id] = item["updated_at"]
    return tagged


def _resolve_intake_template(client: Any) -> dict[str, Any]:
    matches = []
    for template in client.list_inspection_templates():
        if _inspection_name(template.get("name")) != _INTAKE_INSPECTION_NAME:
            continue
        items = template.get("items") if isinstance(template.get("items"), list) else []
        if any(_inspection_name(item.get("name")) == _TAGGED_INSPECTION_ITEM for item in items):
            matches.append(template)
    if len(matches) != 1:
        raise ValueError("Shopmonkey must have exactly one Vehicle — Intake template with the temporary-tag item.")
    return matches[0]


def mark_orders_yard_tagged(order_ids: list[str]) -> dict[str, Any]:
    """Explicitly pass the tag item, creating Vehicle — Intake when it is absent."""
    clean_order_ids = list(dict.fromkeys(
        _clean(value, 128) for value in order_ids if _PROVIDER_ID.fullmatch(_clean(value, 128))
    ))[:20]
    if not clean_order_ids:
        return {"ok": False, "error": "missing_order", "detail": "No Shopmonkey order was selected."}
    client = shopmonkey_service._client()
    if client is None:
        return {"ok": False, "error": "not_configured", "detail": "Connect Shopmonkey first."}
    try:
        inspections = client.list_inspections()
        item_by_order = _temporary_tag_inspection_items(inspections)
        intake_by_order = {
            _clean(inspection.get("orderId"), 128): inspection
            for inspection in inspections
            if _inspection_name(inspection.get("name")) == _INTAKE_INSPECTION_NAME
        }
        existing_orders = [order_id for order_id in clean_order_ids if order_id in item_by_order]
        missing_orders = [order_id for order_id in clean_order_ids if order_id not in item_by_order]
        template = _resolve_intake_template(client) if missing_orders else None
        updated = []
        failed: list[dict[str, str]] = []
        created_count = 0

        for order_id in existing_orders:
            item = item_by_order[order_id]
            try:
                if item["status"].casefold() != "green":
                    client.update_inspection_item_status(
                        item["inspection_id"], item["item_id"], status="Green",
                    )
                readback = client.find_inspection_item(item["item_id"])
                if (
                    _inspection_name(readback.get("name")) != _TAGGED_INSPECTION_ITEM
                    or _clean(readback.get("inspectionId"), 128) != item["inspection_id"]
                    or _clean(readback.get("status"), 40).casefold() != "green"
                ):
                    raise ValueError("Shopmonkey did not confirm the temporary-tag inspection update.")
                updated.append(order_id)
            except shopmonkey_service.ShopmonkeyApiError as exc:
                failed.append({"order_id": order_id, "error": shopmonkey_service._safe_error(exc)["error"]})
            except ValueError:
                failed.append({"order_id": order_id, "error": "inspection_update_failed"})

        for order_id in missing_orders:
            try:
                if order_id in intake_by_order:
                    raise ValueError(
                        "The Shopmonkey Vehicle — Intake inspection is missing its temporary-tag item."
                    )
                created = client.create_inspection_from_template(
                    order_id, str(template.get("id") or ""),
                )
                created_items = _temporary_tag_inspection_items([created])
                if order_id not in created_items:
                    raise ValueError(
                        "Shopmonkey created the intake inspection without its temporary-tag item."
                    )
                item = created_items[order_id]
                created_count += 1
                client.update_inspection_item_status(
                    item["inspection_id"], item["item_id"], status="Green",
                )
                readback = client.find_inspection_item(item["item_id"])
                if (
                    _inspection_name(readback.get("name")) != _TAGGED_INSPECTION_ITEM
                    or _clean(readback.get("inspectionId"), 128) != item["inspection_id"]
                    or _clean(readback.get("status"), 40).casefold() != "green"
                ):
                    raise ValueError("Shopmonkey did not confirm the temporary-tag inspection update.")
                updated.append(order_id)
            except shopmonkey_service.ShopmonkeyApiError as exc:
                failed.append({"order_id": order_id, "error": shopmonkey_service._safe_error(exc)["error"]})
            except ValueError:
                failed.append({"order_id": order_id, "error": "inspection_update_failed"})
        return {
            "ok": not failed,
            "partial": bool(updated and failed),
            "updated_order_ids": updated,
            "failed_orders": failed,
            "created_inspection_count": created_count,
            "message": (
                f"Marked {len(updated)} vehicle order(s) as tagged in Shopmonkey."
                if not failed
                else f"Synced {len(updated)} order(s); {len(failed)} remain pending."
            ),
            **({
                "error": "inspection_update_failed",
                "detail": "Some Shopmonkey inspection updates remain pending and will retry automatically.",
            } if failed else {}),
        }
    except shopmonkey_service.ShopmonkeyApiError as exc:
        return shopmonkey_service._safe_error(exc)
    except ValueError as exc:
        return {"ok": False, "error": "inspection_update_failed", "detail": str(exc)}


def mark_orders_yard_untagged(order_ids: list[str]) -> dict[str, Any]:
    """Clear the mounted-tag result without erasing print history."""
    clean_order_ids = list(dict.fromkeys(
        _clean(value, 128) for value in order_ids if _PROVIDER_ID.fullmatch(_clean(value, 128))
    ))[:20]
    if not clean_order_ids:
        return {"ok": False, "error": "missing_order", "detail": "No Shopmonkey order was selected."}
    client = shopmonkey_service._client()
    if client is None:
        return {"ok": False, "error": "not_configured", "detail": "Connect Shopmonkey first."}
    try:
        item_by_order = _temporary_tag_inspection_items(client.list_inspections())
        updated: list[str] = []
        unchanged: list[str] = []
        failed: list[dict[str, str]] = []
        for order_id in clean_order_ids:
            item = item_by_order.get(order_id)
            if not item or item["status"].casefold() != "green":
                unchanged.append(order_id)
                continue
            try:
                client.update_inspection_item_status(
                    item["inspection_id"], item["item_id"], status="Yellow",
                )
                readback = client.find_inspection_item(item["item_id"])
                if (
                    _inspection_name(readback.get("name")) != _TAGGED_INSPECTION_ITEM
                    or _clean(readback.get("inspectionId"), 128) != item["inspection_id"]
                    or _clean(readback.get("status"), 40).casefold() != "yellow"
                ):
                    raise ValueError("Shopmonkey did not confirm the temporary-tag inspection update.")
                updated.append(order_id)
            except shopmonkey_service.ShopmonkeyApiError as exc:
                failed.append({"order_id": order_id, "error": shopmonkey_service._safe_error(exc)["error"]})
            except ValueError:
                failed.append({"order_id": order_id, "error": "inspection_update_failed"})
        return {
            "ok": not failed,
            "partial": bool((updated or unchanged) and failed),
            "updated_order_ids": updated,
            "unchanged_order_ids": unchanged,
            "failed_orders": failed,
            "message": (
                f"Marked {len(clean_order_ids)} vehicle order(s) as untagged in Shopmonkey."
                if not failed
                else f"Updated {len(updated)} order(s); {len(failed)} remain pending."
            ),
            **({
                "error": "inspection_update_failed",
                "detail": "Some Shopmonkey inspection updates could not be cleared.",
            } if failed else {}),
        }
    except shopmonkey_service.ShopmonkeyApiError as exc:
        return shopmonkey_service._safe_error(exc)



def _fetch_catalog(paths: AppPaths) -> dict[str, Any]:
    client = shopmonkey_service._client()  # existing keychain-backed connection
    if client is None:
        return {"ok": False, "error": "not_configured", "detail": "Connect Shopmonkey first."}
    try:
        raw_orders = client.list_orders()
        raw_customers = client.search_customers()
        raw_vehicles = client.list_vehicles()
        raw_labels = client.list_labels()
        raw_workflows = client.list_workflow_statuses()
    except shopmonkey_service.ShopmonkeyApiError as exc:
        return shopmonkey_service._safe_error(exc)

    # Shopmonkey's company-wide order collection can repeat records across its
    # pagination boundary and omit other active orders. Vehicle records expose
    # an orderCount and a stable relationship route, so fill only detected gaps.
    unique_orders = {
        _clean(row.get("id"), 128): row
        for row in raw_orders
        if _clean(row.get("id"), 128)
    }
    listed_by_vehicle: dict[str, int] = {}
    for row in unique_orders.values():
        vehicle_id = _clean(row.get("vehicleId"), 128)
        if vehicle_id:
            listed_by_vehicle[vehicle_id] = listed_by_vehicle.get(vehicle_id, 0) + 1
    list_vehicle_orders = getattr(client, "list_vehicle_orders", None)
    if callable(list_vehicle_orders):
        for vehicle in raw_vehicles:
            vehicle_id = _clean(vehicle.get("id"), 128)
            try:
                expected_count = max(0, int(vehicle.get("orderCount") or 0))
            except (TypeError, ValueError):
                expected_count = 0
            if not vehicle_id or expected_count <= listed_by_vehicle.get(vehicle_id, 0):
                continue
            try:
                related_orders = list_vehicle_orders(vehicle_id)
            except shopmonkey_service.ShopmonkeyApiError as exc:
                logger.warning(
                    "Shopmonkey vehicle order recovery unavailable: code=%s request_id=%s",
                    exc.code,
                    exc.request_id,
                )
                continue
            for row in related_orders:
                order_id = _clean(row.get("id"), 128)
                if not order_id or order_id in unique_orders:
                    continue
                unique_orders[order_id] = row
                related_vehicle_id = _clean(row.get("vehicleId"), 128)
                if related_vehicle_id:
                    listed_by_vehicle[related_vehicle_id] = (
                        listed_by_vehicle.get(related_vehicle_id, 0) + 1
                    )
    raw_orders = list(unique_orders.values())

    raw_inspections = []
    list_inspections = getattr(client, "list_inspections", None)
    if callable(list_inspections):
        try:
            raw_inspections = list_inspections()
        except shopmonkey_service.ShopmonkeyApiError as exc:
            logger.warning(
                "Shopmonkey inspection status unavailable: code=%s request_id=%s",
                exc.code,
                exc.request_id,
            )

    inspection_items = _temporary_tag_inspection_items(raw_inspections)

    labels = {
        _clean(row.get("id"), 128): row
        for row in raw_labels
        if _clean(row.get("id"), 128)
    }
    workflows = {
        _clean(row.get("id"), 128): {
            "name": _clean(row.get("name")),
            "position": row.get("position"),
        }
        for row in raw_workflows
        if _clean(row.get("id"), 128)
    }
    customers = {
        _clean(row.get("id"), 128): {
            "id": _clean(row.get("id"), 128),
            "name": _customer_name(row),
            "tags": _tags(row.get("labels"), labels),
        }
        for row in raw_customers
        if _clean(row.get("id"), 128)
    }
    vehicles = {
        _clean(row.get("id"), 128): {
            "id": _clean(row.get("id"), 128),
            "name": _vehicle_name(row),
            "year": _clean(row.get("year"), 10),
            "make": _clean(row.get("make"), 80),
            "model": _clean(row.get("model"), 120),
            "submodel": _clean(row.get("submodel"), 120),
            "color": _clean(row.get("color"), 80),
            "vin": _clean(row.get("vin"), 40),
            "unit": _clean(row.get("unit"), 80),
            "license_plate": _clean(row.get("licensePlate"), 40),
            "owner_name": _clean(row.get("currentOwnerName"), 200),
            "created_at": _clean(row.get("createdDate"), 80),
            "updated_at": _clean(row.get("updatedDate"), 80),
            "deleted": bool(row.get("deleted")),
            "tags": _tags(row.get("labels"), labels),
        }
        for row in raw_vehicles
        if _clean(row.get("id"), 128)
    }

    orders: list[dict[str, Any]] = []
    for raw in raw_orders:
        order_id = _clean(raw.get("id"), 128)
        if not order_id:
            continue
        customer_id = _clean(raw.get("customerId"), 128)
        vehicle_id = _clean(raw.get("vehicleId"), 128)
        customer = customers.get(customer_id) or {
            "id": customer_id,
            "name": _clean(raw.get("generatedCustomerName")) or "Unassigned customer",
            "tags": [],
        }
        vehicle = vehicles.get(vehicle_id) or {
            "id": vehicle_id,
            "name": _clean(raw.get("generatedVehicleName")) or "No vehicle assigned",
            "year": "", "make": "", "model": "", "submodel": "",
            "color": "", "vin": "", "unit": "", "license_plate": "", "tags": [],
        }
        workflow_id = _clean(raw.get("workflowStatusId"), 128)
        nested_workflow = raw.get("workflowStatus") if isinstance(raw.get("workflowStatus"), dict) else {}
        workflow_record = workflows.get(workflow_id) or {}
        workflow = _clean(workflow_record.get("name")) or _clean(nested_workflow.get("name"))
        workflow_position = raw.get("workflowStatusPosition")
        if workflow_position is None:
            workflow_position = workflow_record.get("position")
        orders.append({
            "id": order_id,
            "number": _clean(raw.get("number"), 80),
            "public_id": _clean(raw.get("publicId"), 80),
            "name": _clean(raw.get("name")) or _clean(raw.get("generatedName")),
            "status": _clean(raw.get("status"), 40),
            "workflow": workflow,
            "workflow_status_id": workflow_id,
            "workflow_position": workflow_position,
            "workflow_updated_at": _clean(raw.get("workflowStatusDate"), 80),
            "authorized": bool(raw.get("authorized")),
            "archived": bool(raw.get("archived")),
            "created_at": _clean(raw.get("orderCreatedDate") or raw.get("createdDate"), 80),
            "updated_at": _clean(raw.get("updatedDate"), 80),
            "purchase_order_number": _clean(raw.get("purchaseOrderNumber"), 80),
            "customer": customer,
            "vehicle": vehicle,
            "tags": _tags(raw.get("labels"), labels),
        })
    for order in orders:
        tag_names = [
            *(tag["name"] for tag in order["tags"]),
            *(tag["name"] for tag in order["customer"]["tags"]),
            *(tag["name"] for tag in order["vehicle"]["tags"]),
        ]
        order["vehicle_at_dtm"] = any(_is_at_dtm_tag(name) for name in tag_names)
        order["delivered"] = (
            str(order.get("workflow") or "").strip().casefold() == _DELIVERED_WORKFLOW
        )
        inspection_item = inspection_items.get(order["id"])
        inspection_passed = bool(
            inspection_item and inspection_item["status"].casefold() == "green"
        )
        order["yard_tag_inspection_available"] = isinstance(inspection_item, dict)
        order["yard_tag_inspection_id"] = (
            inspection_item["inspection_id"] if inspection_item else ""
        )
        order["yard_tag_inspection_item_id"] = (
            inspection_item["item_id"] if inspection_item else ""
        )
        order["yard_tag_inspection_passed"] = inspection_passed
        order["yard_tag_tagged"] = inspection_passed
        order["yard_tag_printed"] = inspection_passed  # compatibility alias
        order["yard_tag_printed_at"] = (
            inspection_item["updated_at"] if inspection_passed and inspection_item else ""
        )
        order["yard_tag_status_source"] = "shopmonkey_inspection" if inspection_passed else ""
    orders.sort(key=lambda order: order["updated_at"] or order["created_at"], reverse=True)
    return {
        "ok": True,
        "orders": orders,
        "vehicles": list(vehicles.values()),
    }


def list_projects(paths: AppPaths) -> dict[str, Any]:
    catalog = _fetch_catalog(paths)
    if not catalog.get("ok"):
        return catalog
    workspaces = _workspace_index(paths)
    links = _read_order_links(paths)
    orders_by_id = {order["id"]: order for order in catalog["orders"]}
    groups: dict[str, dict[str, Any]] = {}
    build_count = 0
    for order in catalog["orders"]:
        workspace = workspaces.get(order["id"])
        order["build"] = {
            "attached": bool(workspace and workspace.get("draft_id")),
            "draft_id": _clean(workspace.get("draft_id"), 128) if workspace else "",
            "layout_id": _clean(workspace.get("layout_id"), 128) if workspace else "",
            "build_type": _clean(workspace.get("build_type"), 80) if workspace else "",
            "generated": bool(workspace and workspace.get("output_path")),
            "generated_at": _clean(workspace.get("generated_at"), 80) if workspace else "",
        }
        order["strip_link"] = _strip_link_summary(links.get(order["id"]), orders_by_id)
        build_count += int(order["build"]["attached"])
        customer = order["customer"]
        key = customer["id"] or "unassigned"
        group = groups.setdefault(key, {
            "id": customer["id"], "name": customer["name"], "tags": customer["tags"], "orders": [],
        })
        group["orders"].append(order)
    customers = sorted(groups.values(), key=lambda group: group["name"].casefold())
    result = {
        "ok": True,
        "source": "shopmonkey",
        "customers": customers,
        "summary": {
            "customers": len(customers),
            "orders": len(catalog["orders"]),
            "archived": sum(1 for order in catalog["orders"] if order["archived"]),
            "builds": build_count,
        },
    }
    shopmonkey_snapshot_service.write_snapshot(paths, "projects", {
        "customers": result["customers"],
        "summary": result["summary"],
    })
    return result


def link_strip_order(
    order_id: str, strip_order_id: str, paths: AppPaths,
) -> dict[str, Any]:
    order_id = _clean(order_id, 128)
    strip_order_id = _clean(strip_order_id, 128)
    if not _PROVIDER_ID.fullmatch(order_id):
        raise ValueError("Invalid Shopmonkey order ID")
    links = _read_order_links(paths)
    if not strip_order_id:
        links.pop(order_id, None)
        _write_order_links(paths, links)
        return {"ok": True, "strip_link": None}
    if not _PROVIDER_ID.fullmatch(strip_order_id) or strip_order_id == order_id:
        raise ValueError("Choose a different Shopmonkey order to use as the strip order")
    catalog = _fetch_catalog(paths)
    if not catalog.get("ok"):
        return catalog
    orders_by_id = {order["id"]: order for order in catalog["orders"]}
    if order_id not in orders_by_id or strip_order_id not in orders_by_id:
        raise ValueError("The selected Shopmonkey order could not be found")
    conflict = next((
        build_id for build_id, relation in links.items()
        if build_id != order_id and relation.get("strip_order_id") == strip_order_id
    ), "")
    if conflict:
        raise ValueError("That strip order is already linked to another build")
    links[order_id] = {"strip_order_id": strip_order_id, "linked_at": _now()}
    _write_order_links(paths, links)
    return {
        "ok": True,
        "strip_link": _strip_link_summary(links[order_id], orders_by_id),
    }


def vehicle_sale_record(order_id: str, paths: AppPaths) -> dict[str, Any]:
    order_id = _clean(order_id, 128)
    if not _PROVIDER_ID.fullmatch(order_id):
        raise ValueError("Invalid Shopmonkey order ID")
    catalog = _fetch_catalog(paths)
    if not catalog.get("ok"):
        return catalog
    order = next((row for row in catalog["orders"] if row["id"] == order_id), None)
    if order is None:
        raise ValueError("Shopmonkey order was not found")
    from . import vehicle_sale_service

    return {
        "ok": True,
        "record": vehicle_sale_service.record_for_shopmonkey_order(order, paths),
    }


def _layouts(paths: AppPaths) -> dict[str, Any]:
    try:
        config = load_config("vehicle_layouts.json", paths)
    except FileNotFoundError:
        config = load_bundled_config("vehicle_layouts.json", paths)
    return config.get("vehicles") if isinstance(config.get("vehicles"), dict) else {}


def _agency_abbreviation(name: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", name)
    return "".join(word[0] for word in words[:5]).upper()


def _context(order: dict[str, Any], workspace: dict[str, Any], draft_notes: str) -> dict[str, Any]:
    order_id = order["id"]
    vehicle = order["vehicle"]
    tags = {
        "order": order["tags"],
        "customer": order["customer"]["tags"],
        "vehicle": vehicle["tags"],
    }
    individual = {
        "individual_id": f"shopmonkey-{order_id}",
        "unit_number": vehicle["unit"],
        "vin": vehicle["vin"],
        "year": vehicle["year"],
        "make": vehicle["make"],
        "model": vehicle["model"],
        "color": vehicle["color"],
        "draft_id": workspace["draft_id"],
        "notes": draft_notes,
        "status": "draft",
    }
    unit = {
        "unit_id": f"shopmonkey-{order_id}",
        "vehicle_model": workspace["layout_id"],
        "build_type": workspace["build_type"],
        "preset_id": workspace["preset_id"],
        "quantity": 1,
        "individuals": [individual],
    }
    project = {
        "project_id": f"shopmonkey-{order_id}",
        "source_system": "shopmonkey",
        "shopmonkey_order_id": order_id,
        "shopmonkey_order_number": order["number"],
        "shopmonkey_order_status": order["status"],
        "shopmonkey_workflow": order["workflow"],
        "shopmonkey_workflow_position": order["workflow_position"],
        "shopmonkey_authorized": order["authorized"],
        "shopmonkey_archived": order["archived"],
        "shopmonkey_vehicle_at_dtm": order["vehicle_at_dtm"],
        "shopmonkey_yard_tag_tagged": order["yard_tag_tagged"],
        "shopmonkey_yard_tag_printed": order["yard_tag_printed"],
        "shopmonkey_tags": tags,
        "project_type": "build",
        "service_details": {},
        "customer": {
            "agency": order["customer"]["name"],
            "agency_abbreviation": _agency_abbreviation(order["customer"]["name"]),
            "build_year": vehicle["year"],
            "sales_rep": "",
        },
        "build_units": [unit],
    }
    return {"project": project, "unit": unit, "individual": individual}


def open_build(order_id: str, body: dict[str, Any], paths: AppPaths) -> dict[str, Any]:
    order_id = _clean(order_id, 128)
    if not _PROVIDER_ID.fullmatch(order_id):
        return {"ok": False, "error": "invalid_order_id", "detail": "Invalid Shopmonkey order ID."}
    catalog = _fetch_catalog(paths)
    if not catalog.get("ok"):
        return catalog
    order = next((row for row in catalog["orders"] if row["id"] == order_id), None)
    if order is None:
        return {"ok": False, "error": "order_not_found", "detail": "Shopmonkey order was not found."}

    workspace = _read_workspace(paths, order_id)
    if workspace:
        try:
            draft = load_draft(_clean(workspace.get("draft_id"), 128), paths.workspace_drafts_dir)
        except (FileNotFoundError, ValueError, TypeError):
            workspace = None

    if workspace is None:
        try:
            draft = load_draft_for_request(_draft_id_for_order(order_id), paths)
            layout_id = _clean(draft.vehicle_info.get("VehicleType"), 128)
            if layout_id in _layouts(paths):
                workspace = {
                    "schema_version": _WORKSPACE_VERSION,
                    "shopmonkey_order_id": order_id,
                    "draft_id": draft.draft_id,
                    "layout_id": layout_id,
                    "build_type": _clean(draft.vehicle_info.get("BuildType"), 80) or "Patrol",
                    "preset_id": _clean(draft.vehicle_info.get("ShopmonkeyPresetID"), 128) or "blank_custom",
                    "created_at": draft.created_at,
                    "updated_at": _now(),
                }
        except FileNotFoundError:
            pass

    if workspace is None:
        layout_id = _clean(body.get("layout_id"), 128)
        build_type = _clean(body.get("build_type"), 80) or "Patrol"
        preset_id = _clean(body.get("preset_id"), 128) or "blank_custom"
        layouts = _layouts(paths)
        try:
            layout_id = resolve_vehicle_type(layout_id, {"vehicles": layouts})
        except (KeyError, ValueError, TypeError):
            pass
        if layout_id not in layouts:
            return {
                "ok": False,
                "error": "layout_required",
                "detail": "Choose the vehicle layout used by the build-sheet creator.",
            }
        parts, overrides = _load_preset_draft_parts(preset_id, paths)
        draft = new_draft(parts=parts)
        draft.draft_id = _draft_id_for_order(order_id)
        draft.placement_overrides = overrides
        workspace = {
            "schema_version": _WORKSPACE_VERSION,
            "shopmonkey_order_id": order_id,
            "draft_id": draft.draft_id,
            "layout_id": layout_id,
            "build_type": build_type,
            "preset_id": preset_id,
            "created_at": _now(),
            "updated_at": _now(),
        }

    vehicle = order["vehicle"]
    workspace["updated_at"] = _now()
    draft.vehicle_info.update({
        "VehicleType": workspace["layout_id"],
        "VehicleIdentity": {"layout_id": workspace["layout_id"]},
        "Agency": order["customer"]["name"],
        "AgencyAbbreviation": _agency_abbreviation(order["customer"]["name"]),
        "BuildYear": vehicle["year"],
        "ProjectID": safe_project_id(order["number"] or order["public_id"] or order_id, fallback="SHOPMONKEY"),
        "BuildType": workspace["build_type"],
        "ProjectType": "build",
        "ServiceDetails": {},
        "project_total_units": 1,
        "CanonicalVehicleName": vehicle["name"],
        "NewVehicle": {
            "MODEL": " ".join(filter(None, [vehicle["make"], vehicle["model"], vehicle["submodel"]])),
            "UNIT ID": vehicle["unit"],
            "VIN": vehicle["vin"],
            "YEAR": vehicle["year"],
            "COLOR": vehicle["color"],
        },
        "ExistingVehicle": {},
        "ShopmonkeyOrderID": order_id,
        "ShopmonkeyCustomerID": order["customer"]["id"],
        "ShopmonkeyVehicleID": vehicle["id"],
        "ShopmonkeyOrderNumber": order["number"],
        "ShopmonkeyPresetID": workspace["preset_id"],
        "ShopmonkeyTags": {
            "order": [tag["name"] for tag in order["tags"]],
            "customer": [tag["name"] for tag in order["customer"]["tags"]],
            "vehicle": [tag["name"] for tag in vehicle["tags"]],
        },
    })
    save_draft(draft, paths.workspace_drafts_dir)
    _write_workspace(paths, workspace)
    context = _context(
        order,
        workspace,
        (draft.notes.get("INSTALLATION NOTES") or [""])[0],
    )
    return {"ok": True, "source": "shopmonkey", "draft_id": draft.draft_id, **context}


def generate_build(order_id: str, paths: AppPaths) -> dict[str, Any]:
    """Render the order-attached draft and retain only its local output pointer."""
    order_id = _clean(order_id, 128)
    if not _PROVIDER_ID.fullmatch(order_id):
        return {"ok": False, "error": "invalid_order_id", "detail": "Invalid Shopmonkey order ID."}
    workspace = _read_workspace(paths, order_id)
    if workspace is None:
        return {"ok": False, "error": "build_not_started", "detail": "Start the build sheet first."}
    # Shopmonkey owns order, customer, and vehicle identity. Refresh the
    # attached draft immediately before every export so corrections made in
    # Shopmonkey cannot be hidden by an older local editor snapshot.
    synchronized = open_build(order_id, {}, paths)
    if not synchronized.get("ok"):
        return synchronized
    workspace = _read_workspace(paths, order_id)
    if workspace is None:
        return {"ok": False, "error": "build_not_started", "detail": "Start the build sheet first."}
    result = handle_generate_from_draft({
        "draft_id": workspace.get("draft_id", ""),
        "existing_output_path": workspace.get("output_path", ""),
        "replace_previous_exports": True,
        "previous_export_paths": [workspace.get("output_path", "")],
    }, paths)
    if not result.get("ok"):
        return result
    workspace["output_path"] = _clean(result.get("output_path"), 2000)
    workspace["generated_at"] = _now()
    workspace["updated_at"] = _now()
    _write_workspace(paths, workspace)
    return {
        **result,
        "shopmonkey_order_id": order_id,
        "attached": True,
        "generated_at": workspace["generated_at"],
    }


def shopmonkey_order_candidates(paths: AppPaths) -> dict[str, Any]:
    """Return full-VIN Shopmonkey vehicles with optional connected order context."""
    catalog = _fetch_catalog(paths)
    if not catalog.get("ok"):
        return catalog
    records = []
    ordered_vehicle_ids: set[str] = set()
    for order in catalog["orders"]:
        vehicle = order["vehicle"]
        normalized_vin = re.sub(r"[^A-Z0-9]", "", str(vehicle.get("vin") or "").upper())
        if not vehicle["id"] or len(normalized_vin) != 17:
            continue
        ordered_vehicle_ids.add(vehicle["id"])
        records.append({
            "source_type": "shopmonkey_vehicle",
            "source_id": vehicle["id"],
            "source_ids": [order["id"]],
            "source_label": "Shopmonkey vehicle",
            "customer_id": order["customer"]["id"],
            "vehicle_id": vehicle["id"],
            "agency": order["customer"]["name"],
            "vin": vehicle["vin"],
            "quote_number": order["number"],
            "order_label": _order_label(order),
            "date_received": order["created_at"][:10],
            "vehicle_summary": vehicle["name"],
            "unit_number": vehicle["unit"],
            "project_status": order["workflow"] or order["status"],
            "archived": order["archived"],
            "vehicle_at_dtm": order["vehicle_at_dtm"],
            "delivered": order["delivered"],
            "delivered_at": order["workflow_updated_at"] if order["delivered"] else "",
            "yard_tag_printed": order["yard_tag_printed"],
            "yard_tag_tagged": order["yard_tag_tagged"],
            "yard_tag_printed_at": order["yard_tag_printed_at"],
            "yard_tag_inspection_available": order["yard_tag_inspection_available"],
            "yard_tag_inspection_id": order["yard_tag_inspection_id"],
            "yard_tag_inspection_item_id": order["yard_tag_inspection_item_id"],
            "yard_tag_inspection_passed": order["yard_tag_inspection_passed"],
            "yard_tag_status_source": order["yard_tag_status_source"],
            "order_tags": [tag["name"] for tag in order["tags"]],
            "customer_tags": [tag["name"] for tag in order["customer"]["tags"]],
            "vehicle_tags": [tag["name"] for tag in vehicle["tags"]],
        })
    for vehicle in catalog.get("vehicles") or []:
        normalized_vin = re.sub(r"[^A-Z0-9]", "", str(vehicle.get("vin") or "").upper())
        if (
            vehicle["id"] in ordered_vehicle_ids
            or vehicle.get("deleted")
            or len(normalized_vin) != 17
        ):
            continue
        vehicle_tags = [tag["name"] for tag in vehicle["tags"]]
        records.append({
            "source_type": "shopmonkey_vehicle",
            "source_id": vehicle["id"],
            "source_ids": [],
            "source_label": "Shopmonkey vehicle · no order yet",
            "customer_id": "",
            "vehicle_id": vehicle["id"],
            "agency": vehicle.get("owner_name") or "",
            "vin": vehicle["vin"],
            "quote_number": "",
            "order_label": "",
            "date_received": str(vehicle.get("created_at") or "")[:10],
            "vehicle_summary": vehicle["name"],
            "unit_number": vehicle["unit"],
            "project_status": "No order yet",
            "archived": False,
            "vehicle_at_dtm": any(_is_at_dtm_tag(name) for name in vehicle_tags),
            "delivered": False,
            "delivered_at": "",
            "yard_tag_printed": False,
            "yard_tag_tagged": False,
            "yard_tag_printed_at": "",
            "yard_tag_inspection_available": False,
            "yard_tag_inspection_id": "",
            "yard_tag_inspection_item_id": "",
            "yard_tag_inspection_passed": False,
            "yard_tag_status_source": "",
            "order_tags": [],
            "customer_tags": [],
            "vehicle_tags": vehicle_tags,
        })
    return {"ok": True, "records": records}
