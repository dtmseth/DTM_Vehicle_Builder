from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import fitz
import pytest

from dtm_buildsheet.app.services import (
    shopmonkey_project_service,
    temporary_tag_service,
    yard_tag_status_service,
)
from dtm_buildsheet.app.services.request_access_service import required_capabilities
from dtm_buildsheet.domain.operations_policy import Capability
from dtm_buildsheet.paths import AppPaths


def _paths(tmp_path: Path) -> AppPaths:
    root = Path(__file__).parents[1]
    return replace(
        AppPaths(),
        workspace_dir=tmp_path,
        workspace_output_dir=tmp_path / "output",
        workspace_projects_dir=tmp_path / "projects",
        resources_dir=root / "src" / "dtm_buildsheet" / "resources",
    )


class _YardTagCloud:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.modified: dict[str, str] = {}
        self.upload_count = 0

    def ensure_folder(self, _path):
        return {}

    def list_children(self, remote_path):
        prefix = f"{remote_path}/"
        return [
            {
                "name": path.removeprefix(prefix),
                "id": path,
                "lastModifiedDateTime": self.modified[path],
            }
            for path in sorted(self.files)
            if path.startswith(prefix)
        ]

    def upload_file(self, path, data):
        self.upload_count += 1
        modified = f"2026-12-04T12:00:{self.upload_count:02d}Z"
        self.files[path] = data
        self.modified[path] = modified
        return {"id": path, "lastModifiedDateTime": modified}

    def download_item(self, item_id):
        return self.files[item_id]


def test_vehicle_yard_tags_merge_with_shared_cloud_registry(tmp_path, monkeypatch):
    paths = _paths(tmp_path)
    record_id = "02445725-4c02-4e20-879f-1333d51b6492"
    record = {
        "schema_version": 1,
        "tag_record_id": record_id,
        "vehicle_id": "vehicle-1",
        "item": {"vin": "1GNSKDEC0PR765432", "agency": "Lake County Sheriff"},
        "created_at": "2026-12-04T10:00:00+00:00",
        "updated_at": "2026-12-04T10:00:00+00:00",
    }
    temporary_tag_service._write_vehicle_tag_record(paths, record)
    cloud = _YardTagCloud()
    monkeypatch.setattr(temporary_tag_service, "_cloud_gateway", lambda: cloud)

    seeded = temporary_tag_service.sync_vehicle_tag_records(paths)
    remote_path = f"Yard Tags/Record Data/{record_id}.json"
    assert seeded == {"downloaded": 0, "uploaded": 1}
    assert json.loads(cloud.files[remote_path])["item"]["agency"] == "Lake County Sheriff"

    remote = json.loads(cloud.files[remote_path])
    remote["item"]["agency"] = "Shared Agency"
    remote["updated_at"] = "2026-12-04T13:00:00+00:00"
    cloud.files[remote_path] = json.dumps(remote).encode("utf-8")
    cloud.modified[remote_path] = "2026-12-04T13:00:01Z"

    pulled = temporary_tag_service.sync_vehicle_tag_records(paths)
    local = temporary_tag_service._get_vehicle_tag_record(record_id, paths)
    assert pulled == {"downloaded": 1, "uploaded": 0}
    assert local["item"]["agency"] == "Shared Agency"

    local["item"]["agency"] = "Local Correction"
    local["updated_at"] = "2026-12-04T14:00:00+00:00"
    temporary_tag_service._write_vehicle_tag_record(paths, local)
    pushed = temporary_tag_service.sync_vehicle_tag_records(paths)
    assert pushed == {"downloaded": 0, "uploaded": 1}
    assert json.loads(cloud.files[remote_path])["item"]["agency"] == "Local Correction"


