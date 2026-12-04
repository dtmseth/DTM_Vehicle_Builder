"""Capability checks for legacy Builder HTTP routes.

Operations routes already enforce their workstream capabilities internally.
This module protects the older project/settings surface at the server boundary
while it is incrementally migrated to route-local authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from ...domain.operations_policy import Capability
from ..adapters import wiring
from .operations_access_service import describe_access_session


@dataclass(frozen=True)
class RequestAccessDecision:
    allowed: bool
    status: int = 200
    error: str = ""


def required_capabilities(method: str, raw_path: str) -> frozenset[Capability]:
    """Return the alternative capabilities that may authorize one request."""

    method = str(method or "GET").upper()
    path = urlparse(str(raw_path or "")).path

    # Sign-in, app updates, and Operations have their own access boundaries.
    if (
        path.startswith("/api/cloud/")
        or path.startswith("/api/update/")
        or path.startswith("/api/ui-preferences")
        or path.startswith("/api/operations/")
        or path == "/api/calendar" or path.startswith("/api/calendar/")
        or path in {"/api/quickbooks/callback", "/api/quickbooks/complete"}
    ):
        return frozenset()

    if path.startswith("/api/quickbooks/"):
        return _quickbooks_capabilities(method, path)

    if path.startswith("/api/shopmonkey/"):
        return _shopmonkey_capabilities(method, path)

    if path.startswith("/api/pricing/"):
        if path.startswith("/api/pricing/download/"):
            return frozenset({Capability.PRICING_VIEW})
        if path == "/api/pricing/api/apply":
            return frozenset({Capability.PRICING_API_APPLY})
        if path.startswith("/api/pricing/rules/"):
            return frozenset({Capability.PRICING_RULES_MANAGE})
        if path.startswith("/api/pricing/presets/"):
            return frozenset({Capability.PRICING_PRESETS_MANAGE})
        if path in {
            "/api/pricing/export", "/api/pricing/export/bulk",
            "/api/pricing/export/mark-imported", "/api/pricing/export/mark-all-imported",
            "/api/pricing/api/plan",
        }:
            return frozenset({Capability.PRICING_EXPORT})
        if method == "POST":
            return frozenset({Capability.PRICING_IMPORT})
        return frozenset({Capability.PRICING_VIEW})

    # Office and Shop users may prepare and print yard tags. Explicitly marking
    # the physical tag mounted writes the Shopmonkey intake inspection status.
    if path.startswith("/api/temporary-tags"):
        if path in {
            "/api/temporary-tags/confirm-tagged",
            "/api/temporary-tags/mark-tagged",
            "/api/temporary-tags/mark-untagged",
        }:
            return frozenset({Capability.PROJECTS_EDIT, Capability.OPERATIONS_SHOP_UPDATE})
        return frozenset({Capability.PROJECTS_VIEW, Capability.OPERATIONS_VIEW})

    # Buyback / sale records contain purchase and buyer information.  Staff
    # and Admin both have projects.edit; Shop deliberately does not.
    if path.startswith("/api/vehicle-sales"):
        return frozenset({Capability.PROJECTS_EDIT})

    if path.startswith("/api/used-vehicles"):
        if method == "GET" or path in {
            "/api/used-vehicles/suggest",
            "/api/used-vehicles/build-suggestions",
        }:
            return frozenset({Capability.PROJECTS_VIEW})
        return frozenset({Capability.PROJECTS_EDIT})

    # Strip documentation is used by office staff and by shop technicians.
    # Either role may create the record and document the physical work.
    if path in {
        "/api/strip-documentation/begin-technician",
        "/api/strip-documentation/save-technician",
    }:
        return frozenset({Capability.COMPLETED_MEDIA_UPLOAD})
    if path in {"/api/strip-documentation/save", "/api/strip-documentation/save-intake"}:
        return frozenset({Capability.PROJECTS_EDIT})
    if path.startswith("/api/strip-documentation"):
        return frozenset({Capability.PROJECTS_EDIT, Capability.COMPLETED_MEDIA_UPLOAD})

    if method == "GET":
        if path == "/api/navigation-settings":
            return frozenset({
                Capability.PROJECTS_VIEW,
                Capability.OPERATIONS_VIEW,
                Capability.PRICING_VIEW,
            })
        if path == "/api/uploads/status":
            return frozenset({Capability.PROJECTS_VIEW})
        if path.startswith("/api/"):
            return frozenset({Capability.PROJECTS_VIEW})
        return frozenset()

    if method == "POST":
        if path == "/api/uploads/acknowledge":
            return frozenset({Capability.PROJECTS_VIEW})
        if path.startswith("/api/uploads/project/"):
            return frozenset({Capability.PROJECT_MEDIA_UPLOAD})
        if path.startswith("/api/uploads/completed/"):
            return frozenset({Capability.COMPLETED_MEDIA_UPLOAD})
        if path in {"/api/build/render-status", "/api/build/show-folder", "/open"}:
            return frozenset({Capability.PROJECTS_VIEW})
        if (
            path in {"/api/validate", "/api/preview/plan", "/api/photo-gallery/cache-prepare"}
            or (path.startswith("/api/photo-gallery/") and path.endswith("/open"))
        ):
            return frozenset({Capability.PROJECTS_VIEW})
        if path.startswith("/api/project/") and (
            path.endswith("/photo-gallery")
            or path.endswith("/references/discover")
            or path.endswith("/references/effective")
            or path.endswith("/references/video-open")
            or path.endswith("/references/video-preview")
            or path.endswith("/references/file-open")
        ):
            return frozenset({Capability.PROJECTS_VIEW})
        if path.startswith("/api/project/") and (
            path.endswith("/lifecycle") or path.endswith("/completion")
        ):
            return frozenset({Capability.PROJECTS_LIFECYCLE_UPDATE})
        if (
            path == "/api/project/save"
            or path.startswith("/api/project/")
            or path.startswith("/api/draft/")
            or path in {"/parse", "/generate", "/api/export/pdf"}
            or path == "/api/layouts/vehicles/create"
            or path.startswith("/api/presets/")
            or path == "/api/presets/save"
            or path in {"/api/agency/save", "/api/agency/default-preferences"}
        ):
            return frozenset({Capability.PROJECTS_EDIT})
        if path in {"/api/app-settings/save", "/api/estimate-charges/save", "/api/sales-rep/save"}:
            return frozenset({Capability.SETTINGS_GENERAL_MANAGE})
        if path.startswith("/api/"):
            return frozenset({Capability.SETTINGS_ADVANCED_MANAGE})
        return frozenset()

    if method == "DELETE":
        if path.startswith("/api/project/") or path.startswith("/api/draft/"):
            return frozenset({Capability.PROJECTS_EDIT})
        if path.startswith("/api/presets/"):
            return frozenset({Capability.PROJECTS_EDIT})
        if path.startswith("/api/agency/") or path.startswith("/api/sales-rep/"):
            return frozenset({Capability.SETTINGS_GENERAL_MANAGE})
        if path.startswith("/api/"):
            return frozenset({Capability.SETTINGS_ADVANCED_MANAGE})
    return frozenset()


def authorize_request(method: str, path: str) -> RequestAccessDecision:
    wanted = required_capabilities(method, path)
    if not wanted:
        return RequestAccessDecision(True)
    try:
        session = describe_access_session(
            bundle=wiring.get_active_bundle(),
            cloud_enabled=wiring._cloud_flag_enabled(),  # noqa: SLF001
        )
    except Exception:
        return RequestAccessDecision(
            False, 503, "Your app permissions could not be checked. Try again."
        )
    if not session.get("authenticated"):
        return RequestAccessDecision(False, 401, "Sign in with Microsoft 365 to use this feature.")
    granted = set(session.get("capabilities") or ())
    if any(capability.value in granted for capability in wanted):
        return RequestAccessDecision(True)
    return RequestAccessDecision(False, 403, "Your assigned app role does not allow this change.")


def _quickbooks_capabilities(method: str, path: str) -> frozenset[Capability]:
    advanced_paths = {
        "/api/quickbooks/settings",
        "/api/quickbooks/link-item",
        "/api/quickbooks/unlink-item",
        "/api/quickbooks/customer-pricing/default",
    }
    if path.startswith("/api/quickbooks/production-preview/") or path in advanced_paths:
        return frozenset({Capability.SETTINGS_ADVANCED_MANAGE})
    if path == "/api/quickbooks/status":
        return frozenset({Capability.PROJECTS_VIEW})
    # Estimate users may connect/disconnect their own keychain-backed QBO
    # session and refresh the read-only caches needed by estimate workflows.
    if method in {"GET", "POST"}:
        return frozenset({Capability.ESTIMATES_MANAGE, Capability.SETTINGS_ADVANCED_MANAGE})
    return frozenset({Capability.SETTINGS_ADVANCED_MANAGE})


def _shopmonkey_capabilities(method: str, path: str) -> frozenset[Capability]:
    """Let DTM staff manage the connection while catalog writes stay admin-only."""
    if path in {"/api/shopmonkey/projects", "/api/shopmonkey/projects/snapshot"}:
        return frozenset({Capability.PROJECTS_VIEW})
    if path.startswith("/api/shopmonkey/projects/") and path.endswith((
        "/build", "/generate", "/vehicle-sale", "/strip-link",
    )):
        return frozenset({Capability.PROJECTS_EDIT})
    if method == "POST" and path in {
        "/api/shopmonkey/pricing/save",
        "/api/shopmonkey/inventory/snapshot",
        "/api/shopmonkey/inventory/estimate-line-breaks",
    }:
        return frozenset({Capability.SETTINGS_ADVANCED_MANAGE})
    if method == "POST" and path in {
        "/api/shopmonkey/connect",
        "/api/shopmonkey/disconnect",
    }:
        return frozenset({
            Capability.SETTINGS_GENERAL_MANAGE,
            Capability.SETTINGS_ADVANCED_MANAGE,
        })
    return frozenset({Capability.SETTINGS_GENERAL_MANAGE})
