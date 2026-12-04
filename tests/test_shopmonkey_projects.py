from __future__ import annotations

from pathlib import Path

from dtm_buildsheet.app.adapters.shopmonkey.api_client import ShopmonkeyApiClient
from dtm_buildsheet.app.services import (
    shopmonkey_project_service,
    shopmonkey_service,
    shopmonkey_snapshot_service,
    temporary_tag_service,
    vehicle_sale_service,
)
from dtm_buildsheet.app.services.request_access_service import required_capabilities
from dtm_buildsheet.domain.operations_policy import Capability
from dtm_buildsheet.inputs.project_drafts import load_draft
from dtm_buildsheet.paths import AppPaths


class _ProjectsClient:
    def list_orders(self):
        return [{
            "id": "order-1",
            "number": "1007",
            "publicId": "public-1007",
            "status": "RepairOrder",
            "authorized": True,
            "customerId": "customer-1",
            "vehicleId": "vehicle-1",
            "workflowStatusId": "workflow-1",
            "workflowStatusPosition": 3002,
            "workflowStatusDate": "2026-11-03T12:00:00Z",
            "labels": {"order-tag": True, "at-dtm-tag": True},
            "orderCreatedDate": "2026-11-01T12:00:00Z",
            "updatedDate": "2026-11-03T12:00:00Z",
        }]

    def search_customers(self):
        return [{
            "id": "customer-1",
            "companyName": "Example Police Department",
            "labels": ["customer-tag"],
        }]

    def list_vehicles(self):
        return [{
            "id": "vehicle-1",
            "year": "2026",
            "make": "Ford",
            "model": "Police Interceptor Utility",
            "unit": "12",
            "vin": "1FM5K8AC0TGA12345",
            "color": "Black",
            "labels": {"primary": {"id": "vehicle-tag"}},
        }]

    def list_labels(self):
        return [
            {"id": "order-tag", "name": "Axon", "color": "blue"},
            {"id": "at-dtm-tag", "name": "Vehicle at DTM", "color": "green"},
            {"id": "customer-tag", "name": "Municipal"},
            {"id": "vehicle-tag", "name": "K-9"},
        ]

    def list_workflow_statuses(self):
        return [{"id": "workflow-1", "name": "Parts Ordered", "position": 3}]


class _LinkedProjectsClient(_ProjectsClient):
    def list_orders(self):
        return [
            *_ProjectsClient.list_orders(self),
            {
                "id": "strip-order-1",
                "number": "2008",
                "publicId": "public-2008",
                "status": "Estimate",
                "customerId": "customer-1",
                "vehicleId": "vehicle-2",
                "workflowStatusId": "workflow-1",
                "labels": {"strip-tag": True},
                "orderCreatedDate": "2026-11-02T12:00:00Z",
                "updatedDate": "2026-11-04T12:00:00Z",
            },
        ]

    def list_vehicles(self):
        return [
            *_ProjectsClient.list_vehicles(self),
            {
                "id": "vehicle-2",
                "year": "2020",
                "make": "Ford",
                "model": "Police Interceptor Utility",
                "unit": "OLD-12",
                "vin": "1FM5K8AB0LGA54321",
                "color": "White",
                "labels": {},
            },
        ]

    def list_labels(self):
        return [
            *_ProjectsClient.list_labels(self),
            {"id": "strip-tag", "name": "Strip", "color": "orange"},
        ]


class _DeliveredProjectsClient(_ProjectsClient):
    def list_workflow_statuses(self):
        return [{"id": "workflow-1", "name": "Delivered", "position": 7}]