def test_temporary_tag_batch_prefills_saves_flattens_and_prints(tmp_path):
    paths = _paths(tmp_path)
    shopmonkey_candidate = {
        "source_type": "shopmonkey_order",
        "source_id": "order-1",
        "vehicle_id": "vehicle-1",
        "source_label": "Shopmonkey order",
        "agency": "Lake County Sheriff",
        "date_received": "03/04/27",
        "vehicle_summary": "2027 Chevrolet Tahoe PPV",
        "unit_number": "204",
        "vin": "1GNSKDEC0PR765432",
        "quote_number": "Q-1042",
    }
    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.shopmonkey_order_candidates",
        return_value={"ok": True, "records": [shopmonkey_candidate]},
    ):
        candidates = temporary_tag_service.list_vehicle_candidates(paths)["records"]
    matching = [item for item in candidates if item["vin"] == "1GNSKDEC0PR765432"]
    assert len(matching) == 1
    assert matching[0]["agency"] == "Lake County Sheriff"
    assert matching[0]["date_received"] == "03/04/27"
    assert matching[0]["quote_number"] == "Q-1042"

    batch = temporary_tag_service.new_batch()
    batch["name"] = "March yard arrivals"
    batch["items"] = [
        {**matching[0], "item_id": "02445725-4c02-4e20-879f-1333d51b6492"},
        {
            "item_id": "73ef1a58-5867-49dd-ad15-e9e79efe610b",
            "source_type": "manual",
            "source_label": "Manual entry",
            "agency": "Pine County",
            "vin": "1FM5K8AC5VGA20000",
            "quote_number": "Q-2044",
            "date_received": "2027-03-05",
            "vehicle_summary": "Manual yard vehicle",
        },
    ]
    result = temporary_tag_service.save_batch(batch, paths)
    assert result["validation"]["complete"] is True
    assert Path(result["record"]["pdf_path"]).is_file()
    stored_path = tmp_path / "temporary_vehicle_tags" / f"{batch['batch_id']}.json"
    stored = json.loads(stored_path.read_text(encoding="utf-8"))
    assert stored["name"].startswith("Lake County Sheriff + Pine County - ")
    vehicle_records = list((tmp_path / "temporary_vehicle_tags_by_vehicle").glob("*.json"))
    assert len(vehicle_records) == 2
    saved_vehicle_tags = [json.loads(path.read_text(encoding="utf-8")) for path in vehicle_records]
    assert any(record["vehicle_id"] == "vehicle-1" for record in saved_vehicle_tags)
    assert temporary_tag_service.list_batches(paths)["records"][0]["batch_id"] == batch["batch_id"]

    content, mime, filename = temporary_tag_service.download_batch_pdf(batch["batch_id"], paths)
    assert content.startswith(b"%PDF")
    assert mime == "application/pdf"
    assert filename.endswith(".pdf")

    document = fitz.open(result["record"]["pdf_path"])
    assert document.page_count == 2
    assert document[0].rect == fitz.Rect(0, 0, 792, 612)
    assert all(list(page.widgets() or []) == [] for page in document)
    drawings = document[0].get_drawings()
    for hidden_guide in (
        fitz.Rect(126.72, 28.8, 161.28, 43.2),
        fitz.Rect(630.72, 28.8, 665.28, 43.2),
        fitz.Rect(126.72, 388.8, 161.28, 403.2),
        fitz.Rect(630.72, 388.8, 665.28, 403.2),
        fitz.Rect(12.96, 432.0, 779.04, 432.0),
    ):
        assert any(
            drawing["fill"] == (1.0, 1.0, 1.0)
            and drawing["rect"].contains(hidden_guide)
            for drawing in drawings
        )
    first_text = document[0].get_text()
    second_text = document[1].get_text()
    assert first_text.count("Lake") == 2
    assert first_text.count("Sheriff") == 2
    assert first_text.count("5432") == 2
    assert first_text.count("Q-1042") == 2
    assert first_text.count("03/04/27") == 2
    assert second_text.count("Pine") == 2
    assert second_text.count("County") == 2
    assert second_text.count("0000") == 2
    document.close()

    completed = type(
        "Completed", (),
        {"returncode": 0, "stdout": "system default destination: Yard Printer\n", "stderr": ""},
    )()
    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.subprocess.run",
        side_effect=[completed, completed],
    ) as process, patch(
        "dtm_buildsheet.app.services.temporary_tag_service.sys.platform", "darwin",
    ):
        printed = temporary_tag_service.print_batch_pdf(batch["batch_id"], paths)
    assert printed["ok"] is True
    assert printed["printer_name"] == "Yard Printer"
    assert "2 tag sheet(s)" in printed["message"]
    assert printed["tag_confirmation"]["trackable_count"] == 1
    assert len(printed["tag_confirmation"]["vehicles"]) == 2
    printed_state = yard_tag_status_service.printed_state("1GNSKDEC0PR765432", paths)
    assert printed_state["last_printer"] == "Yard Printer"
    item_state = yard_tag_status_service.printed_item_state(
        batch["batch_id"], "02445725-4c02-4e20-879f-1333d51b6492", paths,
    )
    assert item_state["last_printed_at"]
    printed_batch = temporary_tag_service.list_batches(paths)["records"][0]
    assert printed_batch["batch_printed"] is True
    assert printed_batch["printed_item_count"] == 2
    printed_batch["items"][0]["agency"] = "Lake County Sheriff - Revised"
    temporary_tag_service.save_batch(printed_batch, paths)
    revised_batch = temporary_tag_service.list_batches(paths)["records"][0]
    assert revised_batch["batch_printed"] is False
    assert revised_batch["printed_item_count"] == 1
    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.mark_orders_yard_tagged",
        return_value={"ok": True, "updated_order_ids": ["order-1"], "tagged_count": 1},
    ) as mark_tagged:
        confirmed = temporary_tag_service.confirm_batch_tagged(batch["batch_id"], paths)
    assert confirmed["tagged_count"] == 1
    mark_tagged.assert_called_once_with(["order-1"])
    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.shopmonkey_order_candidates",
        return_value={"ok": True, "records": [shopmonkey_candidate]},
    ):
        refreshed = temporary_tag_service.list_vehicle_candidates(paths)["records"][0]
    assert refreshed["yard_tag_tagged"] is False
    assert refreshed["yard_tag_exists"] is True
    assert refreshed["yard_tag_last_printed_at"] == item_state["last_printed_at"]
    assert process.call_args_list[1].args[0] == [
        "lp",
        "-o", "media=Letter",
        "-o", "orientation-requested=4",
        "-o", "fit-to-page",
        result["record"]["pdf_path"],
    ]


