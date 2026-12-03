from __future__ import annotations

import json
import logging
import os
import secrets
import socket
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from ..paths import AppPaths, ensure_workspace
from ..startup_splash import (
    close_startup_splash,
    startup_splash_active,
    update_startup_status,
)
from .routes import agencies as agency_routes
from .routes import sales_reps as sales_rep_routes
from .services import agency_service, sales_rep_service
from .services.shared_settings_service import sync_shared_settings_at_startup
from .routes import assets as asset_routes
from .routes import builds as build_routes
from .routes import cloud_status as cloud_status_routes
from .routes import config as config_routes
from .routes import drafts as draft_routes
from .routes import exports as export_routes
from .routes import generation as generation_routes
from .routes import operations as operations_routes
from .routes import calendar as calendar_routes
from .routes import preview as preview_routes
from .routes import parts_db as parts_db_routes
from .routes import photo_gallery as photo_gallery_routes
from .routes import presets as preset_routes
from .routes import projects as project_routes
from .routes import quickbooks as quickbooks_routes
from .routes import shopmonkey as shopmonkey_routes
from .routes import pricing as pricing_routes
from .routes import templates as template_routes
from .routes import ui_preferences as ui_preferences_routes
from .routes import updates as update_routes
from .routes import uploads as upload_routes
from .routes import validation as validation_routes
from .routes import vehicle_catalog as vehicle_catalog_routes
from .routes import vehicle_sales as vehicle_sales_routes
from .routes import used_vehicles as used_vehicles_routes
from .routes import strip_documentation as strip_documentation_routes
from .routes import temporary_tags as temporary_tags_routes
from .services.template_service import pick_folder as _pick_folder
from .services.request_access_service import authorize_request

PORT = 7655
_UI_FILE = Path(__file__).parent.parent / "ui" / "index.html"
_UI_DIR = Path(__file__).parent.parent / "ui"

from ..version import get_app_version

_runtime_version = get_app_version()
_APP_VERSION = "dev" if _runtime_version == "dev" else f"v{_runtime_version}"

_MIME_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


def _desktop_ui_url(port: int = PORT) -> str:
    """Return a release-specific top-level URL to bypass retained WebView caches."""
    return f"http://localhost:{port}/?v={_APP_VERSION}"