class _VehicleAtDtmProjectsClient(_ProjectsClient):
    def list_orders(self):
        return [{
            **_ProjectsClient.list_orders(self)[0],
            "labels": {"order-tag": True},
        }]

    def list_vehicles(self):
        return [
            {
                **_ProjectsClient.list_vehicles(self)[0],
                "labels": {"at-dtm-vehicle-tag": True},
            },
            {
                "id": "vehicle-2",
                "year": "2026",
                "make": "Chevrolet",
                "model": "Tahoe",
                "vin": "1GNS6UED9TR385608",
                "currentOwnerName": "Example Sheriff's Office",
                "labels": {"at-dtm-vehicle-tag": True},
            },
        ]

    def list_labels(self):
        return [
            *_ProjectsClient.list_labels(self),
            {"id": "at-dtm-vehicle-tag", "name": "at DTM", "color": "green"},
        ]


def _paths(tmp_path):
    return AppPaths(
        workspace_dir=tmp_path,
        workspace_config_dir=tmp_path / "config",
        workspace_drafts_dir=tmp_path / "drafts",
        workspace_presets_dir=tmp_path / "presets",
        workspace_projects_dir=tmp_path / "legacy-projects",
        workspace_output_dir=tmp_path / "output",
    )


def test_list_projects_groups_orders_and_surfaces_all_tag_scopes(monkeypatch, tmp_path):
    monkeypatch.setattr(shopmonkey_service, "_client", lambda: _ProjectsClient())
    paths = _paths(tmp_path)

    result = shopmonkey_project_service.list_projects(paths)

    assert result["ok"] is True
    assert result["source"] == "shopmonkey"
    assert result["summary"] == {"customers": 1, "orders": 1, "archived": 0, "builds": 0}
    order = result["customers"][0]["orders"][0]
    assert order["workflow"] == "Parts Ordered"
    assert order["workflow_position"] == 3002
    assert [tag["name"] for tag in order["tags"]] == ["Axon", "Vehicle at DTM"]
    assert order["tags"][0]["color"] == "blue"
    assert [tag["name"] for tag in order["customer"]["tags"]] == ["Municipal"]
    assert [tag["name"] for tag in order["vehicle"]["tags"]] == ["K-9"]
    assert order["vehicle_at_dtm"] is True
    assert order["delivered"] is False
    assert order["yard_tag_printed"] is False
    snapshot = shopmonkey_snapshot_service.read_snapshot(paths, "projects")
    assert snapshot["cached"] is True
    assert snapshot["value"]["summary"] == result["summary"]


def test_open_build_attaches_minimal_workspace_and_reuses_current_editor_draft(
    monkeypatch, tmp_path,
):
    monkeypatch.setattr(shopmonkey_service, "_client", lambda: _ProjectsClient())
    paths = _paths(tmp_path)

    created = shopmonkey_project_service.open_build(
        "order-1",
        {"layout_id": "PIU", "build_type": "Patrol", "preset_id": "blank_custom"},
        paths,
    )
    reopened = shopmonkey_project_service.open_build("order-1", {}, paths)

    assert created["ok"] is True
    assert reopened["draft_id"] == created["draft_id"]
    assert created["project"]["source_system"] == "shopmonkey"
    assert created["project"]["shopmonkey_order_id"] == "order-1"
    assert created["project"]["shopmonkey_order_status"] == "RepairOrder"
    assert created["project"]["shopmonkey_workflow"] == "Parts Ordered"
    assert created["project"]["shopmonkey_authorized"] is True
    assert created["unit"]["vehicle_model"] == "PIU"
    draft = load_draft(created["draft_id"], paths.workspace_drafts_dir)
    assert draft.vehicle_info["ShopmonkeyOrderID"] == "order-1"
    assert draft.vehicle_info["ShopmonkeyTags"] == {
        "order": ["Axon", "Vehicle at DTM"],
        "customer": ["Municipal"], "vehicle": ["K-9"],
    }