def test_legacy_cavalier_and_hubbard_tags_migrate_as_confirmed_vehicle_records(tmp_path):
    paths = _paths(tmp_path)
    legacy_dir = tmp_path / "temporary_vehicle_tags"
    legacy_dir.mkdir()
    cavalier_batch = {
        "batch_id": "11111111-1111-4111-8111-111111111111",
        "name": "Temporary Tags - 2026-11-11",
        "items": [{
            "item_id": "22222222-2222-4222-8222-222222222222",
            "agency": "Cavalier County",
            "vin": "1GNSKDEC0PR765432",
            "quote_number": "EST-4044",
            "date_received": "11/16/26",
        }],
    }
    hubbard_batch = {
        "batch_id": "33333333-3333-4333-8333-333333333333",
        "name": "Temporary Tags - 2026-11-11",
        "items": [{
            "item_id": "44444444-4444-4444-8444-444444444444",
            "agency": "Hubbard County",
            "vin": "HUBB",
            "quote_number": "EST-5055",
            "date_received": "11/17/26",
        }],
    }
    ice_batch = {
        "batch_id": "55555555-5555-4555-8555-555555555555",
        "name": "Immigration & Customs Enforcement - ICE",
        "items": [{
            "item_id": "66666666-6666-4666-8666-666666666666",
            "agency": "ICE",
            "vin": "1GNSKDEC0PR700000",
        }],
    }
    for batch in (cavalier_batch, hubbard_batch, ice_batch):
        (legacy_dir / f"{batch['batch_id']}.json").write_text(
            json.dumps(batch), encoding="utf-8",
        )

    migration = temporary_tag_service.migrate_legacy_vehicle_tags(paths, [{
        "source_id": "",
        "source_ids": [],
        "vehicle_id": "vehicle-cavalier",
        "customer_id": "customer-cavalier",
        "vin": "1GNSKDEC0PR765432",
        "vehicle_summary": "2027 Chevrolet Tahoe",
        "unit_number": "204",
    }])

    assert migration == {"migrated": 2, "matched": 1, "unmatched": 1, "skipped": 1}
    records = temporary_tag_service._load_vehicle_tag_records(paths)  # noqa: SLF001
    assert len(records) == 2
    cavalier = next(record for record in records if record["item"]["agency"] == "Cavalier County")
    hubbard = next(record for record in records if record["item"]["agency"] == "Hubbard County")
    assert cavalier["item"]["source_type"] == "shopmonkey_vehicle"
    assert cavalier["order_ids"] == []
    assert cavalier["printed_confirmed"] is True
    assert cavalier["printed_at_unknown"] is True
    assert cavalier["physical_tag_confirmed"] is True
    assert cavalier["shopmonkey_tag_status_sync_pending"] is True
    assert hubbard["printed_confirmed"] is True
    assert hubbard["physical_tag_confirmed"] is True
    assert hubbard["shopmonkey_tag_status_sync_pending"] is True

    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.shopmonkey_order_candidates",
        return_value={"ok": True, "records": []},
    ):
        confirmed_candidates = temporary_tag_service.list_vehicle_candidates(paths)["records"]
    assert {record["agency"] for record in confirmed_candidates} == {
        "Cavalier County", "Hubbard County",
    }
    assert all(record["yard_tag_tagged"] for record in confirmed_candidates)
    assert all(record["yard_tag_status_source"] == "app_confirmation" for record in confirmed_candidates)

    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.mark_orders_yard_tagged",
        return_value={"ok": True, "updated_order_ids": ["order-cavalier"]},
    ):
        result = temporary_tag_service.mark_vehicle_tagged(
            ["order-cavalier"], paths, record_id=cavalier["tag_record_id"],
        )
    assert result["ok"] is True
    synced = temporary_tag_service._get_vehicle_tag_record(  # noqa: SLF001
        cavalier["tag_record_id"], paths,
    )
    assert synced["shopmonkey_tag_status_sync_pending"] is False
    assert synced["physical_tag_confirmation_source"] == "shopmonkey_inspection"


def test_current_cavalier_print_is_not_reclassified_as_legacy_confirmation(tmp_path):
    paths = _paths(tmp_path)
    batch = {
        "batch_id": "11111111-1111-4111-8111-111111111111",
        "name": "Cavalier County Sheriff's Office - 12-02-2026",
        "created_at": "2026-12-02T23:48:15+00:00",
        "items": [{
            "item_id": "22222222-2222-4222-8222-222222222222",
            "source_type": "shopmonkey_order",
            "source_id": "order-1",
            "source_ids": ["order-1"],
            "vehicle_id": "vehicle-1",
            "customer_id": "customer-1",
            "agency": "Cavalier County Sheriff's Office",
            "vin": "1FTEW1E59JFA64969",
            "quote_number": "5014",
            "date_received": "12/02/26",
            "vehicle_summary": "2018 Ford F-150 SSV",
        }],
    }
    temporary_tag_service._write_record(paths, batch)  # noqa: SLF001
    temporary_tag_service._upsert_vehicle_tag_record(  # noqa: SLF001
        batch["items"][0], batch, paths,
        printed_confirmed=True,
        printed_at="2026-12-02T23:48:36+00:00",
    )

    migration = temporary_tag_service.migrate_legacy_vehicle_tags(paths, [
        batch["items"][0],
    ])

    assert migration == {"migrated": 0, "matched": 0, "unmatched": 0, "skipped": 1}
    saved = temporary_tag_service._load_vehicle_tag_records(paths)[0]  # noqa: SLF001
    assert saved["printed_confirmed"] is True
    assert saved["last_printed_at"] == "2026-12-02T23:48:36+00:00"
    assert saved["physical_tag_confirmed"] is False
    assert saved["shopmonkey_tag_status_sync_pending"] is False