class Handler(BaseHTTPRequestHandler):
    paths: AppPaths = AppPaths()
    upload_token: str = ""

    def log_message(self, fmt, *args):
        pass

    # ── GET ───────────────────────────────────────────────────────────────────

    def do_GET(self):
        path = urlparse(self.path).path

        if not self._request_allowed("GET", path):
            return

        if path in ("/", "/index.html"):
            self._serve_ui()
        elif path == "/status":
            self._api(generation_routes.get_status(self.paths))
        elif path == "/api/ui-preferences":
            self._api(ui_preferences_routes.get_preferences(self.paths))
        elif path in config_routes.GET_ROUTES:
            self._api(config_routes.get_config(path, self.paths))
        elif path == "/api/template/info":
            self._api(template_routes.get_info(self.paths))
        elif path == "/api/template/pick-folder":
            self._api(template_routes.get_pick_folder())
        elif path == "/api/generate/pick-folder":
            self._api(generation_routes.get_pick_export_folder())
        elif path == "/api/assets/list":
            self._api(asset_routes.get_list(self.paths))
        elif path.startswith("/assets/"):
            status, body, ctype = asset_routes.get_asset(path[len("/assets/"):], self.paths)
            self._send(status, body, ctype)
        elif path.startswith("/api/validate/"):
            if not validation_routes.route_validation(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/draft/") or path == "/api/draft/list":
            if not draft_routes.route_drafts(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/presets" or path.startswith("/api/presets/"):
            if not preset_routes.route_presets(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path in {"/api/agencies", "/api/agencies/choices", "/api/agencies/search"}:
            if not agency_routes.route_agencies(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/parts-db" or path.startswith("/api/parts-db/"):
            if not parts_db_routes.route_parts_db(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/photo-gallery/"):
            if not photo_gallery_routes.route_photo_gallery(self, "GET", path, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/uploads/"):
            if not upload_routes.route_uploads(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/sales-reps" or path == "/api/sales-reps/search":
            if not sales_rep_routes.route_sales_reps(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/project/pick-output-root":
            self._api(_pick_folder())
        elif path == "/api/projects" or path.startswith("/api/projects/") or path.startswith("/api/project/"):
            if not project_routes.route_projects(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/update/"):
            if not update_routes.route_updates(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/cloud/"):
            if not cloud_status_routes.route_cloud_status(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/calendar" or path.startswith("/api/calendar/"):
            if not calendar_routes.route_calendar(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/operations/"):
            if not operations_routes.route_operations(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/quickbooks/"):
            if not quickbooks_routes.route_quickbooks(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(shopmonkey_routes.ROUTE_PREFIX):
            if not shopmonkey_routes.route_shopmonkey(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(pricing_routes.ROUTE_PREFIX):
            if not pricing_routes.route_pricing(self, "GET", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(vehicle_catalog_routes.ROUTE_PREFIX):
            if not vehicle_catalog_routes.route_vehicle_catalog(self, "GET", path):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(used_vehicles_routes.ROUTE_PREFIX):
            if not used_vehicles_routes.route_used_vehicles(
                self, "GET", path, {}, self.paths,
            ):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(vehicle_sales_routes.ROUTE_PREFIX):
            if not vehicle_sales_routes.route_vehicle_sales(
                self, "GET", path, {}, self.paths,
            ):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(strip_documentation_routes.ROUTE_PREFIX):
            if not strip_documentation_routes.route_strip_documentation(
                self, "GET", path, {}, self.paths,
            ):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(temporary_tags_routes.ROUTE_PREFIX):
            if not temporary_tags_routes.route_temporary_tags(
                self, "GET", path, {}, self.paths,
            ):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/ui/"):
            self._serve_static(path[len("/ui/"):])
        elif path == "/favicon.ico":
            self._send(204, b"", "text/plain")
        else:
            self._send(404, b"Not found", "text/plain")

    # ── POST ──────────────────────────────────────────────────────────────────

    def do_POST(self):
        path = urlparse(self.path).path

        if not self._request_allowed("POST", path):
            return

        # Upload bodies are streamed directly to durable staging. Reading them
        # through _read_json would materialize large videos in memory.
        if path.startswith("/api/uploads/") and path.endswith("/content"):
            if not upload_routes.route_upload_content(self, path, self.paths):
                self._send(404, b"Not found", "text/plain")
            return

        body = self._read_json()

        if path == "/parse":
            self._api(generation_routes.post_parse(body, self.paths))
        elif path == "/generate":
            self._api(generation_routes.post_generate(body, self.paths))
        elif path == "/api/generate/delete-old":
            self._api(generation_routes.post_delete_old(body, self.paths))
        elif path == "/open":
            self._api(export_routes.post_open(body, self.paths))
        elif path == "/api/ui-preferences/theme":
            self._api(ui_preferences_routes.save_theme(body, self.paths))
        elif path == "/api/export/pdf":
            self._api(export_routes.post_pdf(body, self.paths))
        elif path in config_routes.POST_ROUTES:
            self._api(config_routes.post_save(path, body, self.paths))
        elif path == config_routes.CREATE_PLACEHOLDER_VEHICLE_ROUTE:
            self._api(config_routes.post_create_placeholder_vehicle(body, self.paths))
        elif path == "/api/assets/upload":
            self._api(asset_routes.post_upload(body, self.paths))
        elif path == "/api/assets/delete":
            self._api(asset_routes.post_delete(body, self.paths))
        elif path == "/api/template/generate":
            self._api(template_routes.post_generate(body, self.paths))
        elif path == "/api/validate":
            if not validation_routes.route_validation(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/preview/plan":
            if not preview_routes.route_preview(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/draft/"):
            if not draft_routes.route_drafts(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/build/"):
            if not build_routes.route_builds(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/presets/save" or (path.startswith("/api/presets/") and path.endswith("/clone")):
            if not preset_routes.route_presets(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path in {"/api/agency/save", "/api/agency/default-preferences"}:
            if not agency_routes.route_agencies(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/parts-db" or path.startswith("/api/parts-db/"):
            if not parts_db_routes.route_parts_db(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/photo-gallery/"):
            if not photo_gallery_routes.route_photo_gallery(self, "POST", path, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/uploads/"):
            if not upload_routes.route_uploads(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/sales-rep/save":
            if not sales_rep_routes.route_sales_reps(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/project/save" or path.startswith("/api/project/"):
            if not project_routes.route_projects(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/update/"):
            if not update_routes.route_updates(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/cloud/"):
            if not cloud_status_routes.route_cloud_status(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path == "/api/calendar" or path.startswith("/api/calendar/"):
            if not calendar_routes.route_calendar(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/operations/"):
            if not operations_routes.route_operations(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/quickbooks/"):
            if not quickbooks_routes.route_quickbooks(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(shopmonkey_routes.ROUTE_PREFIX):
            if not shopmonkey_routes.route_shopmonkey(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(pricing_routes.ROUTE_PREFIX):
            if not pricing_routes.route_pricing(self, "POST", path, body, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(used_vehicles_routes.ROUTE_PREFIX):
            if not used_vehicles_routes.route_used_vehicles(
                self, "POST", path, body, self.paths,
            ):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(vehicle_sales_routes.ROUTE_PREFIX):
            if not vehicle_sales_routes.route_vehicle_sales(
                self, "POST", path, body, self.paths,
            ):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(strip_documentation_routes.ROUTE_PREFIX):
            if not strip_documentation_routes.route_strip_documentation(
                self, "POST", path, body, self.paths,
            ):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith(temporary_tags_routes.ROUTE_PREFIX):
            if not temporary_tags_routes.route_temporary_tags(
                self, "POST", path, body, self.paths,
            ):
                self._send(404, b"Not found", "text/plain")
        else:
            self._send(404, b"Not found", "text/plain")

    # ── DELETE ────────────────────────────────────────────────────────────────

    def do_DELETE(self):
        path = urlparse(self.path).path
        if not self._request_allowed("DELETE", path):
            return
        if path.startswith("/api/presets/"):
            if not preset_routes.route_presets(self, "DELETE", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/agency/"):
            if not agency_routes.route_agencies(self, "DELETE", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/sales-rep/"):
            if not sales_rep_routes.route_sales_reps(self, "DELETE", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/draft/"):
            if not draft_routes.route_drafts(self, "DELETE", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        elif path.startswith("/api/project/"):
            if not project_routes.route_projects(self, "DELETE", path, {}, self.paths):
                self._send(404, b"Not found", "text/plain")
        else:
            self._send(404, b"Not found", "text/plain")

    # ── HTTP helpers ──────────────────────────────────────────────────────────

    def _serve_ui(self):
        html = (
            _UI_FILE.read_text("utf-8")
            if _UI_FILE.exists()
            else f"<h1>UI file not found: {_UI_FILE}</h1>"
        )
        html = html.replace("{{APP_VERSION}}", _APP_VERSION)
        html = html.replace("{{UPLOAD_TOKEN}}", self.upload_token)
        theme = ui_preferences_routes.get_preferences(self.paths).get("theme", "")
        html = html.replace("{{THEME}}", theme)
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8", cache_control="no-store")

    def _serve_static(self, rel_path: str):
        file_path = (_UI_DIR / rel_path).resolve()
        # Prevent path traversal outside _UI_DIR
        try:
            file_path.relative_to(_UI_DIR.resolve())
        except ValueError:
            self._send(403, b"Forbidden", "text/plain")
            return
        if not file_path.exists() or not file_path.is_file():
            self._send(404, b"Not found", "text/plain")
            return
        suffix = file_path.suffix.lower()
        ctype = _MIME_TYPES.get(suffix, "application/octet-stream")
        self._send(
            200, file_path.read_bytes(), ctype,
            cache_control="no-store" if suffix in {".js", ".css", ".html"} else None,
        )

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        try:
            return json.loads(raw)
        except Exception:
            return {}

    def _send(self, code: int, body: bytes, ctype: str, *, cache_control: str | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", len(body))
        if cache_control:
            self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self.wfile.write(body)

    def _request_allowed(self, method: str, path: str) -> bool:
        decision = authorize_request(method, path)
        if decision.allowed:
            return True
        external_connection = path.startswith(("/api/quickbooks/", "/api/shopmonkey/"))
        self._send(
            decision.status,
            json.dumps({"ok": False, "error": decision.error}).encode("utf-8"),
            "application/json",
            cache_control="no-store" if external_connection else None,
        )
        return False

    def _api(self, data: dict):
        self._send(200, json.dumps(data).encode("utf-8"), "application/json")


class _ReuseHTTPServer(ThreadingHTTPServer):
    """Local UI server that keeps slow integrations off the request queue.

    Cloud identity, SharePoint, and QuickBooks calls can each take tens of
    seconds when a provider is offline or throttling.  A single-threaded
    HTTPServer made one such request block every UI API call, which looked
    like a frozen desktop application.
    """

    allow_reuse_address = True
    daemon_threads = True


def create_http_server(paths: AppPaths, *, host: str = "127.0.0.1",
                       port: int = PORT, handler_class=Handler) -> _ReuseHTTPServer:
    """Construct the local HTTP surface without GUI or provider workers.

    Each server owns its paths; this does not make the process-wide adapters
    multi-user. Public hosting needs the separate Stage 2 authorization work.
    """
    class BoundHandler(handler_class):
        pass

    BoundHandler.paths = paths
    BoundHandler.upload_token = secrets.token_urlsafe(32)
    return _ReuseHTTPServer((host, port), BoundHandler)


def _port_is_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_for_server_ready(port: int, *, timeout_seconds: float = 5.0) -> bool:
    """Wait until the HTTP server is accepting connections."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.05)
    return False


def _setup_logging(workspace_dir: Path) -> None:
    workspace_dir.mkdir(parents=True, exist_ok=True)
    log_file = workspace_dir / "dtm_buildsheet.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )


# Interval between background syncs of /Settings/, /Projects/, /Drafts/.
# 60s is the sweet spot: short enough that teammates see changes within
# ~2 min worst-case (60s app poll + ~30s workflow pipeline), low enough
# bandwidth that even a busy team-of-10 only generates ~10 list_files
# calls per minute against SharePoint.
_PERIODIC_SYNC_INTERVAL_SECONDS = 60
# Folder identity failures need review and will not clear by retrying every
# minute. Keep the ordinary settings/project eTag check fast while still
# retrying lifecycle provisioning periodically and on every manual sync.
_FOLDER_RETRY_INTERVAL_SECONDS = 15 * 60
_last_folder_retry_at = 0.0


# Serialize concurrent sync invocations. Without this, the periodic loop
# and /api/cloud/sync (the modal's "Force Sync" button) could run
# simultaneously: each sets _sync_in_progress True, the faster one finishes
# and sets it back to False mid-way through the other, the API reports
# "synced!" while work is still in flight. Lock makes "force sync" wait
# for any in-progress periodic sync to finish before starting its own pass.
_sync_lock = threading.Lock()
_sync_in_progress = False  # noqa: PLW0603 — see run_sync_now() for the contract
_initial_cloud_sync_complete = threading.Event()
# When True, the UI suppresses the cloud-chip spinner while a sync cycle is
# in flight. Periodic 60s background syncs always run quiet — the user
# doesn't see a spinner for the polling/checking phase that 99% of cycles
# never finds any changes in. Manual force-sync flips this off so the
# explicit user-triggered action still gets a spinner.
_sync_quiet = False  # noqa: PLW0603

# Most-recent sync's change list, e.g.
#   {"summary": "2 agencies added · 1 project modified", "expires_at": <unix>}
# Set after each sync that actually transferred something. Cleared by the
# status-endpoint hook once expires_at is in the past so the modal
# briefly shows what changed and then quietly goes away.
_last_sync_changes: dict | None = None  # noqa: PLW0603
_SYNC_CHANGES_DISPLAY_SECONDS = 10

# Unix timestamp until which the cloud chip should keep spinning AFTER a
# quiet periodic sync finished with actual transfers. Without this the
# quiet sync would only ever bump the modal "changes" row without giving
# the user any visual indication that data was just moving. Holding the
# spinner for 3s after transfer is enough that a glance at the chip
# catches the activity.
_visible_hold_until: float = 0.0  # noqa: PLW0603
_VISIBLE_HOLD_AFTER_TRANSFER_SECONDS = 3.0

# Monotonically-increasing counter incremented every time a sync produces
# observable changes (updated/deleted/uploaded files). Surfaced in the
# /api/cloud/status response so the UI can detect "data changed under me"
# and re-fetch its lists without waiting for the user to click around.
_data_version = 0  # noqa: PLW0603 — see _bump_data_version()


def is_sync_in_progress() -> bool:
    """True while a sync (initial or periodic or forced) is mid-flight."""
    return _sync_in_progress


def get_data_version() -> int:
    """Return the current data-version counter for the cloud status payload."""
    return _data_version


def _qb_agency_profile_fingerprints(paths: AppPaths) -> dict[str, str]:
    """Snapshot only agency fields that are eligible for QuickBooks writes."""
    agency_service.warmup_cache(paths, force=True)
    return {
        record.agency_id: json.dumps(
            agency_service.customer_profile_fields(record),
            sort_keys=True,
            separators=(",", ":"),
        )
        for record in agency_service.load_agencies(paths)
        if not record.qb_customer_id
    }


def _changed_qb_agency_ids(
    updated_files: list[str],
    before: dict[str, str],
    after: dict[str, str],
) -> set[str]:
    """Return downloaded agencies whose QBO-facing profile really changed.

    SharePoint can report every agency as downloaded when its local eTag cache
    is rebuilt. Comparing the actual outbound profile prevents that hydration
    event from flooding QBO with updates to every existing Customer.
    """
    downloaded_ids = {
        entry.removeprefix("agencies/").removesuffix(".json")
        for entry in updated_files
        if entry.startswith("agencies/")
        and entry.endswith(".json")
        and not entry.startswith("agencies/(deleted) ")
    }
    return {
        agency_id
        for agency_id in downloaded_ids
        if agency_id in after and before.get(agency_id) != after[agency_id]
    }


def is_sync_in_progress_visible() -> bool:
    """Status-endpoint hook: True only when the cloud chip SHOULD spin.

    Three conditions surface the spinner:
      1. Force-sync is running (raw flag set, quiet=False).
      2. A quiet periodic sync just transferred something and we're
         still inside the brief hold window so a glance at the chip
         catches the activity (_visible_hold_until > now).
    """
    if _sync_in_progress and not _sync_quiet:
        return True
    if _visible_hold_until > _now_unix():
        return True
    return False


def get_sync_changes_summary() -> dict | None:
    """Return the most-recent change summary if it hasn't aged out yet.

    Auto-clears the slot once the display window has elapsed so the modal
    naturally goes back to "nothing to show" without an explicit reset."""
    global _last_sync_changes
    snap = _last_sync_changes
    if snap is None:
        return None
    if snap.get("expires_at", 0) < _now_unix():
        _last_sync_changes = None
        return None
    return {"summary": snap["summary"], "items": snap.get("items", [])}


def _now_unix() -> float:
    return time.time()


def _record_change_summary(work_report: dict, settings_report,
                           queue_report: dict, update_report: dict | None) -> None:
    """Build a human-readable summary of what just got synced, and stash it
    for the next few cloud_status polls so the modal can show it.

    Settings updates come back as a list of filenames; we collapse them to
    counts per kind (agencies, sales reps, presets, general configs).
    Work data already comes back as counts. Queue items are retry
    successes, surfaced as "queued change(s) sent". Update queue is the
    auto-update installer reaching the .queued_installer dir.
    """
    global _last_sync_changes
    items: list[str] = []

    if settings_report and settings_report.updated:
        kinds: dict[str, int] = {}
        for name in settings_report.updated:
            kind = "settings"
            if name.startswith("agencies/"):
                kind = "agencies"
            elif name.startswith("sales_reps/"):
                kind = "sales reps"
            elif name.startswith("presets/"):
                kind = "presets"
            kinds[kind] = kinds.get(kind, 0) + 1
        for kind, n in kinds.items():
            items.append(f"{n} {kind} updated")

    proj_up = work_report.get("projects_updated") or 0
    proj_del = work_report.get("projects_deleted") or 0
    proj_pushed = work_report.get("projects_uploaded") or 0
    draft_up = work_report.get("drafts_updated") or 0
    draft_del = work_report.get("drafts_deleted") or 0
    draft_pushed = work_report.get("drafts_uploaded") or 0
    if proj_up: items.append(f"{proj_up} project{'s' if proj_up != 1 else ''} updated")
    if proj_del: items.append(f"{proj_del} project{'s' if proj_del != 1 else ''} deleted")
    if proj_pushed: items.append(f"{proj_pushed} project{'s' if proj_pushed != 1 else ''} uploaded")
    if draft_up: items.append(f"{draft_up} draft{'s' if draft_up != 1 else ''} updated")
    if draft_del: items.append(f"{draft_del} draft{'s' if draft_del != 1 else ''} deleted")
    if draft_pushed: items.append(f"{draft_pushed} draft{'s' if draft_pushed != 1 else ''} uploaded")

    if queue_report.get("proposals_succeeded"):
        n = queue_report["proposals_succeeded"]
        items.append(f"{n} queued change{'s' if n != 1 else ''} sent")
    if queue_report.get("exports_succeeded"):
        n = queue_report["exports_succeeded"]
        items.append(f"{n} export{'s' if n != 1 else ''} uploaded")

    if update_report and update_report.get("queued"):
        items.append(f"app update v{update_report['queued']} downloaded")

    if not items:
        return
    _last_sync_changes = {
        "summary": " · ".join(items),
        "items": items,
        "expires_at": _now_unix() + _SYNC_CHANGES_DISPLAY_SECONDS,
    }
    global _visible_hold_until
    _visible_hold_until = _now_unix() + _VISIBLE_HOLD_AFTER_TRANSFER_SECONDS


def _bump_data_version() -> None:
    global _data_version
    _data_version += 1


def run_sync_now(active_paths: AppPaths, *, quiet: bool = False) -> dict:
    """Run a single sync cycle synchronously and return a small report.

    Called by /api/cloud/sync from the modal AND by the periodic loop.
    Serialized through ``_sync_lock`` so two concurrent callers don't
    race on the in-progress flag.

    ``quiet`` is True for the periodic 60s background loop — the UI
    hides the cloud-chip spinner during quiet syncs because most of them
    are pure "check, nothing to do" passes. The user only sees the
    spinner when they explicitly clicked Force Sync Now (non-quiet) OR
    when a quiet sync surfaces a change list (rendered briefly in the
    modal so they can see what landed).
    """
    global _sync_in_progress, _sync_quiet, _last_folder_retry_at
    logger = logging.getLogger(__name__)
    report: dict = {"ok": True}
    with _sync_lock:
        _sync_in_progress = True
        _sync_quiet = quiet
        try:
            # Sign-in step is included so "Force Sync Now" can also recover
            # an app that lost its cached token between launches.
            from .adapters.wiring import ensure_signed_in_for_cloud
            signed_in = ensure_signed_in_for_cloud(interactive=not quiet)
            if not signed_in:
                return {
                    "ok": False,
                    "error": "Cloud sign-in is required before syncing.",
                }

            # Check/download the app update before the larger settings/work
            # reconciliation.  A throttled SharePoint collection must not
            # leave an available installer waiting indefinitely behind it.
            update_changed = False
            update_report: dict = {}
            try:
                from .adapters.wiring import get_active_bundle
                from .services.update_check_service import download_pending_update_if_any
                from ..config.store import load_config
                _settings = load_config("app_settings.json", active_paths) or {}
                _dismissed = list(_settings.get("dismissed_update_versions", []) or [])
                update_report = download_pending_update_if_any(
                    get_active_bundle().storage,
                    active_paths,
                    dismissed_versions=_dismissed,
                )
                report["update"] = update_report
                update_changed = bool(update_report.get("queued"))
            except Exception:
                logger.exception("Sync: background update check failed")

            agency_profiles_before = _qb_agency_profile_fingerprints(active_paths)
            settings_report = sync_shared_settings_at_startup(active_paths)
            settings_changed = bool(settings_report and settings_report.updated)
            report["settings"] = (
                {
                    "updated": settings_report.updated,
                    "unchanged_count": len(settings_report.unchanged),
                    "failed_count": len(settings_report.failed),
                }
                if settings_report
                else None
            )

            agency_profiles_after = _qb_agency_profile_fingerprints(active_paths)
            sales_rep_service.warmup_cache(active_paths, force=True)

            # Only unlinked new agencies may create/link QBO Customers without
            # review. Linked profile edits must never be replayed from cloud.
            if settings_report:
                changed_agency_ids = _changed_qb_agency_ids(
                    settings_report.updated,
                    agency_profiles_before,
                    agency_profiles_after,
                )
                if changed_agency_ids:
                    from .services import qb_sync_service
                    qb_sync_service.request_agency_sync(changed_agency_ids)

            from .services.shared_work_service import sync_work_data
            # Project records make the overview usable immediately.  Drafts
            # are hydrated only when their build is opened; downloading every
            # historical draft here can trigger SharePoint throttling and make
            # the desktop shell appear unresponsive.
            work_report = sync_work_data(active_paths, include_drafts=False)
            report["work"] = work_report

            work_changed = bool(
                work_report.get("projects_updated") or work_report.get("projects_deleted")
                or work_report.get("projects_uploaded")
                or work_report.get("drafts_updated") or work_report.get("drafts_deleted")
                or work_report.get("drafts_uploaded")
            )

            # Drain any cloud writes that failed at save time. The
            # proposal and export paths enqueue failures here; drain
            # retries them now that we know cloud is reachable (we just
            # finished a sync). Bumps data_version when something landed
            # so the UI knows to refresh.
            from .services.outbound_queue import drain_queue
            queue_report = drain_queue(active_paths)
            report["queue"] = queue_report
            queue_changed = bool(
                queue_report.get("proposals_succeeded")
                or queue_report.get("exports_succeeded")
            )

            # Folder lifecycle provisioning is a separate, earlier cutover
            # gate from publishing PDFs. It creates only known agency/year/
            # build/photo folders and remains inert until its explicit flags
            # are enabled.
            from .services.vehicle_folder_provisioning_service import retry_folder_provisioning
            folder_retry_at = time.monotonic()
            if (not quiet or not _last_folder_retry_at
                    or folder_retry_at - _last_folder_retry_at >= _FOLDER_RETRY_INTERVAL_SECONDS):
                folder_report = retry_folder_provisioning(active_paths)
                _last_folder_retry_at = time.monotonic()
            else:
                folder_report = {"skipped": "periodic_retry_interval"}
            report["vehicle_folder_provisioning"] = folder_report
            folder_attempted = int(folder_report.get("agencies", 0)) + int(folder_report.get("projects", 0))
            folder_changed = folder_attempted > int(folder_report.get("failed", 0))

            # Finalized Shop packages have their own durable state because
            # their PDF/reference item IDs must be replaced or withdrawn
            # exactly. This remains a no-op unless Shop publication has been
            # explicitly enabled in cloud configuration.
            from .services.shop_publication_service import retry_pending_shop_publications
            shop_report = retry_pending_shop_publications(active_paths)
            report["shop_publication"] = shop_report
            shop_changed = bool(shop_report.get("succeeded"))

            from .services.company_vehicle_folder_service import retry_pending_company_vehicle_pdfs
            company_vehicle_report = retry_pending_company_vehicle_pdfs(active_paths)
            report["company_vehicle_pdfs"] = company_vehicle_report
            company_vehicle_changed = bool(company_vehicle_report.get("succeeded"))

            # Completed-build media is captured in Shop Documents and mirrored
            # additively into the matching Company vehicle folder. Automatic
            # sweeps are internally throttled; a foreground Force Sync runs one
            # immediately.
            from .services.completed_photo_mirror_service import schedule_completed_photo_mirror
            completed_photo_report = schedule_completed_photo_mirror(
                active_paths, force=not quiet,
            )
            report["completed_photo_mirror"] = completed_photo_report

            # Sweep processed entries out of /PendingChanges/ so it doesn't
            # accumulate forever. The pickup workflow reads from there but
            # doesn't delete; everything older than 12h is either applied
            # or stuck and safe to drop.
            try:
                from .services.shared_work_service import cleanup_processed_proposals
                pending_cleanup = cleanup_processed_proposals()
                report["pending_cleanup"] = pending_cleanup
            except Exception:
                logger.exception("PendingChanges cleanup failed")

            if (settings_changed or work_changed or queue_changed or folder_changed or shop_changed
                    or company_vehicle_changed or update_changed):
                _bump_data_version()
                _record_change_summary(work_report, settings_report, queue_report,
                                       update_report if update_changed else None)
        except Exception:
            # Do not surface or log raw third-party exception text here: some
            # providers embed redirect URLs or other transient credentials in
            # their diagnostic messages.
            logger.warning("Sync cycle failed; it will retry on the next pass")
            report = {"ok": False, "error": "Cloud sync could not be completed. Please try again."}
        finally:
            _sync_in_progress = False
            _sync_quiet = False
    return report


def _periodic_sync_loop(active_paths: AppPaths) -> None:
    """Background loop that re-syncs shared settings + work data on a timer.

    First iteration fires immediately (without sleeping) so the cloud
    bootstrap runs off the main thread: the HTTP server is already up
    while sign-in + initial sync proceed in parallel. Subsequent
    iterations sleep first.

    Runs forever as a daemon thread; the process exits when the main
    thread does. Each iteration is wrapped so a sync exception doesn't
    kill the loop — the next tick gets a fresh attempt.
    """
    import time

    logger = logging.getLogger(__name__)
    first = True
    while True:
        is_first = first
        if not first:
            time.sleep(_PERIODIC_SYNC_INTERVAL_SECONDS)
        first = False
        try:
            run_sync_now(active_paths, quiet=True)
            if is_first:
                from .services.used_vehicle_service import migrate_legacy_projects

                migration = migrate_legacy_projects(active_paths)
                if migration["vehicles"]:
                    logger.info(
                        "Migrated %d existing vehicles across %d projects",
                        migration["vehicles"], migration["projects"],
                    )
        except Exception:
            logger.exception("Periodic sync iteration failed; will retry in %ds",
                             _PERIODIC_SYNC_INTERVAL_SECONDS)
        finally:
            if is_first:
                # QBO Customer import writes the same local agency collection.
                # Let the first SharePoint reconciliation finish before the QBO
                # worker begins so the two startup sources cannot race.
                _initial_cloud_sync_complete.set()


def main(paths: AppPaths | None = None):
    update_startup_status("Preparing your workspace...")
    if paths is None:
        _setup_logging(AppPaths().workspace_dir)
    active_paths = paths or ensure_workspace()
    if paths is not None:
        _setup_logging(active_paths.workspace_dir)

    # If a user clicks the shortcut again while Windows is replacing the old
    # version, explain the delay instead of falling through to a port error or
    # starting another installer.  The completed version is allowed through
    # even if Inno Setup's parent process has not quite exited yet.
    try:
        import sys as _sys
        from .services.update_check_service import (
            consume_queued_installer,
            get_active_update,
            show_update_in_progress_notice,
        )
        active_update = get_active_update(active_paths)
        if active_update:
            close_startup_splash()
            show_update_in_progress_notice(active_update)
            return

        # Boot-time fallback: a queued installer normally runs when the user
        # closes the desktop window.  If that did not happen (crash, power
        # loss, or an older release), launch it now and exit.  Inno Setup
        # displays progress and relaunches the new version when complete.
        manual_updater_test = os.environ.get("DTM_UPDATER_TEST_MANUAL_ONLY") == "1"
        if not manual_updater_test and consume_queued_installer(active_paths):
            logging.getLogger(__name__).info(
                "Queued installer launched; exiting so it can replace this version"
            )
            _sys.exit(0)
    except SystemExit:
        raise
    except Exception:
        logging.getLogger(__name__).exception(
            "Boot-time queued-installer check failed; continuing normal startup"
        )

    Handler.paths = active_paths
    update_startup_status("Loading local data...")

    from .services.upload_service import (
        acknowledge_completed_uploads,
        has_active_uploads,
        shutdown_upload_manager,
        start_upload_manager,
    )
    # Warm per-record collection caches at startup so the one-shot legacy
    # migration (Phase 1) fires immediately on launch rather than on first
    # user interaction with the agency/sales-rep services.
    agency_service.warmup_cache(active_paths)
    sales_rep_service.warmup_cache(active_paths)

    # Cloud bootstrap (sign-in + initial sync) runs in the periodic sync
    # thread's first iteration, NOT on the main thread. This keeps the
    # HTTP server snappy — the UI loads immediately and the cloud
    # indicator chip lights up as soon as the first sync completes. The
    # loop then ticks every 60s to pull teammates' changes. Periodic
    # sync is no-op outside cloud mode (early returns inside the helpers).
    threading.Thread(
        target=_periodic_sync_loop,
        args=(active_paths,),
        daemon=True,
        name="periodic-sync",
    ).start()

    # QuickBooks: pull + reconcile linked parts at startup and every 30 min.
    # No-op until the owner has connected a company (guarded inside).
    try:
        from .services import qb_sync_service
        qb_sync_service.start_background_sync(
            active_paths,
            startup_ready=_initial_cloud_sync_complete,
            on_data_change=_bump_data_version,
        )
        from .services import qb_acceptance_service
        qb_acceptance_service.start_background_refresh(
            active_paths, startup_ready=_initial_cloud_sync_complete,
            on_data_change=_bump_data_version,
        )
    except Exception:
        logging.getLogger(__name__).warning("QuickBooks background sync did not start")

    if _port_is_busy(PORT):
        raise SystemExit(
            f"Port {PORT} is already in use. Close the other app instance and try again."
        )

    update_startup_status("Starting DTM services...")
    server = create_http_server(active_paths)
    # A completion badge is session-level information. Jobs remain in the
    # manager history, but a badge from a previous app run should not linger.
    acknowledge_completed_uploads(active_paths)
    start_upload_manager(active_paths)
    url = _desktop_ui_url()
    print(f"DTM Vehicle Builder GUI -> {url}")
    print(f"Workspace -> {active_paths.workspace_dir}")

    try:
        import webview

        class _DesktopUploadApi:
            def __init__(self):
                self.window = None
                self.allow_close = threading.Event()
                self.update_started = threading.Event()
                self._update_lock = threading.Lock()
                self._exit_watchdog = None

            def _arm_update_exit_watchdog(self):
                """Guarantee the old packaged process releases its executable."""
                if self._exit_watchdog is not None:
                    return

                def _force_exit():
                    logging.getLogger(__name__).warning(
                        "Update shutdown exceeded 2.5 seconds; forcing old process exit"
                    )
                    os._exit(0)

                self._exit_watchdog = threading.Timer(2.5, _force_exit)
                self._exit_watchdog.daemon = True
                self._exit_watchdog.start()

            def _start_update(self, *, visible: bool = True):
                """Start a queued update once, without bypassing shutdown guards."""
                with self._update_lock:
                    if self.update_started.is_set():
                        return {"ok": True, "already_started": True}
                    if has_active_uploads(active_paths):
                        return {
                            "ok": False,
                            "error": (
                                "Uploads are still in progress. Wait for them to finish "
                                "before installing the update."
                            ),
                        }
                    from .services.update_check_service import install_now

                    result = install_now(active_paths, visible=visible)
                    if result.get("ok"):
                        self.update_started.set()
                        self.allow_close.set()
                        self._arm_update_exit_watchdog()
                    return result

            def install_update(self):
                """Called by the update banner's explicit Restart & Install action."""
                result = self._start_update()
                if result.get("ok") and self.window is not None:
                    # Destroy synchronously. On Windows this marshals the close
                    # onto the WinForms UI thread; delaying it on a Timer proved
                    # unreliable and left the updater waiting on this process.
                    self.window.destroy()
                return result

            def close_anyway(self):
                self.allow_close.set()
                shutdown_upload_manager(active_paths)
                acknowledge_completed_uploads(active_paths)
                if self.window is not None:
                    self.window.destroy()
                return True

            def save_pricing_export(self, artifact_id):
                """Save a Pricing Center artifact through the native file dialog.

                WebKit treats the local attachment route as a page navigation and
                reports "Load failed".  Keeping the transfer inside the desktop
                bridge avoids navigating the app window away from the converter.
                """
                if self.window is None:
                    return {"ok": False, "error": "The save window is not ready."}
                try:
                    from .services.pricing_center_service import get_artifact

                    content, _mime, filename = get_artifact(active_paths, str(artifact_id or ""))
                    downloads = Path.home() / "Downloads"
                    selection = self.window.create_file_dialog(
                        webview.SAVE_DIALOG,
                        directory=str(downloads if downloads.is_dir() else Path.home()),
                        save_filename=filename,
                    )
                    if not selection:
                        return {"ok": True, "cancelled": True}
                    selected_path = selection[0] if isinstance(selection, (list, tuple)) else selection
                    destination = Path(selected_path)
                    destination.write_bytes(content)
                    return {"ok": True, "cancelled": False, "path": str(destination)}
                except Exception as exc:
                    logging.getLogger(__name__).warning(
                        "Pricing export save failed: %s", type(exc).__name__
                    )
                    return {"ok": False, "error": "The export file could not be saved."}

            def save_temporary_tag_pdf(self, batch_id):
                """Save a generated yard-tag PDF without navigating the app window."""
                if self.window is None:
                    return {"ok": False, "error": "The save window is not ready."}
                try:
                    from .services.temporary_tag_service import download_batch_pdf

                    content, _mime, filename = download_batch_pdf(
                        str(batch_id or ""), active_paths,
                    )
                    downloads = Path.home() / "Downloads"
                    selection = self.window.create_file_dialog(
                        webview.SAVE_DIALOG,
                        directory=str(downloads if downloads.is_dir() else Path.home()),
                        save_filename=filename,
                    )
                    if not selection:
                        return {"ok": True, "cancelled": True}
                    selected_path = selection[0] if isinstance(selection, (list, tuple)) else selection
                    Path(selected_path).write_bytes(content)
                    return {"ok": True, "cancelled": False, "path": str(selected_path)}
                except Exception as exc:
                    logging.getLogger(__name__).warning(
                        "Temporary tag PDF save failed: %s", type(exc).__name__
                    )
                    return {"ok": False, "error": "The yard-tag PDF could not be saved."}

        desktop_api = _DesktopUploadApi()
        update_routes.set_desktop_install_handler(desktop_api.install_update)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _wait_for_server_ready(PORT)
        update_startup_status("Opening DTM Vehicle Builder...")
        window = webview.create_window(
            "DTM Vehicle Builder", url, width=1280, height=800, min_size=(900, 600),
            js_api=desktop_api,
            # When a normal shortcut launch owns the borderless splash, keep
            # pywebview's empty native form hidden until the page is ready.
            # Installer relaunches bypass the splash and retain normal startup.
            hidden=startup_splash_active(),
        )
        desktop_api.window = window

        def _finish_startup_splash():
            close_startup_splash(window)

        # loaded fires after the page and pywebview's native JS bridge are
        # ready, rather than merely when an empty native window exists.
        window.events.loaded += _finish_startup_splash

        def _guard_active_uploads():
            if desktop_api.allow_close.is_set():
                return True
            if not has_active_uploads(active_paths):
                # Windows updates install on a normal close, so users can keep
                # working through several releases and apply only the newest
                # queued version at the end of their session.
                if _sys.platform.startswith("win"):
                    from .services.update_check_service import get_pending_update_info

                    if get_pending_update_info(active_paths):
                        result = desktop_api._start_update(visible=False)
                        if not result.get("ok"):
                            logging.getLogger(__name__).error(
                                "Could not start queued update during close: %s",
                                result.get("error", "unknown error"),
                            )
                return True
            try:
                window.run_js(
                    "window.DTMUploads && window.DTMUploads.requestCloseFromNative()"
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "Could not show the active-upload close warning"
                )
            return False

        window.events.closing += _guard_active_uploads
        try:
            webview.start()
        finally:
            update_routes.set_desktop_install_handler(None)
            from .services.photo_gallery_service import shutdown_photo_gallery_workers

            shutdown_upload_manager(active_paths)
            acknowledge_completed_uploads(active_paths)
            shutdown_photo_gallery_workers()
            server.shutdown()
            server.server_close()
    except ImportError:
        close_startup_splash()
        print("Press Ctrl-C to quit.\n")
        threading.Thread(
            target=lambda: (time.sleep(0.4), webbrowser.open(url)), daemon=True
        ).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped.")
        finally:
            from .services.photo_gallery_service import shutdown_photo_gallery_workers

            shutdown_upload_manager(active_paths)
            acknowledge_completed_uploads(active_paths)
            shutdown_photo_gallery_workers()
            server.server_close()