def test_temporary_tag_candidates_use_shopmonkey_order_not_legacy_projects(
    monkeypatch, tmp_path,
):
    monkeypatch.setattr(shopmonkey_service, "_client", lambda: _ProjectsClient())
    paths = _paths(tmp_path)

    result = temporary_tag_service.list_vehicle_candidates(paths)

    assert result["ok"] is True
    assert len(result["records"]) == 1
    candidate = result["records"][0]
    assert candidate["source_type"] == "shopmonkey_vehicle"
    assert candidate["source_id"] == "vehicle-1"
    assert candidate["source_ids"] == ["order-1"]
    assert candidate["agency"] == "Example Police Department"
    assert candidate["customer_id"] == "customer-1"
    assert candidate["quote_number"] == "1007"
    assert candidate["order_label"] == "RO-1007"
    assert candidate["vin"] == "1FM5K8AC0TGA12345"
    assert candidate["vehicle_at_dtm"] is True
    assert candidate["yard_tag_printed"] is False
    snapshot = shopmonkey_snapshot_service.read_snapshot(paths, "yard-tag-candidates")
    assert snapshot["cached"] is True
    assert snapshot["value"][0]["vin"] == candidate["vin"]

    temporary_tag_service._record_printed_vins(  # noqa: SLF001
        {
            "batch_id": "02445725-4c02-4e20-879f-1333d51b6492",
            "items": [{"vin": "1FM5K8AC0TGA12345"}],
        },
        paths,
        printer_name="Yard Printer",
    )
    printed = temporary_tag_service.list_vehicle_candidates(paths)["records"][0]
    assert printed["yard_tag_printed"] is False
    assert printed["yard_tag_tagged"] is False
    assert printed["yard_tag_printed_confirmed"] is True
    assert printed["yard_tag_last_printed_at"]


def test_vehicle_at_dtm_tag_marks_ordered_and_orderless_vehicles_in_yard(
    monkeypatch, tmp_path,
):
    monkeypatch.setattr(shopmonkey_service, "_client", lambda: _VehicleAtDtmProjectsClient())

    projects = shopmonkey_project_service.list_projects(_paths(tmp_path))
    candidates = temporary_tag_service.list_vehicle_candidates(_paths(tmp_path))["records"]

    order = projects["customers"][0]["orders"][0]
    assert [tag["name"] for tag in order["tags"]] == ["Axon"]
    assert [tag["name"] for tag in order["vehicle"]["tags"]] == ["at DTM"]
    assert order["vehicle_at_dtm"] is True
    assert {record["vin"]: record["vehicle_at_dtm"] for record in candidates} == {
        "1FM5K8AC0TGA12345": True,
        "1GNS6UED9TR385608": True,
    }


def test_delivered_workflow_and_transition_date_are_available_to_yard_tags(
    monkeypatch, tmp_path,
):
    monkeypatch.setattr(shopmonkey_service, "_client", lambda: _DeliveredProjectsClient())

    candidate = temporary_tag_service.list_vehicle_candidates(_paths(tmp_path))["records"][0]

    assert candidate["delivered"] is True
    assert candidate["delivered_at"] == "2026-11-03T12:00:00Z"


def test_shopmonkey_project_routes_use_project_permissions():
    assert required_capabilities("GET", "/api/shopmonkey/projects") == frozenset({
        Capability.PROJECTS_VIEW,
    })
    assert required_capabilities(
        "GET", "/api/shopmonkey/projects/snapshot"
    ) == frozenset({Capability.PROJECTS_VIEW})
    assert required_capabilities(
        "POST", "/api/shopmonkey/projects/order-1/build"
    ) == frozenset({Capability.PROJECTS_EDIT})
    assert required_capabilities(
        "POST", "/api/shopmonkey/projects/order-1/generate"
    ) == frozenset({Capability.PROJECTS_EDIT})
    assert required_capabilities(
        "POST", "/api/shopmonkey/projects/order-1/vehicle-sale"
    ) == frozenset({Capability.PROJECTS_EDIT})
    assert required_capabilities(
        "POST", "/api/shopmonkey/projects/order-1/strip-link"
    ) == frozenset({Capability.PROJECTS_EDIT})