def test_vehicle_owned_tag_auto_attaches_when_shopmonkey_order_appears(tmp_path):
    paths = _paths(tmp_path)
    vin = "1FM5K8AC5VGA21850"
    vehicle_only = {
        "source_type": "shopmonkey_vehicle",
        "source_id": "vehicle-1",
        "source_ids": [],
        "source_label": "Shopmonkey vehicle · no order yet",
        "customer_id": "",
        "vehicle_id": "vehicle-1",
        "agency": "Pine County Sheriff",
        "vin": vin,
        "quote_number": "",
        "date_received": "03/06/27",
        "vehicle_summary": "2027 Ford Explorer",
        "unit_number": "",
    }
    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.shopmonkey_order_candidates",
        return_value={"ok": True, "records": [vehicle_only]},
    ):
        candidate = temporary_tag_service.list_vehicle_candidates(paths)["records"][0]
    batch = temporary_tag_service.new_batch()
    batch["items"] = [{
        **candidate,
        "item_id": "88888888-8888-4888-8888-888888888888",
    }]
    temporary_tag_service.save_batch(batch, paths)
    initial_saved = temporary_tag_service._load_vehicle_tag_records(paths)[0]  # noqa: SLF001
    initial_saved.update({
        "physical_tag_confirmed": True,
        "shopmonkey_tag_status_sync_pending": True,
    })
    temporary_tag_service._write_vehicle_tag_record(paths, initial_saved)  # noqa: SLF001

    order_candidate = {
        **vehicle_only,
        "source_type": "shopmonkey_order",
        "source_id": "order-later",
        "source_label": "Shopmonkey order",
        "customer_id": "customer-1",
        "quote_number": "RO-4401",
        "order_label": "RO-4401",
    }
    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.shopmonkey_order_candidates",
        return_value={"ok": True, "records": [order_candidate]},
    ), patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.mark_orders_yard_tagged",
        return_value={"ok": True, "updated_order_ids": ["order-later"]},
    ) as auto_sync:
        refreshed = temporary_tag_service.list_vehicle_candidates(paths)["records"][0]

    assert refreshed["yard_tag_exists"] is True
    saved = temporary_tag_service._get_vehicle_tag_record(  # noqa: SLF001
        refreshed["yard_tag_record_id"], paths,
    )
    assert saved["order_ids"] == ["order-later"]
    assert saved["item"]["source_type"] == "shopmonkey_order"
    assert saved["item"]["source_id"] == "order-later"
    assert saved["item"]["quote_number"] == "RO-4401"
    assert saved["shopmonkey_tag_status_sync_pending"] is False
    assert refreshed["yard_tag_status_source"] == "shopmonkey_inspection"
    auto_sync.assert_called_once_with(["order-later"])


def test_stock_legacy_tags_migrate_to_ice_and_require_missing_vin_correction(tmp_path):
    paths = _paths(tmp_path)
    legacy_dir = tmp_path / "temporary_vehicle_tags"
    legacy_dir.mkdir()
    batches = [{
        "batch_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "name": "STOCK Arrivals - 11/11/26",
        "items": [{
            "item_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
            "agency": "STOCK",
            "vin": "1FM5K8AB0SGC43716",
            "date_received": "11/11/26",
        }],
    }, {
        "batch_id": "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        "name": "Temporary Tags - 2026-11-10",
        "items": [{
            "item_id": "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
            "agency": "STOCK",
            "vin": "",
            "date_received": "11/05/26",
        }],
    }, {
        "batch_id": "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
        "name": "US Immigration & Customs Enforcement (ICE) - 12-02-2026",
        "items": [{
            "item_id": "ffffffff-ffff-4fff-8fff-ffffffffffff",
            "agency": "US Immigration & Customs Enforcement (ICE)",
            "vin": "1FM5K8AB9SGC99999",
        }],
    }]
    for batch in batches:
        (legacy_dir / f"{batch['batch_id']}.json").write_text(
            json.dumps(batch), encoding="utf-8",
        )

    result = temporary_tag_service.migrate_legacy_vehicle_tags(paths, [])
    assert result == {"migrated": 2, "matched": 0, "unmatched": 2, "skipped": 1}
    records = temporary_tag_service._load_vehicle_tag_records(paths)  # noqa: SLF001
    assert len(records) == 2
    assert {record["item"]["agency"] for record in records} == {
        temporary_tag_service.ICE_AGENCY,
    }
    full_vin = next(record for record in records if record["item"]["vin"])
    missing_vin = next(record for record in records if not record["item"]["vin"])
    assert full_vin["printed_confirmed"] is True
    assert full_vin["physical_tag_confirmed"] is True
    assert missing_vin["printed_confirmed"] is False
    assert missing_vin["physical_tag_confirmed"] is False

    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.shopmonkey_order_candidates",
        return_value={"ok": True, "records": []},
    ):
        candidates = temporary_tag_service.list_vehicle_candidates(paths)["records"]
    correction = next(record for record in candidates if not record["vin"])
    assert correction["yard_tag_vin_correction_required"] is True
    assert correction["yard_tag_tagged"] is False


