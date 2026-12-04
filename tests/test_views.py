"""Phase 11 tests: config-driven view metadata and internal view support."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from dtm_buildsheet.app.services.preview_service import _view_metadata, _FALLBACK_VIEW_ORDER
from dtm_buildsheet.app.services import ui_preferences_service
from dtm_buildsheet.app.services.request_access_service import required_capabilities
from dtm_buildsheet.config.schemas import validate_config_payload
from dtm_buildsheet.config.loader import resolve_vehicle_type
from dtm_buildsheet.config.migrations import migrate
from dtm_buildsheet.config_loader import load_configs
from dtm_buildsheet.paths import AppPaths, ensure_workspace


def test_theme_toggle_loads_before_styles_and_shopmonkey_follows_theme():
    ui_root = Path(__file__).parents[1] / "src" / "dtm_buildsheet" / "ui"
    html = (ui_root / "index.html").read_text(encoding="utf-8")
    theme_script = (ui_root / "js" / "theme.js").read_text(encoding="utf-8")
    theme_styles = (ui_root / "theme.css").read_text(encoding="utf-8")
    pyproject = (ui_root.parents[2] / "pyproject.toml").read_text(encoding="utf-8")

    assert html.index('/ui/js/theme.js?v={{APP_VERSION}}') < html.index(
        '/ui/styles.css?v={{APP_VERSION}}'
    )
    assert '/ui/theme.css?v={{APP_VERSION}}' in html
    assert 'data-theme-mode="light"' in html
    assert 'data-theme-mode="dark"' in html
    assert 'data-theme-mode="system"' in html
    assert 'const STORAGE_KEY = "dtm_builder_theme"' in theme_script
    assert 'fetch("/api/ui-preferences/theme"' in theme_script
    assert 'data-theme="{{THEME}}"' in html
    assert "root.dataset.theme = theme" in theme_script
    assert 'window.matchMedia("(prefers-color-scheme: dark)")' in theme_script
    assert 'html[data-theme="dark"]' in theme_styles
    assert 'html[data-theme="light"] .shopmonkey-pricing-workspace' in theme_styles
    assert 'html[data-theme="dark"] .shopmonkey-pricing-workspace' in theme_styles
    assert 'html[data-theme="dark"] :is(\n  .stab:hover,' in theme_styles
    assert 'html[data-theme="dark"] .proj-progress-badge-logistics' in theme_styles
    assert 'html[data-theme="dark"] .operations-message' in theme_styles
    assert 'html[data-theme="dark"] .operations-schedule-filters' in theme_styles
    assert 'html[data-theme="dark"] .calendar-next-opening' in theme_styles
    assert 'html[data-theme="dark"] .calendar-color-blue' in theme_styles
    assert 'html[data-theme="dark"] .vehicle-sales-year h2 span' in theme_styles
    assert '"ui/theme.css"' in pyproject


def test_ui_theme_preference_is_local_durable_and_validated(tmp_path):
    paths = AppPaths(
        workspace_dir=tmp_path,
        workspace_config_dir=tmp_path / "config",
    )

    assert ui_preferences_service.load_preferences(paths) == {"ok": True, "theme": ""}
    assert ui_preferences_service.save_theme("dark", paths) == {"ok": True, "theme": "dark"}
    assert ui_preferences_service.load_preferences(paths) == {"ok": True, "theme": "dark"}
    assert json.loads((tmp_path / "ui_preferences.json").read_text("utf-8")) == {
        "schema_version": 1,
        "theme": "dark",
    }
    assert ui_preferences_service.save_theme("system", paths) == {"ok": True, "theme": "system"}
    assert ui_preferences_service.load_preferences(paths)["theme"] == "system"
    assert required_capabilities("GET", "/api/ui-preferences") == frozenset()
    assert required_capabilities("POST", "/api/ui-preferences/theme") == frozenset()


def test_build_actions_include_reset_and_clear_qb_import_label():
    ui_root = Path(__file__).parents[1] / "src" / "dtm_buildsheet" / "ui"
    html = (ui_root / "index.html").read_text(encoding="utf-8")
    build_editor = (ui_root / "js" / "projects" / "build_editor.js").read_text(
        encoding="utf-8"
    )
    build_detail = (ui_root / "js" / "projects" / "detail_builds.js").read_text(
        encoding="utf-8"
    )

    assert 'id="pbe-review-estimate-top" hidden>Import Parts From QB</button>' in html
    assert 'id="pbe-reset-build-top"' in html
    assert '$("pbe-reset-build-top")?.addEventListener("click"' in build_editor
    assert "_pbeCloseBuildActionsMenu();\n    _pbeOpenResetBuild();" in build_editor
    assert 'controls.title?.textContent === "Import Parts From QB"' in build_detail
    assert '>Import Parts From QB</button>' in build_detail
    assert "Review Estimate Parts" not in html
    assert "Review estimate parts" not in build_detail


def test_qb_import_suggestions_use_independent_rows_and_stable_backdrop():
    ui_root = Path(__file__).parents[1] / "src" / "dtm_buildsheet" / "ui"
    build_detail = (ui_root / "js" / "projects" / "detail_builds.js").read_text(
        encoding="utf-8"
    )
    styles = (ui_root / "styles.css").read_text(encoding="utf-8")

    assert 'class="qb-import-catalog-options"' in build_detail
    assert 'class="qb-import-catalog-option"' in build_detail
    assert ".qb-import-catalog-option {" in styles
    assert "grid-template-columns: max-content 1fr" not in styles
    assert "#qb-est-modal::before" in styles
    assert "position: fixed" in styles
    assert "#qb-est-modal > .modal { position: relative; z-index: 1; }" in styles


def test_reference_photo_ui_uses_project_media_and_group_assignments():
    ui_root = Path(__file__).parents[1] / "src" / "dtm_buildsheet" / "ui"
    script = (ui_root / "js" / "projects" / "reference_photos.js").read_text(encoding="utf-8")
    build_script = (ui_root / "js" / "projects" / "detail_builds.js").read_text(encoding="utf-8")
    api_script = (ui_root / "js" / "api.js").read_text(encoding="utf-8")
    html = (ui_root / "index.html").read_text(encoding="utf-8")
    styles = (ui_root / "styles.css").read_text(encoding="utf-8")

    assert "Use as Reference Photo(s)" in script
    assert "Assign to unit group" in script
    assert "Remove from project" in script
    assert "Project Reference Pool" not in script
    assert "Manage reference pool" not in script
    assert "View all project references" not in script
    assert ">Project media</button>" in script
    assert "Open project photos folder" in script
    assert "discover_folder: kind === \"reference\"" in script
    assert 'id="photo-use-project"' in html
    assert 'id="photo-use-unit-group"' in html
    assert "data-reference-order" not in script
    assert "Remove from this level" not in script
    assert "Add this photo to active project" not in script
    assert "Thumbnails are cached locally" not in script
    assert "Preview unavailable" in script
    assert "photo-gallery-state-badge--completed" in script
    assert ".photo-gallery-thumb img{position:absolute" in styles
    assert "View reference photos (${count})" not in build_script
    assert "Manage reference assignments" not in build_script
    assert "Build Reference Photos (${count})" in script
    assert 'id="reference-photo-add-selected"' in script
    assert "data-reference-select" in script
    assert "PT_editGroupReferenceNote" in script
    assert "PT_saveGroupReferenceNote" in script
    assert 'response.status === 202' in script
    assert 'new IntersectionObserver' in script
    assert 'X-DTM-Thumbnail-Priority' in script
    assert 'Preview still preparing' in script
    assert 'PT_retryGalleryPhoto' in script
    assert '24_000' in script
    assert 'response.status === 202' in script
    assert 'Downloading full-resolution photo… Saving it locally for next time.' in script
    assert '<button type="button" class="photo-thumbnail-retry"' not in script
    assert '/api/photo-gallery/cache-status' in api_script
    assert '/api/photo-gallery/cache-prepare' in api_script
    assert 'Preparing photos ${ready}/${total}${failed ?' in api_script
    assert "Checking for new photos" in api_script
    assert "Finding app photos" not in api_script
    assert 'photo${failed === 1 ? "" : "s"} will retry when opened.' in api_script
    assert 'Downloading full-resolution photo' in api_script
    assert 'id="photo-cache-progress-panel"' in html
    assert 'data-completed-photo-action' in script
    assert 'presence_only: true' in script
    assert 'if (result?.ok) applyPresence(result.presence || {});' in script
    assert '_ptHasCompletedBuild' not in build_script
    assert 'Finalize design' in build_script
    assert '_ptShowFinalizationError' in build_script
    assert 'invalidFields[0]?.focus()' in build_script
    assert '.build-finalization-error{' in styles
    assert 'z-index:2000' in styles
    assert 'statusEl = options.statusEl || $("proj-action-status")' in build_script
    assert "This finalized design already has a PDF in Shop Documents." in build_script
    assert "/shop-publication/republish" in build_script


def test_existing_vehicle_metadata_is_editable_but_not_used_by_unit_labels():
    ui_root = Path(__file__).parents[1] / "src" / "dtm_buildsheet" / "ui"
    html = (ui_root / "index.html").read_text(encoding="utf-8")
    state = (ui_root / "js" / "projects" / "state.js").read_text(encoding="utf-8")
    modal = (ui_root / "js" / "projects" / "individual_modal.js").read_text(encoding="utf-8")

    assert "Existing / trade-in vehicle" in html
    assert "Existing / replaced vehicle (optional)" in state
    assert "ind-edit-existing-unit-number" in html
    assert "ind-edit-existing-unit-number" in modal
    assert "ind-edit-existing-vin" in html
    assert "ind-edit-existing-year" in html
    assert "ind-edit-existing-model" in html
    assert "ind?.unit_number || ind?.existing_unit_number" not in state


# ── view metadata helper ──────────────────────────────────────────────────────

def test_view_metadata_from_config():
    vehicle_config = {
        "view_order": ["front", "side", "internal.console"],
        "views": {
            "front":            {"label": "Front", "category": "external"},
            "side":             {"label": "Side",  "category": "external"},
            "internal.console": {"label": "Console", "category": "internal"},
        },
    }
    order, meta = _view_metadata(vehicle_config)
    assert order == ["front", "side", "internal.console"]
    assert meta["front"]["label"]    == "Front"
    assert meta["front"]["category"] == "external"
    assert meta["internal.console"]["label"]    == "Console"
    assert meta["internal.console"]["category"] == "internal"


def test_view_metadata_fallback_when_no_view_order():
    vehicle_config = {
        "views": {
            "front": {"label": "Front", "category": "external"},
        }
    }
    order, meta = _view_metadata(vehicle_config)
    assert order == _FALLBACK_VIEW_ORDER


def test_view_metadata_label_from_key_when_missing():
    vehicle_config = {
        "view_order": ["internal.cargo"],
        "views": {
            "internal.cargo": {"category": "internal"},
        },
    }
    _, meta = _view_metadata(vehicle_config)
    # dot replaced, title-cased
    assert meta["internal.cargo"]["label"] == "Internal Cargo"


def test_view_metadata_empty_vehicle_config():
    order, meta = _view_metadata({})
    assert order == _FALLBACK_VIEW_ORDER
    # fallback produces default entries for each view in the fallback order
    for v in _FALLBACK_VIEW_ORDER:
        assert v in meta
        assert meta[v]["category"] == "external"  # default when key absent from view_map


# ── vehicle_layouts.json schema validation ────────────────────────────────────

class TestVehicleLayoutsSchema:
    BASE = {
        "schema_version": 5,
        "vehicles": {
            "TEST": {
                "view_order": ["front", "internal.console"],
                "views": {
                    "front": {
                        "label":         "Front",
                        "category":      "external",
                        "legend_layout": "standard",
                        "logo_position": "top-right",
                        "coord_space":   "relative_image",
                        "locations":     {},
                    },
                    "internal.console": {
                        "label":         "Console",
                        "category":      "internal",
                        "legend_layout": "standard",
                        "logo_position": "top-right",
                        "coord_space":   "relative_image",
                        "locations":     {},
                    },
                },
            }
        },
    }

    def _validate(self, data: dict) -> dict:
        return validate_config_payload("vehicle_layouts.json", data)

    def test_valid_passes(self):
        result = self._validate(self.BASE)
        assert "vehicles" in result

    def test_invalid_category_raises(self):
        bad = json.loads(json.dumps(self.BASE))
        bad["vehicles"]["TEST"]["views"]["front"]["category"] = "bogus"
        with pytest.raises(ValueError, match="category"):
            self._validate(bad)

    def test_invalid_legend_layout_raises(self):
        bad = json.loads(json.dumps(self.BASE))
        bad["vehicles"]["TEST"]["views"]["front"]["legend_layout"] = "columns"
        with pytest.raises(ValueError, match="legend_layout"):
            self._validate(bad)

    def test_invalid_logo_position_raises(self):
        bad = json.loads(json.dumps(self.BASE))
        bad["vehicles"]["TEST"]["views"]["front"]["logo_position"] = "center"
        with pytest.raises(ValueError, match="logo_position"):
            self._validate(bad)

    def test_view_order_unknown_view_raises(self):
        bad = json.loads(json.dumps(self.BASE))
        bad["vehicles"]["TEST"]["view_order"].append("nonexistent")
        with pytest.raises(ValueError, match="view_order"):
            self._validate(bad)

    def test_view_order_non_list_raises(self):
        bad = json.loads(json.dumps(self.BASE))
        bad["vehicles"]["TEST"]["view_order"] = "front"
        with pytest.raises(ValueError, match="view_order"):
            self._validate(bad)

    def test_optional_fields_not_required(self):
        minimal = {
            "schema_version": 5,
            "vehicles": {
                "BARE": {
                    "views": {
                        "front": {
                            "coord_space": "relative_image",
                            "locations":   {},
                        }
                    }
                }
            },
        }
        result = self._validate(minimal)
        assert "vehicles" in result

    def test_placeholder_layout_source_expands_without_copying_raw_geometry(self):
        data = {
            "vehicles": {
                "BASE": {
                    "view_order": ["front"],
                    "views": {"front": {"locations": {}}},
                    "fixtures": {"fixture": {}},
                },
                "NEW MODEL": {
                    "layout_source": "BASE",
                    "placeholder": True,
                    "aliases": ["New Model"],
                },
            },
        }
        result = self._validate(data)
        assert result["vehicles"]["NEW MODEL"]["views"] == result["vehicles"]["BASE"]["views"]
        assert result["vehicles"]["NEW MODEL"]["views"] is not result["vehicles"]["BASE"]["views"]
        assert resolve_vehicle_type("New Model", result) == "NEW MODEL"

    def test_placeholder_layout_source_cycle_is_rejected(self):
        data = {"vehicles": {
            "A": {"layout_source": "B"},
            "B": {"layout_source": "A"},
        }}
        with pytest.raises(ValueError, match="cycle"):
            self._validate(data)

    def test_older_shared_layout_file_forward_merges_historical_placeholders(self):
        migrated = migrate("vehicle_layouts.json", {"vehicles": {
            "PIU": {"views": {"front": {"locations": {}}}},
            "F-150": {"views": {"front": {"locations": {}}}},
        }})
        assert migrated["vehicles"]["MACH-E"]["layout_source"] == "PIU"
        assert migrated["vehicles"]["SILVERADO 3500"]["layout_source"] == "F-150"

    def test_older_user_created_placeholder_gains_metadata_stubs_without_artwork(self):
        migrated = migrate("vehicle_layouts.json", {"vehicles": {
            "CUSTOM": {
                "make": "Example",
                "model": "Vehicle",
                "placeholder": True,
                "fixtures": {},
                "views": {
                    name: {"locations": {}, "logo_position": "top-right"}
                    for name in ("front", "side", "top", "rear")
                },
                "view_order": ["front", "side", "top", "rear"],
            },
        }})
        vehicle = migrated["vehicles"]["CUSTOM"]

        assert vehicle["fixtures"] == {}
        assert vehicle["views"]["side"]["logo_position"] == "bottom"
        assert vehicle["views"]["top"]["logo_position"] == "bottom"
        assert vehicle["views"]["internal.console"]["category"] == "internal"
        assert vehicle["view_order"][-3:] == [
            "internal.console", "internal.cargo", "internal.rear_seat",
        ]


# ── bundled vehicle_layouts.json has correct new fields ───────────────────────

class TestBundledVehicleLayouts:
    @pytest.fixture(autouse=True)
    def _load(self, config):
        self.layouts = config.vehicle_layouts

    def test_all_vehicles_have_view_order(self):
        for vtype, vehicle in self.layouts["vehicles"].items():
            assert "view_order" in vehicle, f"{vtype} missing view_order"

    def test_external_views_have_category(self):
        for vtype, vehicle in self.layouts["vehicles"].items():
            for vname in ["front", "side", "top", "rear"]:
                view = vehicle["views"].get(vname, {})
                assert view.get("category") == "external", (
                    f"{vtype}/{vname} should have category=external"
                )

    def test_external_views_have_label(self):
        for vtype, vehicle in self.layouts["vehicles"].items():
            for vname in ["front", "side", "top", "rear"]:
                view = vehicle["views"].get(vname, {})
                assert view.get("label"), f"{vtype}/{vname} missing label"

    def test_internal_view_stubs_present(self):
        for vtype, vehicle in self.layouts["vehicles"].items():
            for iv in ["internal.console", "internal.cargo", "internal.rear_seat"]:
                assert iv in vehicle["views"], f"{vtype} missing stub for {iv}"
                view = vehicle["views"][iv]
                assert view.get("category") == "internal"

    def test_side_top_have_grid_legend_layout(self):
        for vtype, vehicle in self.layouts["vehicles"].items():
            for vname in ["side", "top"]:
                view = vehicle["views"].get(vname, {})
                assert view.get("legend_layout") == "grid", (
                    f"{vtype}/{vname} should have legend_layout=grid"
                )

    def test_concrete_historical_models_are_assignable_placeholders(self):
        expected = {
            "BLAZER EV", "EXPEDITION", "F-150 LIGHTNING", "F-550", "HARLEY",
            "JEEP", "MACH-E", "RAM 1500", "SILVERADO", "SILVERADO 3500", "VAN",
        }
        assert expected <= set(self.layouts["vehicles"])
        assert all(self.layouts["vehicles"][key]["placeholder"] for key in expected)
        assert resolve_vehicle_type("3500", self.layouts) == "SILVERADO 3500"
        assert resolve_vehicle_type("Durango", self.layouts) == "DURANGO"
        assert resolve_vehicle_type("Vehicle", self.layouts) == "Vehicle"
        assert resolve_vehicle_type("Tahoe & Silverado", self.layouts) == "Tahoe & Silverado"

    def test_front_rear_have_standard_legend_layout(self):
        for vtype, vehicle in self.layouts["vehicles"].items():
            for vname in ["front", "rear"]:
                view = vehicle["views"].get(vname, {})
                assert view.get("legend_layout") == "standard", (
                    f"{vtype}/{vname} should have legend_layout=standard"
                )

    def test_side_top_have_logo_position_bottom(self):
        for vtype, vehicle in self.layouts["vehicles"].items():
            for vname in ["side", "top"]:
                view = vehicle["views"].get(vname, {})
                assert view.get("logo_position") == "bottom", (
                    f"{vtype}/{vname} should have logo_position=bottom"
                )

    def test_view_order_contains_all_external_views(self):
        external = {"front", "side", "top", "rear"}
        for vtype, vehicle in self.layouts["vehicles"].items():
            view_order = vehicle.get("view_order", [])
            assert external.issubset(set(view_order)), (
                f"{vtype} view_order missing some external views"
            )

    def test_view_order_contains_internal_stubs(self):
        internal = {"internal.console", "internal.cargo", "internal.rear_seat"}
        for vtype, vehicle in self.layouts["vehicles"].items():
            view_order = vehicle.get("view_order", [])
            assert internal.issubset(set(view_order)), (
                f"{vtype} view_order missing some internal views"
            )

    def test_external_views_precede_internal_in_order(self):
        """External views should all come before internal views in view_order."""
        for vtype, vehicle in self.layouts["vehicles"].items():
            view_order = vehicle.get("view_order", [])
            view_map = vehicle.get("views", {})
            categories = [view_map.get(v, {}).get("category", "external") for v in view_order]
            # Once we see "internal", we should not see "external" again
            seen_internal = False
            for cat in categories:
                if cat == "internal":
                    seen_internal = True
                elif seen_internal:
                    pytest.fail(f"{vtype}: external view after internal in view_order")


# ── render_ppt uses config-driven view list ───────────────────────────────────

def test_load_vehicle_view_config_returns_external_only(tmp_path):
    from dtm_buildsheet.render_ppt import _load_vehicle_view_config

    cfg = {
        "schema_version": 5,
        "vehicles": {
            "PIU": {
                "view_order": ["front", "side", "internal.console"],
                "views": {
                    "front":            {"category": "external", "locations": {}},
                    "side":             {"category": "external", "locations": {}},
                    "internal.console": {"category": "internal", "locations": {}},
                },
            }
        },
    }
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "vehicle_layouts.json").write_text(json.dumps(cfg), encoding="utf-8")

    paths = SimpleNamespace(workspace_config_dir=config_dir)
    external, view_map = _load_vehicle_view_config("PIU", paths)

    assert external == ["front", "side"], "should only return external views"
    assert "internal.console" not in external
    assert "internal.console" in view_map


def test_load_vehicle_view_config_fallback_on_missing_file(tmp_path):
    from dtm_buildsheet.render_ppt import _load_vehicle_view_config, _LEGACY_VIEWS

    paths = SimpleNamespace(workspace_config_dir=tmp_path)  # no file
    external, view_map = _load_vehicle_view_config("PIU", paths)

    assert external == list(_LEGACY_VIEWS)
    assert view_map == {}


def test_load_vehicle_view_config_fallback_on_unknown_vehicle(tmp_path):
    from dtm_buildsheet.render_ppt import _load_vehicle_view_config, _LEGACY_VIEWS

    cfg = {"schema_version": 5, "vehicles": {}}
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "vehicle_layouts.json").write_text(json.dumps(cfg), encoding="utf-8")

    paths = SimpleNamespace(workspace_config_dir=config_dir)
    external, view_map = _load_vehicle_view_config("UNKNOWN", paths)

    assert external == list(_LEGACY_VIEWS)