def test_generate_build_keeps_output_attached_to_order(monkeypatch, tmp_path):
    monkeypatch.setattr(shopmonkey_service, "_client", lambda: _ProjectsClient())
    paths = _paths(tmp_path)
    shopmonkey_project_service.open_build(
        "order-1", {"layout_id": "PIU", "build_type": "Patrol"}, paths,
    )

    class CorrectedVinClient(_ProjectsClient):
        def list_vehicles(self):
            return [
                {**vehicle, "vin": "1FM5K8AB3SGC43483"}
                for vehicle in super().list_vehicles()
            ]

    monkeypatch.setattr(shopmonkey_service, "_client", lambda: CorrectedVinClient())
    rendered = {}

    def fake_generate(body, active_paths):
        draft = load_draft(body["draft_id"], active_paths.workspace_drafts_dir)
        rendered["vin"] = draft.vehicle_info["NewVehicle"]["VIN"]
        return {"ok": True, "output_path": "/tmp/build-sheet.pptx"}

    monkeypatch.setattr(
        shopmonkey_project_service,
        "handle_generate_from_draft",
        fake_generate,
    )

    generated = shopmonkey_project_service.generate_build("order-1", paths)
    projects = shopmonkey_project_service.list_projects(paths)

    assert generated["ok"] is True
    assert generated["attached"] is True
    assert rendered["vin"] == "1FM5K8AB3SGC43483"
    assert projects["customers"][0]["orders"][0]["build"]["generated"] is True


def test_strip_order_link_is_builder_owned_and_surfaces_on_shopmonkey_order(monkeypatch, tmp_path):
    monkeypatch.setattr(shopmonkey_service, "_client", lambda: _LinkedProjectsClient())
    paths = _paths(tmp_path)

    linked = shopmonkey_project_service.link_strip_order("order-1", "strip-order-1", paths)
    projects = shopmonkey_project_service.list_projects(paths)
    order = next(
        item for customer in projects["customers"] for item in customer["orders"]
        if item["id"] == "order-1"
    )

    assert linked["ok"] is True
    assert linked["strip_link"]["order_id"] == "strip-order-1"
    assert order["strip_link"]["order_number"] == "2008"
    assert (tmp_path / "shopmonkey_order_links.json").is_file()


def test_purchase_sale_record_uses_exact_shopmonkey_vin(monkeypatch, tmp_path):
    monkeypatch.setattr(shopmonkey_service, "_client", lambda: _ProjectsClient())
    paths = _paths(tmp_path)

    first = shopmonkey_project_service.vehicle_sale_record("order-1", paths)["record"]
    second = shopmonkey_project_service.vehicle_sale_record("order-1", paths)["record"]

    assert first["record_id"] == second["record_id"]
    assert first["vin"] == "1FM5K8AC0TGA12345"
    assert first["vehicle_unit_number"] == "12"
    assert first["vehicle_make"] == "Ford"


def test_order_client_uses_bounded_pagination(monkeypatch):
    client = ShopmonkeyApiClient(api_key="secret")
    calls = []

    def fake_request(method, path, *, operation, params=None, body=None):
        calls.append((method, path, operation, params, body))
        skip = params["skip"]
        return {
            "data": [{"id": f"order-{skip}"}],
            "meta": {"hasMore": skip == 0, "total": 2},
        }

    monkeypatch.setattr(client, "_request", fake_request)

    assert [row["id"] for row in client.list_orders()] == ["order-0", "order-1"]
    assert calls[0][0:3] == ("GET", "/order", "order_list")
    assert calls[1][3]["skip"] == 1