def test_shopmonkey_passed_temporary_tag_inspection_marks_order_tagged():
    inspection = {
        "id": "inspection-tagged",
        "name": "Vehicle — Intake",
        "orderId": "order-tagged",
        "createdDate": "2027-03-04T12:00:00Z",
        "items": [{
            "id": "item-tagged",
            "name": "  Temporary Tag Printed and mounted to front  ",
            "status": "Green",
            "updatedDate": "2027-03-05T14:00:00Z",
        }],
    }
    failed = {
        "id": "inspection-failed",
        "name": "Vehicle — Intake",
        "orderId": "order-not-tagged",
        "items": [{
            "id": "item-failed",
            "name": "Temporary Tag Printed and mounted to front",
            "status": "Yellow",
        }],
    }
    wrong_item = {
        "id": "inspection-other",
        "name": "Vehicle — Intake",
        "orderId": "order-other-item",
        "items": [{"id": "item-other", "name": "Temporary Tag Printed", "status": "Green"}],
    }
    assert shopmonkey_project_service._inspection_tagged_orders(  # noqa: SLF001
        [inspection, failed, wrong_item]
    ) == {"order-tagged": "2027-03-05T14:00:00Z"}


def test_shopmonkey_inspection_tagged_status_reaches_yard_tag_candidates(tmp_path):
    class FakeClient:
        def list_orders(self):
            return [{
                "id": "order-tagged", "customerId": "customer-1", "vehicleId": "vehicle-1",
                "workflowStatusId": "workflow-1", "number": "1042", "status": "RepairOrder",
                "createdDate": "2027-03-04T12:00:00Z", "labels": {},
            }, {
                "id": "order-without-usable-vehicle", "customerId": "customer-1",
                "vehicleId": "vehicle-no-vin", "workflowStatusId": "workflow-1",
                "number": "1043", "status": "Estimate",
                "createdDate": "2027-03-05T12:00:00Z", "labels": {},
            }]

        def search_customers(self):
            return [{"id": "customer-1", "companyName": "Lake County Sheriff", "labels": {}}]

        def list_vehicles(self):
            return [{
                "id": "vehicle-1", "year": 2027, "make": "Chevrolet", "model": "Tahoe",
                "vin": "1GNSKDEC0PR765432", "unit": "204", "labels": {},
            }, {
                "id": "vehicle-no-order", "year": 2027, "make": "Ford", "model": "Explorer",
                "vin": "1FM5K8AC5VGA21850", "unit": "", "labels": {},
                "currentOwnerName": "Pine County Sheriff", "createdDate": "2027-03-06T10:00:00Z",
            }, {
                "id": "vehicle-no-vin", "year": 2027, "make": "Ford", "model": "Explorer",
                "vin": "", "unit": "", "labels": {},
            }]

        def list_labels(self):
            return []

        def list_workflow_statuses(self):
            return [{"id": "workflow-1", "name": "Build", "position": 1}]

        def list_inspections(self):
            return [{
                "id": "inspection-tagged",
                "name": "Vehicle — Intake",
                "orderId": "order-tagged",
                "items": [{
                    "id": "item-tagged",
                    "name": "Temporary Tag Printed and mounted to front",
                    "status": "Green",
                    "updatedDate": "2027-03-05T14:00:00Z",
                }],
            }]

    with patch(
        "dtm_buildsheet.app.services.shopmonkey_project_service.shopmonkey_service._client",
        return_value=FakeClient(),
    ):
        records = temporary_tag_service.list_vehicle_candidates(_paths(tmp_path))["records"]
    assert len(records) == 2
    tagged = next(record for record in records if record.get("source_ids"))
    orderless = next(record for record in records if not record.get("source_ids"))
    assert tagged["yard_tag_printed"] is True
    assert tagged["yard_tag_inspection_passed"] is True
    assert tagged["yard_tag_status_source"] == "shopmonkey_inspection"
    assert tagged["yard_tag_printed_at"] == "2027-03-05T14:00:00Z"
    assert tagged["archived"] is False
    assert orderless["vehicle_id"] == "vehicle-no-order"
    assert orderless["agency"] == "Pine County Sheriff"
    assert orderless["quote_number"] == ""
    assert orderless["source_ids"] == []
    assert orderless["date_received"] == "03/06/27"
    assert all(record["vehicle_id"] != "vehicle-no-vin" for record in records)

    vehicle_only = temporary_tag_service.new_batch()
    vehicle_only["items"] = [{
        **orderless,
        "item_id": "77777777-7777-4777-8777-777777777777",
    }]
    assert temporary_tag_service.validate_batch(vehicle_only)["complete"] is True


