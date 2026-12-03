from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler

from ...paths import AppPaths
from ..services import shopmonkey_snapshot_service, temporary_tag_service
from .http import send_json


ROUTE_PREFIX = "/api/temporary-tags"


def _send_download(
    handler: BaseHTTPRequestHandler, content: bytes, mime: str, filename: str,
) -> None:
    safe_filename = filename.replace('"', "")
    handler.send_response(200)
    handler.send_header("Content-Type", mime)
    handler.send_header("Content-Length", str(len(content)))
    handler.send_header("Content-Disposition", f'attachment; filename="{safe_filename}"')
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(content)


def route_temporary_tags(
    handler: BaseHTTPRequestHandler,
    method: str,
    path: str,
    body: dict,
    paths: AppPaths,
) -> bool:
    try:
        if method == "GET" and path == ROUTE_PREFIX:
            send_json(handler, temporary_tag_service.list_batches(paths))
            return True
        if method == "GET" and path == f"{ROUTE_PREFIX}/candidates":
            send_json(handler, temporary_tag_service.list_vehicle_candidates(paths))
            return True
        if method == "GET" and path == f"{ROUTE_PREFIX}/candidates/snapshot":
            send_json(handler, shopmonkey_snapshot_service.read_snapshot(
                paths, "yard-tag-candidates",
            ))
            return True
        if method == "GET" and path.startswith(f"{ROUTE_PREFIX}/download/"):
            batch_id = path.rsplit("/", 1)[-1]
            _send_download(
                handler, *temporary_tag_service.download_batch_pdf(batch_id, paths)
            )
            return True
        if method != "POST":
            return False
        if path == f"{ROUTE_PREFIX}/new":
            send_json(handler, {"ok": True, "record": temporary_tag_service.new_batch()})
            return True
        if path == f"{ROUTE_PREFIX}/save":
            send_json(handler, temporary_tag_service.save_batch(body, paths))
            return True
        if path == f"{ROUTE_PREFIX}/open-pdf":
            send_json(handler, temporary_tag_service.open_batch_pdf(
                str(body.get("batch_id") or ""),
                paths,
                allow_incomplete=bool(body.get("allow_incomplete", False)),
            ))
            return True
        if path == f"{ROUTE_PREFIX}/print-pdf":
            send_json(handler, temporary_tag_service.print_batch_pdf(
                str(body.get("batch_id") or ""),
                paths,
                allow_incomplete=bool(body.get("allow_incomplete", False)),
            ))
            return True
        if path == f"{ROUTE_PREFIX}/print-tag":
            send_json(handler, temporary_tag_service.print_saved_tag(
                str(body.get("batch_id") or ""),
                str(body.get("item_id") or ""),
                paths,
                record_id=str(body.get("record_id") or ""),
            ))
            return True
        if path == f"{ROUTE_PREFIX}/confirm-tagged":
            send_json(handler, temporary_tag_service.confirm_batch_tagged(
                str(body.get("batch_id") or ""),
                paths,
                item_ids=[str(value or "") for value in (body.get("item_ids") or [])],
            ))
            return True
        if path == f"{ROUTE_PREFIX}/mark-tagged":
            send_json(handler, temporary_tag_service.mark_vehicle_tagged(
                [str(value or "") for value in (body.get("order_ids") or [])],
                paths,
                record_id=str(body.get("record_id") or ""),
            ))
            return True
        if path == f"{ROUTE_PREFIX}/mark-untagged":
            send_json(handler, temporary_tag_service.mark_vehicle_untagged(
                [str(value or "") for value in (body.get("order_ids") or [])],
                paths,
                record_id=str(body.get("record_id") or ""),
            ))
            return True
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        send_json(handler, {"ok": False, "error": str(exc)}, status=400)
        return True
    return False