def test_vehicle_collection_unions_unstable_pagination_passes(monkeypatch):
    client = ShopmonkeyApiClient(api_key="secret")
    calls = []
    pass_number = 0

    def fake_request(method, path, *, operation, params=None, body=None):
        nonlocal pass_number
        calls.append((method, path, operation, params, body))
        if params["skip"] == 0:
            pass_number += 1
            return {
                "data": [{"id": "vehicle-1"}, {"id": "vehicle-2"}],
                "meta": {"hasMore": True, "total": 3},
            }
        last = "vehicle-2" if pass_number == 1 else "vehicle-3"
        return {"data": [{"id": last}], "meta": {"hasMore": False, "total": 3}}

    monkeypatch.setattr(client, "_request", fake_request)

    assert [row["id"] for row in client.list_vehicles()] == [
        "vehicle-1", "vehicle-2", "vehicle-3",
    ]
    assert len(calls) == 4


def test_vehicle_order_client_uses_stable_relationship_route(monkeypatch):
    client = ShopmonkeyApiClient(api_key="secret")
    calls = []

    def fake_request(method, path, *, operation, params=None, body=None):
        calls.append((method, path, operation, params, body))
        return {
            "data": [{"id": "order-4089", "number": "4089"}],
            "meta": {"hasMore": False, "total": 1},
        }

    monkeypatch.setattr(client, "_request", fake_request)

    assert [row["number"] for row in client.list_vehicle_orders("vehicle/4089")] == ["4089"]
    assert calls == [(
        "GET", "/vehicle/vehicle%2F4089/order", "vehicle_order_list",
        {"limit": 100, "skip": 0}, None,
    )]


def test_catalog_recovers_orders_omitted_by_company_order_pagination(monkeypatch, tmp_path):
    class GapClient(_ProjectsClient):
        def list_orders(self):
            return []

        def list_vehicles(self):
            return [{**row, "orderCount": 1} for row in super().list_vehicles()]

        def list_vehicle_orders(self, vehicle_id):
            assert vehicle_id == "vehicle-1"
            return _ProjectsClient.list_orders(self)

    monkeypatch.setattr(shopmonkey_service, "_client", lambda: GapClient())

    catalog = shopmonkey_project_service._fetch_catalog(_paths(tmp_path))  # noqa: SLF001

    assert catalog["ok"] is True
    assert [(row["number"], row["vehicle"]["vin"]) for row in catalog["orders"]] == [
        ("1007", "1FM5K8AC0TGA12345")
    ]