def test_marking_tagged_creates_missing_intake_inspection_and_verifies_green():
    class FakeClient:
        def __init__(self):
            self.created = []
            self.updated = []

        def list_inspections(self):
            return []

        def list_inspection_templates(self):
            return [{
                "id": "template-intake",
                "name": "Vehicle — Intake",
                "items": [{
                    "id": "template-item",
                    "name": "Temporary Tag Printed and mounted to front",
                }],
            }]

        def create_inspection_from_template(self, order_id, template_id):
            self.created.append((order_id, template_id))
            return {
                "id": "inspection-created",
                "name": "Vehicle — Intake",
                "orderId": order_id,
                "items": [{
                    "id": "item-created",
                    "name": "Temporary Tag Printed and mounted to front",
                    "status": "",
                }],
            }

        def update_inspection_item_status(self, inspection_id, item_id, *, status):
            self.updated.append((inspection_id, item_id, status))
            return {"id": item_id, "status": status}

        def find_inspection_item(self, item_id):
            return {
                "id": item_id,
                "inspectionId": "inspection-created",
                "name": "Temporary Tag Printed and mounted to front",
                "status": "Green",
            }

    client = FakeClient()
    with patch(
        "dtm_buildsheet.app.services.shopmonkey_project_service.shopmonkey_service._client",
        return_value=client,
    ):
        result = shopmonkey_project_service.mark_orders_yard_tagged(["order-1"])
    assert result["ok"] is True
    assert result["created_inspection_count"] == 1
    assert client.created == [("order-1", "template-intake")]
    assert client.updated == [("inspection-created", "item-created", "Green")]


def test_marking_untagged_sets_green_inspection_to_yellow():
    class FakeClient:
        def __init__(self):
            self.updated = []

        def list_inspections(self):
            return [{
                "id": "inspection-1",
                "name": "Vehicle — Intake",
                "orderId": "order-1",
                "items": [{
                    "id": "item-1",
                    "name": "Temporary Tag Printed and mounted to front",
                    "status": "Green",
                }],
            }]

        def update_inspection_item_status(self, inspection_id, item_id, *, status):
            self.updated.append((inspection_id, item_id, status))
            return {"id": item_id, "status": status}

        def find_inspection_item(self, item_id):
            return {
                "id": item_id,
                "inspectionId": "inspection-1",
                "name": "Temporary Tag Printed and mounted to front",
                "status": "Yellow",
            }

    client = FakeClient()
    with patch(
        "dtm_buildsheet.app.services.shopmonkey_project_service.shopmonkey_service._client",
        return_value=client,
    ):
        result = shopmonkey_project_service.mark_orders_yard_untagged(["order-1"])

    assert result["ok"] is True
    assert result["updated_order_ids"] == ["order-1"]
    assert client.updated == [("inspection-1", "item-1", "Yellow")]


def test_mark_vehicle_untagged_keeps_saved_print_history(tmp_path):
    paths = _paths(tmp_path)
    batch = {
        "batch_id": "11111111-1111-4111-8111-111111111111",
        "name": "Pine County - 12-02-2026",
        "items": [{
            "item_id": "22222222-2222-4222-8222-222222222222",
            "source_type": "shopmonkey_order",
            "source_id": "order-1",
            "source_ids": ["order-1"],
            "vehicle_id": "vehicle-1",
            "agency": "Pine County",
            "vin": "1FM5K8AC5VGA21850",
            "quote_number": "4401",
            "date_received": "12/02/26",
        }],
    }
    record = temporary_tag_service._upsert_vehicle_tag_record(  # noqa: SLF001
        batch["items"][0], batch, paths,
        printed_confirmed=True,
        printed_at="2026-12-02T23:48:36+00:00",
        physical_tag_confirmed=True,
    )
    with patch(
        "dtm_buildsheet.app.services.temporary_tag_service.shopmonkey_project_service.mark_orders_yard_untagged",
        return_value={"ok": True, "updated_order_ids": ["order-1"]},
    ):
        result = temporary_tag_service.mark_vehicle_untagged(
            ["order-1"], paths, record_id=record["tag_record_id"],
        )

    assert result["ok"] is True
    saved = temporary_tag_service._get_vehicle_tag_record(  # noqa: SLF001
        record["tag_record_id"], paths,
    )
    assert saved["printed_confirmed"] is True
    assert saved["last_printed_at"] == "2026-12-02T23:48:36+00:00"
    assert saved["physical_tag_confirmed"] is False
    assert saved["physical_tag_confirmation_source"] == ""


def test_temporary_tag_missing_data_requires_explicit_output_confirmation(tmp_path):
    paths = _paths(tmp_path)
    batch = temporary_tag_service.new_batch()
    batch["items"] = [{
        "item_id": "02445725-4c02-4e20-879f-1333d51b6492",
        "source_type": "manual",
        "source_label": "Manual entry",
        "agency": "",
        "vin": "1FM5K8AC5VGA20001",
        "quote_number": "",
        "date_received": "",
    }]
    saved = temporary_tag_service.save_batch(batch, paths)
    warning = saved["validation"]["item_warnings"][0]
    assert warning["missing_fields"] == [
        "Agency", "Quote number", "Date received",
    ]
    with pytest.raises(ValueError, match="confirm before continuing"):
        temporary_tag_service.open_batch_pdf(batch["batch_id"], paths)

    invalid_vin = temporary_tag_service.new_batch()
    invalid_vin["items"] = [{
        "item_id": "99999999-9999-4999-8999-999999999999",
        "source_type": "manual",
        "agency": "Pine County",
        "vin": "2001",
        "quote_number": "EST-2001",
        "date_received": "03/06/27",
    }]
    with pytest.raises(ValueError, match="full 17-character VIN"):
        temporary_tag_service.save_batch(invalid_vin, paths)