def test_shopmonkey_projects_ui_is_compact_colored_and_opens_build_setup():
    root = Path(__file__).parents[1] / "src" / "dtm_buildsheet" / "ui"
    script = (root / "js" / "shopmonkey_projects.js").read_text(encoding="utf-8")
    temporary_tags = (root / "js" / "temporary_tags.js").read_text(encoding="utf-8")
    shopmonkey_settings = (root / "js" / "shopmonkey.js").read_text(encoding="utf-8")
    api_script = (root / "js" / "api.js").read_text(encoding="utf-8")
    vehicle_sales = (root / "js" / "vehicle_sales.js").read_text(encoding="utf-8")
    index = (root / "index.html").read_text(encoding="utf-8")
    styles = (root / "styles.css").read_text(encoding="utf-8")
    theme = (root / "theme.css").read_text(encoding="utf-8")

    assert '<details class="sm-customer-group">' in script
    assert '<details class="sm-customer-group" open>' not in script
    assert 'class="sm-customer-group-shell"' in script
    assert 'modal.classList.add("open")' in script
    assert 'if (order.build?.attached) _smpOpenBuild(order);' in script
    assert 'data-sm-order-action="previz"' in script
    assert "Create Pre-Viz Sheet" in script
    assert "Print Yard Tag" in script
    assert "Add Purchase / Sale Info" in script
    assert '<strong>${_smpEsc(order.customer?.name' not in script
    assert ".sm-customer-group{overflow:visible}" in styles
    assert 'id="temporary-tags-date-today"' in index
    assert "Never delete open-batch items" in temporary_tags
    assert "Link to Strip Order" in script
    assert "Print Yard Tags for Select Vehicles" in script
    assert "vehicleYardStatusIcon" in script
    assert 'preserveAspectRatio="xMidYMid meet"' in script
    assert 'mask="url(#${maskId})"' in script
    assert "data-sm-open-build" not in script
    assert 'id="sm-strip-link-modal"' in index
    assert "openTemporaryTagsForShopmonkey" in temporary_tags
    assert "yard_tag_printed" in temporary_tags
    assert 'id="yard-tags-dashboard"' in index
    assert 'id="yard-tags-loading"' in index
    assert 'id="temporary-tags-loading" data-yard-tags-loading' in index
    assert 'id="sm-projects-loading"' in index
    assert 'id="shopmonkey-settings-loading"' in index
    assert 'id="shopmonkey-pricing-loading"' in index
    assert "Create New Tag" in index
    assert "Create Batch" in index
    assert 'id="yard-tags-needed"' in index
    assert 'id="yard-tags-tagged"' in index
    assert 'id="yard-tags-tagged-view"' in index
    assert 'id="yard-tags-delivered-modal"' in index
    assert "_yardTagsDeliveredRecently" in temporary_tags
    assert "record => !record.delivered" in temporary_tags
    assert "if (record.delivered || record.archived) return false;" in temporary_tags
    assert '_yardTagsActiveTab !== "tagged"' in temporary_tags
    assert ">🏷️ Yard Tags<" in index
    assert "SM_openVehicleSale" in vehicle_sales
    assert 'RepairOrder: "RO"' in script
    assert 'class="sm-authorized"' in script
    assert "sm-order-status-line" in script
    assert "sm-order-status-card" in script
    assert 'class="sm-order-vehicle-card${' in script
    assert 'class="sm-order-vehicle-details"' in script
    assert 'class="sm-order-vehicle-vin"' in script
    assert "sm-order-vehicle-card" in styles
    assert "vehicle-yard-status" in styles
    assert ".shopmonkey-data-loading[hidden]{display:none}" in styles
    assert ".shopmonkey-data-loading{display:flex" in styles
    assert ".shopmonkey-data-loading.is-refreshing" in styles
    assert ".shopmonkey-data-loading{position:fixed" not in styles
    assert "_temporaryTagsSetLoading" in temporary_tags
    assert 'ShopmonkeyReadCache?.read("yard-tag-candidates")' in temporary_tags
    assert 'ShopmonkeyReadCache?.write("yard-tag-candidates"' in temporary_tags
    assert 'ShopmonkeyReadCache?.remove("yard-tag-candidates", "projects")' in temporary_tags
    assert "_smpSetLoading" in script
    assert 'ShopmonkeyReadCache?.read("projects")' in script
    assert 'ShopmonkeyReadCache?.write("projects"' in script
    assert 'fetch(path, body !== undefined' in api_script
    assert 'window.ShopmonkeyReadCache = Object.freeze' in api_script
    assert ': {cache:"no-store"}' in api_script
    assert '_setDataLoading("shopmonkey-pricing-loading", true)' in shopmonkey_settings
    assert "button.dataset.shopmonkeyBusy" in shopmonkey_settings
    assert 'data-shopmonkey-busy="true"' in styles
    assert 'html[data-theme="dark"] .vehicle-yard-status.is-arrived' in theme
    assert "sm-workflow-icon" in script
    assert "sm-workflow-icon" in styles
    assert "sm-tag-color-blue" in styles
    assert 'sm-projects-search-field' in styles
    assert 'height:42px' in styles
    assert "sm-projects-search-icon svg" in styles
    assert "selectedTags: new Set()" in script
    assert 'id="sm-projects-tag-filter-options"' in index
    assert "SMProjects_buildHeaderMarkup" in script
    assert 'class="pbe-context-order-block"' in script
    assert 'class="pbe-context-customer-heading"' in script
    assert '"pbe-context-vehicle-card"' in script
    assert '#pbe-header:has(.pbe-context-content)' in styles
    assert 'html[data-theme="dark"] .sm-tag-color-blue' in theme
    assert 'html[data-theme="dark"] .sm-order-status-card' in theme