def test_temporary_tag_agency_uses_largest_readable_wrapped_layout():
    large_rect = fitz.Rect(21.6, 95.04, 385.92, 208.8)
    lines, size = temporary_tag_service._largest_text_layout(  # noqa: SLF001
        "United States Immigration and Customs Enforcement",
        large_rect,
        max_lines=2,
    )
    assert len(lines) == 2
    assert " ".join(lines) == "United States Immigration and Customs Enforcement"
    assert size > 25

    short_lines, short_size = temporary_tag_service._largest_text_layout(  # noqa: SLF001
        "FBI", large_rect, max_lines=2,
    )
    assert short_lines == ["FBI"]
    assert short_size > 70


def test_temporary_tag_vin_and_date_scale_without_wrapping():
    vin_rect = fitz.Rect(406.08, 95.04, 770.4, 208.8)
    vin_size = temporary_tag_service._single_line_fitted_size(  # noqa: SLF001
        "5432", vin_rect, preferred_size=96,
    )
    assert 90 < vin_size <= 96

    date_rect = fitz.Rect(406.08, 246.96, 770.4, 360.72)
    date_size = temporary_tag_service._single_line_fitted_size(  # noqa: SLF001
        "11/10/26", date_rect, preferred_size=78,
    )
    assert 60 < date_size <= 86


def test_temporary_tags_have_a_dedicated_forms_workspace_and_operational_access():
    assert required_capabilities(
        "GET", "/api/temporary-tags/candidates",
    ) == frozenset({Capability.PROJECTS_VIEW, Capability.OPERATIONS_VIEW})
    assert required_capabilities(
        "POST", "/api/temporary-tags/print-pdf",
    ) == frozenset({Capability.PROJECTS_VIEW, Capability.OPERATIONS_VIEW})
    assert required_capabilities(
        "POST", "/api/temporary-tags/mark-tagged",
    ) == frozenset({Capability.PROJECTS_EDIT, Capability.OPERATIONS_SHOP_UPDATE})
    assert required_capabilities(
        "POST", "/api/temporary-tags/mark-untagged",
    ) == frozenset({Capability.PROJECTS_EDIT, Capability.OPERATIONS_SHOP_UPDATE})

    ui_root = Path(__file__).parents[1] / "src" / "dtm_buildsheet" / "ui"
    html = (ui_root / "index.html").read_text(encoding="utf-8")
    tabs = (ui_root / "js" / "tabs.js").read_text(encoding="utf-8")
    tags = (ui_root / "js" / "temporary_tags.js").read_text(encoding="utf-8")
    styles = (ui_root / "styles.css").read_text(encoding="utf-8")
    assert 'data-tab="forms"' in html
    assert 'id="tab-forms"' in html
    assert 'id="temporary-tags-print"' in html
    assert 'id="temporary-tags-open-saved"' not in html
    assert 'id="temporary-tags-open-saved-modal"' not in html
    assert 'id="temporary-tags-status-filter"' in html
    assert 'id="temporary-tags-customer-filter"' in html
    assert 'id="temporary-tags-select-visible"' in html
    assert 'id="temporary-tags-selection-summary"' not in html
    assert 'id="temporary-tags-clear-visible"' not in html
    assert 'id="temporary-tags-status-legend"' in html
    assert 'id="temporary-tags-tagged-warning-modal"' in html
    assert 'id="temporary-tags-leave-warning-modal"' in html
    assert 'id="temporary-tags-agency-override"' in html
    assert 'id="temporary-tags-agency-apply"' in html
    assert '<strong id="temporary-tags-name">' in html
    assert html.index('id="temporary-tags-add-selected"') < html.index('id="temporary-tags-candidates"')
    assert 'id="yard-tag-single-modal"' in html
    assert 'id="yard-tag-single-search"' in html
    assert 'id="yard-tag-single-manual"' in html
    assert 'id="yard-tag-single-refresh"' in html
    assert 'id="yard-tag-manual-warning-modal"' in html
    assert 'id="yard-tags-vin-corrections"' in html
    assert 'id="yard-tags-vin-correction-list"' in html
    assert "Manual Tags Are Not Connected" in html
    assert "Create Manual Tag Anyway" in html
    assert "Shopmonkey Lists → Vehicles" in html
    assert 'id="yard-tag-single-download"' in html
    assert 'id="yard-tag-single-print"' in html
    assert 'id="yard-tag-single-another"' in html
    assert 'id="yard-tag-print-modal"' in html
    assert 'id="yard-tag-print-confirm"' in html
    assert "Main tag on the left. Perforated strip on the right." in html
    assert 'class="yard-tag-print-diagram"' in html
    assert 'id="yard-tag-confirm-modal"' in html
    assert 'id="yard-tag-confirm-save"' in html
    assert 'id="yard-tag-confirm-warning"' in html
    assert "Confirm the physical tag—not the print job." in html
    assert "If that inspection does not exist" in html
    assert 'data-yard-tags-tab="needed"' in html
    assert 'data-yard-tags-tab="tagged"' in html
    assert 'id="yard-tags-needed-view"' in html
    assert 'id="yard-tags-tagged-view"' in html
    assert 'id="yard-tags-tagged-back"' not in html
    assert "Some tags are missing data" in html
    assert 'tab === "forms"' in tabs
    assert "initTemporaryTagsTab" in tabs
    assert 'api("/api/temporary-tags/candidates"' in tags
    assert 'api("/api/temporary-tags/save"' in tags
    assert "_singleTagRenderCandidates" in tags
    assert "_singleTagCreateAnother" in tags
    assert "save_temporary_tag_pdf" in tags
    assert "/api/temporary-tags/download/" in tags
    assert "_temporaryTagsAutomaticName" in tags
    assert "_temporaryTagsVisibleCandidates" in tags
    assert "_temporaryTagsUpdateSelectionControls" in tags
    assert "Select all (" in tags
    assert "Deselect all (" in tags
    assert '"print-pdf"' in tags
    assert 'api("/api/temporary-tags/confirm-tagged"' in tags
    assert 'api("/api/temporary-tags/mark-tagged"' in tags
    assert 'api("/api/temporary-tags/mark-untagged"' in tags
    assert 'api("/api/temporary-tags/print-tag"' in tags
    assert 'data-yard-tag-action="edit"' in tags
    assert 'data-yard-tag-action="print"' in tags
    assert 'else if (action === "print") _yardTagsEditSavedTag(record, "Print Yard Tag");' in tags
    assert "_yardTagsPrintSavedTag" not in tags
    assert 'data-yard-tag-action="mark"' in tags
    assert 'data-yard-tag-action="menu"' in tags
    assert 'data-yard-tag-action="unmark"' in tags
    assert "Mark as untagged" in tags
    assert "Never printed" in tags
    tagged_predicate = tags[
        tags.index("function _yardTagIsTagged"):
        tags.index("function _yardTagPrintedLabel")
    ]
    assert "yard_tag_inspection_passed" in tagged_predicate
    assert "yard_tag_printed" not in tagged_predicate
    assert '_temporaryTagBatchKind = "free"' in tags
    assert '_temporaryTagsShowWorkspace("customer")' in tags
    assert "_temporaryTagsPopulateCustomerBatch" in tags
    assert "_temporaryTagsShowTaggedWarning" in tags
    assert "At DTM — tag needed" in tags
    assert "Not marked at DTM" not in tags
    assert "record.delivered || record.archived" in tags
    assert "_temporaryTagsRequestTransition" in tags
    assert "_temporaryTagsOpenSavedModal" not in tags
    assert "temporary-tags-agency-apply" in tags
    assert '_yardTagOpenManualWarning("single")' in tags
    assert '_yardTagOpenManualWarning("batch")' in tags
    assert "_singleTagRefreshVehicles" in tags
    assert "yard_tag_vin_correction_required" in tags
    assert "Add Full VIN" in tags
    assert "_yardTagOpenConfirmation" in tags
    assert "_yardTagOpenPrintDialog" in tags
    assert tags.count("await _yardTagOpenPrintDialog(") == 2
    assert 'window.confirm("Print this yard tag' not in tags
    assert "Print ${count} temporary tag sheet" not in tags
    assert ".yard-tag-print-sheet" in styles
    assert ".shopmonkey-data-loading{display:flex" in styles
    assert ".shopmonkey-data-loading.is-refreshing" in styles
    assert ".shopmonkey-data-loading{position:fixed" not in styles
    assert ".shopmonkey-data-loading--contained" not in styles
    assert "_yardTagsSelectTab" in tags
    assert "record.yard_tag_physical_confirmed" in tags
    assert "Sync Tagged Status" not in tags
    assert "allow_incomplete" in tags
    assert "Manual tag" in html
    assert 'placeholder="MM/DD/YY"' in tags
    assert 'maxlength="8"' in tags
    assert 'type="date"' not in tags
    assert "_temporaryTagFormatDate" in tags
    assert '<textarea data-temporary-tag-field="agency"' in tags
    assert "_temporaryTagsResizeAgencyField" in tags
    assert ".temporary-tags-picker,.temporary-tags-editor{min-width:0" in styles
    assert "background:var(--surface);color:var(--text)" in styles
    assert ".temporary-tags-item{width:100%;max-width:100%;min-width:0;overflow:hidden" in styles
    assert "grid-template-columns:minmax(0,1.3fr) minmax(0,1fr)" in styles
    assert "@media(max-width:1250px){.temporary-tags-item-grid{grid-template-columns:repeat(2,minmax(0,1fr))}" in styles
    assert ".temporary-tags-item-grid :is(input,textarea){box-sizing:border-box;min-height:34px" in styles
    assert ".temporary-tags-item-grid textarea{max-height:92px;resize:none;overflow:hidden}" in styles
    assert ".temporary-tags-shell.is-customer-batch .temporary-tags-layout{grid-template-columns:minmax(0,1fr)}" in styles
    assert ".temporary-tags-include.is-included" in styles
    assert ".temporary-tags-selection-toolbar" in styles
    assert 'id="temporary-tags-open-pdf" type="button">Open PDF</button>' in html
    assert ".temporary-tags-editor-head>.temporary-tags-batch-actions{grid-column:1/-1" in styles
    assert ".temporary-tags-search input{box-sizing:border-box;min-height:42px" in styles
