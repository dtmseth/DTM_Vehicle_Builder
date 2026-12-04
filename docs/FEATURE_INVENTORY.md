# DTM Vehicle Builder — Feature Inventory

This document inventories major features and non-obvious rules. It includes the workbook-era
compatibility path as well as the current GUI workflow.

Last updated: 2026-09-03 (production v3.5.0)

> **Authority note:** `CURRENT_STATE.md` is authoritative for release status and current test
> totals. `PARTS_DB_AND_PICKER.md`, `QUICKBOOKS.md`, `PROJECT_WORKFLOW.md`, and `UI_STRUCTURE.md` are
> the detailed current contracts for those systems. The legacy catalog/workbook sections below
> document the supported compatibility adapter; they are not permission to add new canonical data
> to `part_catalog.json`, `parts_library.json`, or `workbook_rules.json`.

---

## Table of Contents

1. [Data Flow Overview](#data-flow-overview)
2. [Excel Input Parsing](#excel-input-parsing)
3. [Project Metadata](#project-metadata)
4. [Part Catalog Rules](#part-catalog-rules)
5. [Build Planning (Planner)](#build-planning-planner)
6. [Color Resolution](#color-resolution)
7. [Placement Patterns & Geometry](#placement-patterns--geometry)
8. [Slot Roles](#slot-roles)
9. [Quantity Rules](#quantity-rules)
10. [Co-Part Rules](#co-part-rules)
11. [Model Remaps](#model-remaps)
12. [Asset Resolution](#asset-resolution)
13. [Fixture vs Location Parts](#fixture-vs-location-parts)
14. [PowerPoint Output](#powerpoint-output)
15. [Excel Template Generation](#excel-template-generation)
16. [Config System](#config-system)
17. [Project Manager](#project-manager)
18. [Agency Database](#agency-database)
19. [Sales Rep Database](#sales-rep-database)
20. [Preset Manager](#preset-manager)
21. [Embedded Build Editor](#embedded-build-editor)
22. [GUI HTTP Server & API Routes](#gui-http-server--api-routes)
23. [Asset Upload & Management](#asset-upload--management)
24. [String Normalization](#string-normalization)
25. [Warning System](#warning-system)
26. [Canonical Parts and Picker](#canonical-parts-and-picker)
27. [SharePoint Collaboration and Export Split](#sharepoint-collaboration-and-export-split)
28. [QuickBooks Project and Estimate Workflow](#quickbooks-project-and-estimate-workflow)
29. [Vehicle Design Finalization](#vehicle-design-finalization)
30. [Canonical Supply Model](#canonical-supply-model)
31. [v3.4.0 Build and Output Behavior](#v340-build-and-output-behavior)

---

## Data Flow Overview

```
Excel Workbook (.xlsx)          GUI BuildDraft
        ↓  inputs/excel_reader.py     ↓  inputs/gui_entry.py
                        ProjectInput
                                ↓  planning/planner.py
                             BuildPlan
                                ↓  render_ppt.py  (consumes AppPaths)
                        Output .pptx + .md summary
```

`config/loader.py` assembles the active workspace config from the JSON config files and passes it to the planner. `generator.py` orchestrates the full pipeline from a file path.

---

## Excel Input Parsing

**Module**: `input_reader.py`

### Header Detection
- Scans rows 1 through `max_row` searching for a row whose first non-empty cell normalizes to contain `"part"` (case-insensitive, whitespace-collapsed).
- All subsequent rows are treated as data rows.

### Row Skipping Rules
A row is silently skipped if:
- The normalized part name is blank after stripping.
- The name is all-uppercase AND no other part fields contain data (section-header pattern used in some workbooks).
- Every relevant column is empty.

### Column Resolution
Each logical column (Manufacturer, Location, Color, etc.) has a list of known header variants tried in order. If none match, a hardcoded fallback column index is used.

### Include/Exclude Column
- Blank, `None`, or empty string → **included** (default is yes).
- `"n"`, `"no"`, `"false"`, `"0"`, `"off"` (any case) → **excluded**.
- Any other truthy value → included.

### Notes Sheet
- Sheet named `"Notes"` is optional.
- Rows 2+ are read; column 2 is the text value (column 1 is ignored).

### PartInput Fields
| Field | Source Column | Notes |
|---|---|---|
| `name` | Part | Normalized via `canonical_name()` |
| `include` | ✓ | Defaults to True |
| `new_or_used` | New/Used | Legacy compatibility input; normalized to canonical supply fields |
| `source` | Source | Legacy compatibility input; preserved as `customer_source` |
| `supply_type` | (none in base template) | Canonical `new` or `customer_supplied` |
| `customer_condition` | (none in base template) | Canonical blank, `new`, or `used` |
| `customer_source` | (none in base template) | Required for newly edited customer-supplied/used data |
| `manufacturer` | Manufacturer | Stored as-is |
| `part_number` | Model/Part# | Stored as-is |
| `location` | Location | Stored as-is |
| `raw_color` | Color | Stored as-is |
| `quantity` | Qty | `int()` parse; 0 on failure |
| `lens` | Lens | Stored as-is |
| `notes` | Notes | Stored as-is |
| `explicit_color_profile` | (none in base template) | Can be added to extended templates |
| `driver_color` | (none in base template) | Used with specify_palette |
| `passenger_color` | (none in base template) | Used with specify_palette |
| `center_color` | (none in base template) | Used with specify_palette |

---

## Project Metadata

**Module**: `input_reader.py`

### Vehicle Type Detection
Priority order (first match wins):
1. If model field contains `"PIU"` or `"UTILITY"` → `"PIU"`
2. If model field contains `"TAHOE"` → `"TAHOE"`
3. If model field contains `"DURANGO"` → `"DURANGO"`
4. If model field contains `"CHARGER"` → `"CHARGER"`
5. First 24 characters of model, uppercased, spaces replaced with underscores.
6. Fallback: `"UNKNOWN"`

Matching is case-insensitive substring.

### ProjectID Generation
Priority chain: `QuoteNumber` → `Agency` → `"PROJECT"`

The chosen value is passed through `safe_project_id()`:
- Strips all characters except `[A-Za-z0-9._-]`
- Truncates to 80 characters
- Returns `"PROJECT"` if result is empty

### Info Dict Keys
`agency`, `contact`, `vin`, `VehicleType`, `ProjectID`, `quote_number`, `vehicle_year`, `vehicle_make`, `vehicle_model`, `vehicle_color`, `new_or_existing`

---

## Part Catalog Rules

**Config file**: `part_catalog.json` → validated by `config_validation.py`

### Lookup
Parts are indexed two ways in `ConfigBundle`:
- `parts_by_name`: `display_name.upper()` and all aliases (uppercased) → spec dict
- `parts_by_id`: `part_id` → spec dict

During planning, a `PartInput.name` is looked up in `parts_by_name`. If not found, the part is skipped with a warning.

### Part Spec Fields
| Field | Type | Description |
|---|---|---|
| `part_id` | str | Unique identifier |
| `display_name` | str | User-visible label; also used as first alias |
| `category` | str | `"equipment"`, `"warning_light"`, `"appearance_note"`, etc. |
| `render_kind` | str | `"equipment"`, `"light"`, `"bar"`, `"none"` |
| `asset_key` | str | Key into `asset_manifest.equipment_assets`; defaults to `part_id` |
| `is_fixture` | bool | If true, location comes from `vehicle_layouts.fixtures`, not user input |
| `diagram` | bool | Whether to place on diagram slides |
| `default_views` | list[str] | Views where this part renders by default |
| `render_quantity_policy` | str | `"location_slots"`, `"single_per_line"`, `"quantity_as_slots"` |
| `quantity_rules` | list | Per-qty overrides for pattern/slot_count/slot_indices |
| `co_part_rules` | list | Conditional behavior based on presence of another part |
| `model_remaps` | dict | Swap to different part spec when part_number matches |
| `location_asset_rules` | dict | Use different asset key for specific location keys |
| `accessory_of` | str or list[str] | Parent part(s) for nested legend display |
| `aliases` | list[str] | Alternative lookup names (display_name is always included) |
| `size_per_view` | dict | `{view: {w, h}}` in inches; overrides manifest defaults |
| `group_shapes` | bool | Treat all slots as uniform color |
| `default_location_key` | str | Fallback if user doesn't specify location |
| `default_color_profile` | str | Fallback color profile ID |
| `conditions` | dict | Metadata only (e.g., `template_section`) |

---

## Build Planning (Planner)

**Module**: `planner.py`

The planner iterates over all included `PartInput` objects and, for each, produces a `PlannedPart` with one or more `PlannedPlacement` objects (one per view per location).

### Steps per Part
1. Look up spec in `parts_by_name`.
2. Apply **model remaps** — may swap to a different part spec.
3. Apply **co-part rules** — may skip, change asset, pattern, or side.
4. Resolve **color profile**.
5. Resolve **quantity rules** → overrides for pattern/slot_count/slot_indices.
6. For each view in `spec.default_views`:
   a. Resolve location → coordinates from `vehicle_layouts`.
   b. Determine `size_class` from `asset_manifest.part_number_size_rules`.
   c. Resolve **asset path** per slot role.
   d. Build `RenderInstance` objects.
   e. Emit `PlannedPlacement`.

### Present Part Names Set
Used for co-part rule matching. For each part, the set is built from:
- `part.name`
- `canonical_name(part.name).upper()`
- `part.part_number`
- `canonical_name(part.part_number).upper()`

All four forms are tried. This lets co-part rules match by display name or model number.

---

## Color Resolution

**Module**: `planner.py` → `_resolve_profile()`

Returns `(profile_id, color_token)`. Resolution order:

1. **Explicit profile**: If `explicit_color_profile` is set and found in `color_profiles` → use it, token = `""`.
2. **Preset map**: Matches on `raw_color` (case-insensitive):
   - `"blue"` → `("legacy_uniform", "blue")`
   - `"white"` → `("legacy_uniform", "white")`
   - `"amber"` → `("legacy_uniform", "amber")`
   - `"red/blue"` → `("legacy_uniform", "red-blue")`
   - `"red and blue"` → `("duo_r_b", "")`
   - `"red/white blue/white"` → `("std_duo_rb_w", "")`
   - `"red/amber blue/amber"` → `("duo_ra_ba", "")`
   - `"single color (specify)"` → `("specify_palette", "single")`
   - `"dual color (specify)"` → `("specify_palette", "duo")`
   - `"tri color (specify)"` → `("specify_palette", "trio")`
3. **Specify palette**: If profile is `specify_palette`, check `part.notes` for a named preset or legacy alias. User must also have filled `driver_color`, `passenger_color`, `center_color` — no automatic fallback.
4. **Custom colors**: If any of `driver_color`, `passenger_color`, `center_color` are filled → `("custom", "")`.
5. **Legacy alias**: Check `raw_color` against `legacy_color_aliases` in manifest.
6. **Token check**: If `raw_color` is in `light_color_tokens` → `("legacy_uniform", raw_color)`.
7. **Default profile**: Use `spec.default_color_profile` if set.
8. **Fallback**: `("none", raw_color)`.

### Color Profiles
Defined in `asset_manifest.json → color_profiles`. Each profile maps slot roles to color tokens:
```json
{
  "label": "Std Duo RB/W",
  "slot_tokens": {
    "driver": "red-white",
    "passenger": "blue-white",
    "center": "red-blue-white",
    "default": "red-blue-white"
  }
}
```
The `"default"` key is the fallback when the slot role has no explicit entry.

---

## Placement Patterns & Geometry

**Module**: `planner.py`, `render_ppt.py`

Patterns are defined per-location in `vehicle_layouts.json` and can be overridden by quantity rules or co-part rules.

| Pattern | Description |
|---|---|
| `"single"` | One icon at the anchor point |
| `"horizontal"` | N icons spread left-to-right |
| `"mirror"` | Icons split symmetrically around center: left half on driver side, right half on passenger side |
| `"vertical"` | N icons stacked top-to-bottom |

### Coordinates
- `x`, `y`: Normalized 0–1 (fraction of vehicle image width/height) when `units = "relative_image"`.
- `h_spacing`, `v_spacing`: Gap between icons.
- `h_spacing_units`: `"relative_image"` or `"icon_width"` (fraction of icon width).

### Transforms
| Field | Description |
|---|---|
| `rotation` | Degrees clockwise |
| `flip_h` | Horizontal flip |
| `flip_v` | Vertical flip |
| `flip_mirrored_h` | Applies `flip_h` only to mirrored (right-side) slots |

### Anchor Snap Rule
When a co-part rule forces `pattern="single"` on a mirror location that has no `forced_side`, the anchor x is snapped to `0.5` (center of vehicle image). This prevents the icon from appearing offset at the original mirror anchor.

### Slot Indices
When set, only the specified slot indices are rendered, but `position_slot_count` reflects the full array size. This allows, for example, rendering slots 1 and 3 out of a 5-slot array at their naturally-spaced positions without recomputing coordinates.

### Size Override Merge
Three layers (later wins on conflict):
1. Manifest library defaults (`lib_size_per_view`)
2. Catalog `size_per_view`
3. Per-model catalog `size_per_view` (from model remaps or library)

---

## Slot Roles

**Module**: `planner.py` → `_build_slot_roles()`

Slot roles are identifiers used to look up the correct color token in a color profile.

| Role | Meaning |
|---|---|
| `"driver"` | Left/driver side slot |
| `"passenger"` | Right/passenger side slot |
| `"center"` | Middle slot |
| `"slot_1"`, `"slot_2"`, ... | Positional (vertical pattern) |
| `"uniform"` | Sentinel — always uses `"default"` color token; ignores profile |
| `"negative_x"` | Driver-side in mirror pattern |
| `"positive_x"` | Passenger-side in mirror pattern |

### Role Assignment Rules
- `group_shapes=True` OR `render_quantity_policy="quantity_as_slots"` → all slots get `"uniform"`.
- Pattern `"single"`: Role is `forced_side` if set, else the view's `default_slot_role`.
- Pattern `"mirror"` with qty=2: `[negative_x, positive_x]`. With qty>2: first half `negative_x`, second half `positive_x`.
- Pattern `"horizontal"`: Slots left of middle index → `negative_x`; right of middle → `positive_x`; exact middle → `center`.
- Pattern `"vertical"`: `[slot_1, slot_2, ...]`.
- `forced_side` on any pattern: overrides everything; forces `slot_count=1` with the given role.

---

## Quantity Rules

**Module**: `planner.py` → `_apply_quantity_rules()`

Defined in `part_catalog.json → quantity_rules` as a list of objects:
```json
[{"qty": 2, "pattern": "mirror", "slot_count": 2}]
```

- Matched by exact integer value of `ordered_quantity`.
- Return overrides: `pattern`, `slot_count`, `slot_indices`.
- Only the first matching rule applies.

### Quantity Policy Modes
| Mode | Behavior |
|---|---|
| `"location_slots"` | `slot_count` comes from location definition. If user qty differs → warning. |
| `"single_per_line"` | Always `slot_count=1`. If user qty > 1 → warning. |
| `"quantity_as_slots"` | `slot_count = max(1, ordered_quantity)`. Also sets `group_shapes=True`. |

---

## Co-Part Rules

**Module**: `planner.py` → `_apply_co_part_rules()`

Defined in `part_catalog.json → co_part_rules` as a list of objects:
```json
[{
  "co_part": "Other Part Name",
  "if_present": {"pattern": "single", "side": "driver"},
  "if_absent": {"skip": true}
}]
```

- `co_part` is matched against the present-part-names set (see [Build Planning](#build-planning-planner)).
- The matching branch (`if_present` or `if_absent`) can include:
  - `skip: true` — suppress this part entirely.
  - `asset_key` — use a different image asset.
  - `pattern` — override the layout pattern.
  - `side` — force a specific slot role.
- Rules are applied once per part (view-agnostic).
- Only the first matching rule in the list is applied.

---

## Model Remaps

**Module**: `planner.py`

Defined in `part_catalog.json → model_remaps` as:
```json
{"SOME_MODEL_KEY": "other_part_id"}
```

- If `part.part_number` matches a key (case-insensitive), the entire spec is swapped to the target `part_id`.
- Silently changes rendering spec mid-plan with no warning emitted.
- Used for parts that share a display name but have different rendering specs by model number.

---

## Asset Resolution

**Module**: `planner.py` → `_resolve_asset_path()`

### Equipment / Bar Parts
- Looks up `asset_key` in `asset_manifest.equipment_assets[view]`.
- Falls back to `asset_manifest.placeholder_assets[view]`.
- `location_asset_rules` in the spec can override `asset_key` per location.

### Light Parts
- Filename constructed from `asset_manifest.light_icon_rule.filename_pattern`.
- Template variables: `{color_token}` and `{orientation}`.
- Example: `"sm_{color_token}_{orientation}.png"` → `"sm_red-blue_h.png"`.
- File expected in `workspace_assets_dir / light_icon_rule.subfolder /`.

### Size Class
Determined by `_size_class_for_part()`:
1. Exact `part_number` match in `asset_manifest.part_number_size_rules`.
2. Substring match: `part_number.upper()` contains rule key.
3. Default: `"sm"`.

Size class prefixes the color token in light filenames (e.g., `"sm_"` vs `"lg_"`).

---

## Fixture vs Location Parts

**Module**: `planner.py`, `vehicle_layouts.json`

### Fixture Parts (`is_fixture: true`)
- Location coordinates come from `vehicle_layouts.vehicles[VehicleType].fixtures[part_id][view]`.
- The user's `location` field is **ignored**.
- If the fixture entry is missing for the current vehicle type or view, the view is skipped.

### Non-Fixture Parts
- Location comes from the user's `location` field, normalized to uppercase via `canonical_name()`.
- If blank, `spec.default_location_key` is used.
- The location key is looked up in `vehicle_layouts.vehicles[VehicleType].views[view].locations`.
- If the location key is not found, the part is unplaced for that view with a warning.

---

## PowerPoint Output

**Module**: `render_ppt.py`, `ppt_helpers.py`

### Slide Structure (fixed section order)
| Order | Slide | Description |
|---|---|---|
| 1 | Cover | Agency, contact, VIN, logo, vehicle image |
| 2 | Vehicle views | Front, side, top, and rear diagrams with icons |
| 3 | Parts Manifest | Tabular shop part list (may be multiple slides) |
| 4 | Build Notes | Project notes, installation notes, and delivery requirements |

Manifest slides are built dynamically and inserted after the four vehicle-view slots, immediately
before the build-notes page.

### Rendering per View Slide
1. Place vehicle background image.
2. For each `PlannedPlacement` in the view:
   - Compute `slot_positions` from pattern, anchor, spacing.
   - For each slot, add icon picture at computed position and size.
   - Apply transforms (rotation, flip_h, flip_v, flip_mirrored_h).
   - If `behind_vehicle=True`, move shape behind vehicle image in XML.
   - If `group_shapes=True`, group all slot shapes together.
3. Place `specify_palette` swatch if applicable.
4. Place legend grid (placed parts) and unplaced legend.

### Legend
- Parts with placements appear in the placed legend per view.
- Parts without placements appear in the unplaced legend.
- `accessory_of` creates indented child entries under parent parts.

### Footer
Applied to every slide: project metadata text bar at bottom.

### Logo Placement
- Cover slide: large logo.
- View slides with left-side vehicle image: logo at bottom.
- View slides with centered vehicle image: logo at default position.

---

## Excel Template Generation

**Module**: `template_builder.py`

### Column Layout
| Column | Header | Width |
|---|---|---|
| A | ✓ | 4 |
| B | Part | 30 |
| C | New/Used | 11 |
| D | Source | 13 |
| E | Manufacturer | 22 |
| F | Model/Part# | 20 |
| G | Location | 28 |
| H | Color | 20 |
| I | Qty | 8 |
| J | Lens | 22 |
| K | Notes | 32 |

### Template Structure
- **Rows 1–13**: Agency info, contact, VIN; vehicle type dropdown; new/existing vehicle fields.
- **Row 14**: Column header row (navy background).
- **Row 15+**: Part data rows from `workbook_rules.template_sections`, with alternating light-gray row backgrounds.

### Dropdown Sources
- **Vehicle Type**: All vehicle keys from `vehicle_layouts.vehicles`.
- **New/Used**: Fixed list `[NEW, USED, REUSED, N/A]`.
- **Manufacturer, Models, Location, Color, Qty, Lens**: Merged from `workbook_rules.part_rules` (authoritative) + `parts_library` entries (fallback). Deduplicated.

### Inline Dropdown Limit
If a combined option list exceeds 240 characters, it is truncated. This can silently drop options for parts with many variants.

### Dropdown Deduplication
Identical option sets are cached and the same `DataValidation` object is reused, which prevents Excel from creating redundant validation definitions.

---

## Config System

**Modules**: `config/loader.py`, `config/store.py`, `config/schemas.py`, `config/migrations.py`

### Config Files
| File | Purpose |
|---|---|
| `part_catalog.json` | Part specs, rendering rules |
| `vehicle_layouts.json` | Per-vehicle fixture coords and location definitions |
| `asset_manifest.json` | Equipment image keys, light filename rules, color profiles |
| `parts_library.json` | Manufacturer/model dropdown data |
| `workbook_rules.json` | Excel template sections and per-part dropdown overrides |
| `app_settings.json` | App-level settings (template save dir, etc.) |
| `project_options.json` | Project wizard dropdown lists (build types, brands) |
| `build_rules.json` | Dependency, incompatibility, vehicle/location compatibility, group, and preset rules |
| `parts_db.json` | Canonical picker/catalog hierarchy, SKU identity/prices, accessories, and type-level render metadata |
| `estimate_charges.json` | Labor/install-supplies presets and QuickBooks service-item names |
| `navigation_settings.json` | Shared list of top-level workspaces hidden from all users |

### Validation (`config/schemas.py`)
- All files must be JSON objects.
- `schema_version` is added (default 1) if missing.
- `part_catalog.json`: requires `"parts"` array; each entry needs `part_id`, `display_name`, `category`, `render_kind`, `default_views`; `display_name` is canonicalized and added to aliases.
- `vehicle_layouts.json`: requires `"vehicles"` object; all location keys normalized to UPPERCASE.
- `asset_manifest.json`: requires `"equipment_assets"`; `"placeholder_assets"` added if missing.
- `parts_library.json`: requires `"parts"` array; `compatible_types` entries canonicalized.
- `workbook_rules.json`: requires `"template_sections"`.
- `app_settings.json`: sets default `"template_save_dir": ""` if missing.
- `build_rules.json`: validates known rule groups, rule IDs, and severity values.
- `parts_db.json`: validates hierarchy references, locations, SKU/catalog fields, picker capabilities,
  accessories, and guided-system data.
- `estimate_charges.json`: validates charge categories, build-type defaults, and non-negative amounts.
- `navigation_settings.json`: accepts only known top-level workspace IDs and keeps Settings visible.

### Save Behavior
- Config saves write with 2-space indentation and a final newline.
- Saves go through validation first; invalid data is rejected.
- Template regeneration is triggered server-side by `app/services/config_service.py` after saves to template-feeding config files.

### Workspace vs Bundled
- Dev: workspace in `{repo}/workspace/`, resources in `src/dtm_buildsheet/resources/`.
- Bundled: workspace in `~/Library/Application Support/DTM Vehicle Builder` (Mac) or `%APPDATA%\DTM Vehicle Builder` (Windows).
- On first run, bundled defaults are copied to workspace. In cloud mode the shared SharePoint copy
  is authoritative and can replace the local mirror; use cloud-off mode for ordinary development.

---

## Project Manager

**Modules**: `domain/project_models.py`, `inputs/project_entry.py`, `app/services/project_service.py`, `app/routes/projects.py`, `ui/js/projects/` (split UI: `detail_builds.js`, `detail_overview.js`, `detail_edit.js`, `list.js`, `wizard.js`, etc.)

### Project Record Structure
Projects are stored as individual JSON files in `workspace/projects/{project_id}/project.json` and
mirrored to SharePoint as shared work records.

| Field | Type | Notes |
|---|---|---|
| `project_id` | str | Derived from agency/quote via `safe_project_id()` |
| `customer` | CustomerInfo | Agency name + agency_id + sales_rep_id + quote + year + notes |
| `preferences` | EquipmentPreferences | Lighting brand plus DUO/TRIO default, camera, bumper, cage, slick top, notes |
| `build_units` | list[BuildUnit] | Each unit group has a vehicle identity plus legacy-compatible layout ID, build type, quantity, preset, and individual list |
| `quote_numbers` | list[str] | Every quote/reference number associated with the single agency/build-year project |
| `reference_assets` | list[BuildReferenceAsset] | Portable Company/Shop source identities; zero assignments means an unassigned project photo, while new shop references use unit-group assignments (legacy project/individual assignments remain compatible) |
| `project_status` | str | `active`, `inactive`, or `completed`; controls the Projects status tab |
| `inactive_at` / `inactive_by` / `inactive_reason` | str | Optional stale-project context and audit projection |
| `completed_at` / `completed_by` | str | Completion audit projection |
| `reactivated_at` / `reactivated_by` | str | Latest return-to-Active audit projection |
| `project_lifecycle_history` | list[dict] | Full immutable Active/Inactive/Completed transition history |
| `created_at` / `updated_at` | str | ISO timestamps |

Each `IndividualUnit` within a `BuildUnit` carries its own `draft_id`, local output paths, QBO links,
finalization state, and exact Company/Shop folder/PDF/reference item IDs. `individual_id` is durable;
actual unit/VIN/name/folder text remains mutable display data. Optional replaced-vehicle year, make,
model, build type, unit, and VIN values are editable and appear only in the dedicated Existing
Vehicle output card; they never become current identity. Project saves preserve server-owned
folder/publication IDs, QBO links, generated outputs, and finalization state by stable unit IDs even
when a browser payload contains only editable fields. Older clients that omit replaced-vehicle keys
preserve them, while explicit empty keys clear them.

Past-photo imports are ordinary sparse projects/units for their actual agency and build year. They
persist only known fields and are marked completed at project level after their photo copy is
verified. The Completed tab organizes those records under Agency → Build Year and supports reopen.
Started, Active, Inactive, and Completed share one search control whose query is retained independently per
tab; completed search results automatically expand their matching Agency → Build Year branches.
Mark Inactive uses an in-app dialog with an optional reason so it remains reliable inside pywebview.
Started and Active rows show one derived workflow badge instead of another editable status. A partially
accepted project appears in both tabs with accepted and unaccepted counts; Operations shows and bulk-edits
only the vehicles belonging to the selected tab. Mark Inactive and
Delete live under a three-dot menu; Delete also removes that project's Operations records/history.
Inactive projects and their Operations history are retained but hidden from Operations until
reactivated. Active Operations adds All / Unscheduled / Scheduled subfilters, with Scheduled ordered
by Scheduled Week. At DTM is the green completed
Vehicle Availability state; Delivered is the last Final Finish state, and all vehicles reaching it
moves the project to Completed automatically.

The new-project wizard and existing-project editor share a guided Year / Make / Model / Package
picker backed by NHTSA vPIC and NHTSA Products data, with persistent quick choices for Ford PIU, Dodge Durango Pursuit,
Chevrolet Tahoe PPV, and the upcoming Dodge Charger PPV. Quick choices automatically move to a supported
model year when needed. The Year menu lists only next year and earlier to avoid clutter, while a typed future
project year through 2040 remains selectable and reuses the newest available model list. Current police-vehicle
lines remain available in those future years without waiting for catalog
confirmation. Quick choices apply the already-loaded police catalog entry without an external request.
An explicit **Unknown for now** choice stores a schema-valid unknown identity without inventing a
vehicle layout, so service work can be created before the make and model are known.
Common makes and maintained police models use the same canonical casing in shortcuts and
search results. PIU is represented as Ford's purpose-built Police Interceptor Utility
model rather than an Explorer package. All four controls use large searchable comboboxes with type-tagged results. Makes
without models in the newest applicable catalog year are omitted, and Package appears only for exact
year/make/model combinations with a maintained police or special-service offering. The
default make menu is limited to common car, truck, and SUV/MPV brands; broader NHTSA manufacturers
remain available through typed search and are tagged Motorcycle, Trailer, Bus, Low-speed vehicle,
Incomplete vehicle, Off-road vehicle, or Specialty as applicable. Automobile makes return only
passenger-car, truck, and SUV/MPV models. A maintained package overlay includes current and legacy police/special-service
variants. Custom categories cover snowmobiles, ATVs/UTVs, trailers, boats, and other equipment.
Every selection saves a richer `vehicle_identity` while retaining `vehicle_model` as the compatible
layout ID. Missing layouts are created as no-image `placeholder: true` entries and labeled
**Vehicle layout needed** until completed in Vehicle Manager. Full-width navy Unit Group bars make
the boundary between groups visible in both creation and editing views.

### Project Detail View
The project detail view centers the Overview/build-card workflow, with editing available from the
project controls and each configured vehicle opening its embedded build editor:

- **Overview**: read-only two-column layout (customer info card left, preferences card right), with
  fleet unit groups below. Individual-unit notes appear directly on their build cards with a two-line
  visual clamp; overflowing notes expose **Read more** and open the full instruction in a modal
  without opening the build editor.
- **Edit**: read-only by default; `[✏️ Edit]` button activates edit mode with full input fields. Save stays on the detail view; Cancel discards changes. The 4-step wizard (`#proj-editor`) is only for new projects.
- **Build actions**: the card title exposes build year, model, build type, and unit number and/or actual VIN
  last six. Actions are consolidated under **PDF Options**, **QuickBooks**, conditional completed-
  photo viewing, and **Folder options**; unit-group headers own reference-photo actions. Final
  Review remains separate and last. User-facing PowerPoint actions and configured/PPT/PDF/custom
  badges are absent. Individual units can open the manual QBO Project setup/link walkthrough before
  a draft exists, or verify/store/clear a read-only link to an existing QBO Estimate without
  changing QBO. **Connect existing estimate** is separate from the guarded **Update connected
  estimate** write action.
  Project actions use **Export / update all PDFs** plus batch QuickBooks options.
  Inside the build editor, **Build Actions** also exposes the guarded **Reset Build** action; it uses
  the same confirmation dialog as the manifest-header button and resets the draft to blank.
- **Build reference photos and project media**: the Project Overview shows one selectable **Project Media** gallery
  with assigned/unassigned states and notes, while the unit-group header and builder notes area open
  a thumbnail-card gallery with tags, inline note editing, multi-select removal, and a multi-select
  **Add photos** picker. Removing the last group assignment leaves the photo unassigned in the
  project. New project/individual assignments
  are hidden, while existing ones remain effective and visibly labeled as legacy. The source browser defaults to the current agency and the
  selected make/model/build type, while explicit agency and filter controls expose organized Company
  reference/video and Shop completed-photo folders from every app agency. Videos are Company-only
  project context. The year-level Company **Reference Photos & Videos** folder is the physical
  unassigned-photo inbox: opening that project reconciles direct OneDrive/SharePoint JPG/PNG uploads
  into Project Photos. Videos stay Company-only. Explicitly removed folder photos remain excluded
  until the user adds them again. Effective photos use adaptive orientation-aware appendix pages with
  assignment notes.
- **Direct durable uploads**: Project Media and exact-vehicle completed galleries accept multiple
  photos, videos, PDFs, Office documents, text/CSV, and ZIP files without a separate OneDrive or
  SharePoint step. Browser bytes first stream into app-owned local staging and then upload through
  bounded SharePoint upload-session chunks with per-file phase, byte, percentage, throughput, ETA,
  retry, and cancel reporting. Two cloud transfers may run concurrently while navigation remains
  available. Completed photos/videos go to the vehicle's **Completed Build Photos** folder;
  documents go to **Technician Files**; project documents go to the Company year folder's
  **Project Files**. HEIC/HEIF and WebP images are decoded locally, orientation-normalized, and
  written to SharePoint as verified JPEG files with `.jpg` names; the Apple-format original remains
  staging-only and is removed after completion. A native close guard offers **Close anyway** or
  **View upload status**; acknowledged cloud chunks and complete staged files recover safely on the
  next launch.
- **Photo galleries and folders**: Project Overview and the Projects Completed tab open project reference and
  completed galleries; unit-group headers own reference controls, and individual vehicle cards open
  only their completed media. Completed media scans only exact stored vehicle **Completed Build
  Photos** and **Technician Files** folders in the background; videos and documents open through an
  opaque process-local authorization token. The last authoritative actual-photo presence is cached locally for
  an immediate project paint while the folder refreshes. Reference assignments render immediately; thumbnails persist in a
  local source/eTag cache and full-resolution content hydrates on demand into a persistent local exact-media cache. Normalized thumbnails also
  use the app-managed Company Files `Settings/_DTM Photo Thumbnail Cache/v2` so another workstation
  can download the small JPEG rather than hydrating the original. Project Overview has a direct
  **Open project photos folder** action; **Folder options** retain
  exact Company/Shop navigation through local OneDrive when present, with SharePoint URL fallback.
  Portrait thumbnails use side letterboxing and regenerate from exact source bytes under a versioned
  cache. Completed-gallery thumbnail multi-select enables one **Use as Reference Photo(s)** action;
  its dialog chooses a destination project and optional unit group. Project-only reuse creates an
  unassigned project photo and group reuse assigns directly. The full-resolution viewer is view-only.
  The source browser overlays **Completed** on Shop photos, uses the canonical vehicle name as its
  main label, and drops path clutter. Project galleries add, assign, or remove selected metadata
  without deleting the source files.
- **Bounded photo loading**: four background workers prepare persistent display previews, six
  foreground workers promote currently visible previews, and three separate workers perform exact-source
  normalization/shared-cache publication only for visible cards requesting an upgrade. Startup compares a
  persisted saved-photo catalog fingerprint and skips preparation entirely when unchanged; it does
  not recursively scan all projects' completed-photo folders. The current project's external photo
  folders are refreshed when that project is viewed. Server and browser waits stay bounded, and the connection pill reports checking/display-ready progress with
  a progress bar. A card settles on a fast preview, an exact thumbnail, or Retry rather than spinning
  forever. Failed previews finish the batch and retry when opened. Closing the app cancels queued photo
  work, while already-running network stages are short-bounded. Full-resolution requests use a
  dedicated high-priority job; new thumbnail downloads yield, the viewer and connection pill show the
  active filename, and a successful original remains local for later opens. The shared normalized JPEG cache avoids
  regeneration on another workstation.
- **Shared exports**: PPTX is a local conversion artifact; new cloud uploads accept PDF only.
  Production uses the activated Company per-vehicle PDF path. The path uses the canonical card identity and moves an
  existing vehicle folder by stored item ID when readable naming changes.
- **Final sign-off**: the focused review includes an expandable checklist of every server-side
  check, with passed, warning, and blocking states shown individually before the build is locked.
  Advisory equipment checks cover front/side/rear warning, siren/controller relationships,
  CenCom Core ScanPort/CANPORT, slick-top photo eye and primary light-bar coverage, docking-station
  motion, radio, camera, expansion module, and Patrol radar/front/rear partitions. Every warning
  requires a short acknowledgement; only a missing or stale PDF blocks finalization.
- **Estimate Additional charges**: the per-vehicle QuickBooks review requires an installation-labor
  total and install-supplies total, offers Patrol/Undercover/Admin/Custom presets, permits an
  optional delivery fee, and automatically adds a 4% card fee without compounding the fee on
  itself. Settings → Projects owns the shared per-build defaults.

### Create Draft Flow
`POST /api/project/{project_id}/unit/{unit_id}/create-draft` — creates a new `BuildDraft` from the unit's preset (if assigned) and returns the draft_id. This wires the unit to the draft system. Individual units use a parallel endpoint that includes the `individual_id` segment.

---

## Agency Database

**Modules**: `domain/agency_models.py`, `app/services/agency_service.py`, `app/routes/agencies.py`, `ui/js/settings/agencies.js`

### Storage
Agencies use per-record storage under `workspace/agencies/{agency_id}.json` and direct-mirror to
SharePoint. The old monolithic `agencies.json` is migration input only.

### AgencyRecord Fields
| Field | Notes |
|---|---|
| `agency_id` | UUID |
| `name` | Canonical name, e.g. "St. Cloud PD" |
| `abbreviation` | Editable path/name identity; defaults from initials, a county-sheriff county name, or an explicit acronym |
| `contact_name` | Optional |
| `contact_info` | Optional phone/email fields |
| `customer_since` | Free text year / best guess |
| `default_preferences` | Equipment defaults copied into new projects |
| `pricing_overrides` | Sparse manufacturer discounts that prefill the estimate modal's optional Custom pricing; estimates still default to Retail |
| `qb_customer_id` | Company-local QuickBooks Customer ID |
| `created_at` / `updated_at` | ISO timestamps |

### Fuzzy Search
`handle_search_agencies(query, paths)`:
1. Normalizes query: lowercase, strip punctuation.
2. Expands abbreviations: `pd` → `police department`, `so` → `sheriff's office`, `st.` → `saint`, `dept` → `department`, etc.
3. Matches substrings in both normalized names and effective agency abbreviations.
4. Adds close name matches with `difflib.get_close_matches` when fewer than eight direct matches exist.

The project wizard shows a live-search combo for agency. Agency Manager, the wizard, and preset
choices also include project-backed recovery rows when the standalone agency record is missing.
Editing such a row recreates the normal record with the same durable ID, and an agency referenced by
a project cannot be deleted.

### REST Endpoints
| Method | Path | Description |
|---|---|---|
| GET | `/api/agencies` | List all agencies |
| GET | `/api/agencies/search?q=…` | Fuzzy search |
| POST | `/api/agency/save` | Create or update agency |
| DELETE | `/api/agency/{agency_id}` | Delete agency |

---

## Sales Rep Database

**Modules**: `domain/sales_rep_models.py`, `app/services/sales_rep_service.py`, `app/routes/sales_reps.py`, `ui/js/settings/sales_reps.js`

### Storage
Sales representatives use per-record storage under `workspace/sales_reps/{rep_id}.json` and
direct-mirror to SharePoint. The old monolithic `sales_reps.json` is migration input only.

### REST Endpoints
| Method | Path | Description |
|---|---|---|
| GET | `/api/sales-reps` | List all sales reps |
| GET | `/api/sales-reps/search?q=…` | Search by name |
| POST | `/api/sales-rep/save` | Create or update rep |
| DELETE | `/api/sales-rep/{rep_id}` | Delete rep |

The project wizard has a live-search combo for sales rep (same pattern as agency). Contact info comes from the agency record; there is no separate contact field on the project.

---

## Preset Manager

**Modules**: `app/services/preset_service.py`, `app/routes/presets.py`, `ui/js/settings/presets_mgr.js`

### Preset Schema (v4)
Preset JSON files live in `src/dtm_buildsheet/resources/presets/` (dev) or `workspace/presets/` (bundled app).

```json
{
  "schema_version": 4,
  "preset_id": "...",
  "label": "St. Cloud PD Patrol PIU/Tahoe",
  "agency_ids": [],     // [] = universal (any agency)
  "build_types": [],    // [] = any build type
  "vehicle_types": [],
  "tag": "",            // optional suffix, shown only for General presets
  "parts": [...]
}
```

### Auto-Naming Logic
`_auto_name(payload, paths)`:
- If `agency_ids` non-empty: look up first agency name → prefix.
- Else: prefix = `"General"`.
- Append `build_types` value if exactly one.
- Append vehicle_types joined with `/` (e.g. `"PIU/Tahoe/Durango"`).
- If tag non-empty: append `" — {tag}"`.

Duplicate detection: if a preset already exists with the same agency + build_type + vehicle_types combination, the API returns a conflict and the UI asks the user to overwrite.

### REST Endpoints
| Method | Path | Description |
|---|---|---|
| GET | `/api/presets` | List all presets (bundled + workspace) |
| GET | `/api/presets/{id}` | Get single preset |
| GET | `/api/presets/{id}/export-workbook` | Fill blank template with preset parts → downloadable `.xlsx` |
| POST | `/api/presets/save` | Create or update preset |
| POST | `/api/presets/{id}/clone` | Copy with new ID, strip agency_ids |
| DELETE | `/api/presets/{id}` | Delete workspace preset (cannot delete bundled) |

### Preset Selection in Project Editor

The project wizard/details **All Presets** menu is literal and does not hide entries by vehicle,
build type, or agency. The build editor's **Load Preset** action is intentionally narrower: it is
searchable and shows presets compatible with the active vehicle/build context. Loading replaces the
active build's parts/placements atomically while preserving vehicle identity and notes.

---

## Embedded Build Editor

**Modules**: `ui/js/projects/build_editor.js`, `ui/js/preview_canvas.js`, and
`ui/js/manifest_editor.js`

### DOM Structure
`#proj-build-editor` is a sibling of `#proj-list-view`, `#proj-detail-view`, and `#proj-editor` inside `#tab-projects`. It contains:
- `#pbe-header` — unit context line + "← Back to Project" button
- `#pbe-preview-section` — preview canvas (reuses `#card-preview`)
- `#pbe-manifest-section` — manifest editor (reuses `#card-manifest`)
- `#pbe-footer` — Load Preset / Save as New Preset / Apply to Group actions plus Return to Project

`#card-preview` and `#card-manifest` exist only here — they are not duplicated in Settings → Tools.

### Show/Hide Flow

Opening Setup/Edit Build hides the project detail and loads the active draft into preview and
manifest. Return to Project saves pending manifest/placement work through the editor's dirty-state
guard, reloads the project, and returns to the Overview/build-card workflow. The same editor exposes
Load Preset next to Save as New Preset in both action areas.

### pvReload
`pvReload()` in `preview_canvas.js` reloads using the internally stored `_pvDraftId` — no external state needed.

---

## Yard Tags

The capability-gated **Yard Tags** workspace provides a Shopmonkey-backed arrival dashboard and
vehicle-owned temporary tags with an explicit Shopmonkey order-tag status. It surfaces only
full-VIN Shopmonkey vehicle records; connected order context is attached to each vehicle, while
vehicleless orders and no-VIN vehicle placeholders are excluded. It separates vehicles carrying
the exact `Vehicle at DTM` tag that have not been tagged from all vehicles whose
exact order carries the saved Order tag `Yard Tag Installed`. Marking a vehicle tagged or
untagged in the app assigns or removes that same Shopmonkey order tag and verifies the readback;
Shopmonkey tag changes are reflected on the next refresh. Two status tabs retain
the count and icon for each state while switching the vehicle list in place.
Canonical vehicle-owned tag records synchronize through SharePoint under `Yard Tags/Record Data`
and are cached in each app workspace. Print-composition batches and generated PDFs remain local;
Shopmonkey remains authoritative for At DTM and physically-tagged status.
Orders in Shopmonkey's exact `Delivered` workflow are excluded from active Yard Tag and selection
lists; a modal on the tagged-vehicle page shows orders whose `workflowStatusDate` moved to Delivered
within the last 30 days. Users can create one tag, create a batch, or open a customer-scoped batch
from Projects; untagged VINs are preselected and tagged VINs remain available for reprinting.
Single-tag creation stays in a modal: users search ordered and orderless Shopmonkey vehicles by
full VIN, edit the prefilled tag fields, then download or print the PDF. A vehicle received before
its quote should first be created in Shopmonkey Lists → Vehicles; its saved tag automatically gains
the order association when Shopmonkey later attaches that vehicle to an order. Manual entry remains
available behind an explicit warning that no Shopmonkey data is associated at creation. Every tag,
including a manual tag, requires a full 17-character VIN before save or output so a future exact-VIN
Shopmonkey record can be attached safely. Historical partial-VIN tags appear in a dedicated correction
queue and cannot be reprinted until corrected. Create Another Tag carries the
current entry into the full batch editor. Saved tags expose Edit, Print, and Mark Vehicle as Tagged
actions, with the latest accepted print-job timestamp displayed next to Print. A successful print
submission opens a modal above the current workflow and asks whether the full-VIN vehicles are
physically tagged; declining does not change tagged status. Confirming updates the exact inspection
item to Green and verifies it by API readback. When the intake inspection is absent, the app creates
it from the single matching Shopmonkey template before updating the item. Printing never infers or
sets tagged status. Batch names are generated from every unique agency in the
batch plus its creation date. Agency, VIN, quote number, and date received remain editable per sheet.
Confirmed local tag status automatically synchronizes to the Shopmonkey intake inspection as soon as
an order is available, with a bounded retry after provider failures. Exact-VIN reconciliation also
refreshes saved vehicle summaries from current Shopmonkey year/make/model data.
Custom batches provide search plus customer/status filters, put Add Selected above the vehicle
list, and show arrival/tagged car icons. Already-tagged selections require a remove-or-include
confirmation. Customer-scoped batches replace the sidebar with one ordered roster: included
vehicles first, excluded vehicles last, tagged vehicles excluded by default, and incomplete data
highlighted. Delivered and archived Shopmonkey orders are omitted. Batch name and Save/Open/Print
actions live inside the batch card; the page header contains only navigation and New Batch. A
customer batch can apply one agency name to every included tag. Starting another batch warns when
the current contents are unsaved or not fully printed. Tags are reopened from their vehicle card;
there is no saved-batch picker.
Missing values are highlighted before output, and opening or printing an incomplete batch requires
explicit confirmation. Each vehicle produces one landscape Letter sheet containing the matching
large yard tag and tear-off tag. Generated batches are flattened to prevent repeated AcroForm field
names from sharing values across pages. Vehicle-owned JSON records are the editable source of truth;
batch JSON remains only a print composition and legacy migration source. The migration skips the
unneeded ICE batch, preserves unmatched records, and records owner-confirmed historical print/tag
state without inventing print timestamps or Shopmonkey inspection results. Legacy `STOCK Arrivals`
tags are ICE vehicles and migrate under `US Immigration & Customs Enforcement (ICE)` as printed and
physically tagged; any STOCK record without a full VIN remains in the correction queue.

---

## GUI HTTP Server & API Routes

**Modules**: `gui_server.py` compatibility shim, `app/server.py`, `app/routes/*`, `app/services/*` — HTTP server on `127.0.0.1:7655`

### GET Routes
| Path | Description |
|---|---|
| `/` | Serves `ui/index.html` |
| `/status` | Returns `{"status": "ok"}` |
| `/api/catalog` | Returns `part_catalog.json` |
| `/api/layouts` | Returns `vehicle_layouts.json` |
| `/api/manifest` | Returns `asset_manifest.json` |
| `/api/parts-library` | Returns `parts_library.json` |
| `/api/workbook-rules` | Returns `workbook_rules.json` |
| `/api/app-settings` | Returns `app_settings.json` |
| `/api/navigation-settings` | Returns shared top-level navigation visibility |
| `/api/template/info` | Returns info about current template file |
| `/api/template/pick-folder` | Opens native folder picker dialog |
| `/api/assets/list` | Lists available workspace asset files |
| `/api/draft/list` | Lists saved GUI drafts |
| `/api/agencies` | List all agencies |
| `/api/agencies/search?q=…` | Fuzzy agency search |
| `/api/sales-reps` | List all sales reps |
| `/api/sales-reps/search?q=…` | Sales rep name search |
| `/api/presets` | List all presets (bundled + workspace) |
| `/api/presets/{id}` | Get single preset |
| `/api/presets/{id}/export-workbook` | Download preset as filled `.xlsx` |
| `/api/projects` | List all projects |
| `/api/project/{project_id}` | Get single project |
| `/api/temporary-tags` | List saved temporary-tag batches |
| `/api/temporary-tags/candidates` | List deduplicated project, buyback, and used-vehicle choices |
| `/api/vehicle-catalog/makes?year=…&query=…` | Common automobile makes by default; broader type-tagged NHTSA make search (no-store) |
| `/api/vehicle-catalog/models?year=…&make=…` | NHTSA vPIC models for a make/year (no-store) |
| `/api/vehicle-catalog/police` | Maintained police/special-service package overlay (no-store) |
| `/favicon.ico` | Serves app icon |

### POST Routes
| Path | Description |
|---|---|
| `/parse` | Upload `.xlsx`, parse to `ProjectInput`, return JSON |
| `/generate` | Run full pipeline on last-uploaded workbook, return result paths |
| `/api/catalog/save` | Validate and save `part_catalog.json` |
| `/api/layouts/save` | Validate and save `vehicle_layouts.json` |
| `/api/layouts/vehicles/create` | Create or reuse a catalog/custom vehicle placeholder with vehicle layout needed |
| `/api/manifest/save` | Validate and save `asset_manifest.json` |
| `/api/parts-library/save` | Validate and save `parts_library.json` |
| `/api/workbook-rules/save` | Validate and save `workbook_rules.json` |
| `/api/app-settings/save` | Validate and save `app_settings.json` |
| `/api/navigation-settings/save` | Validate and share navigation visibility (Admin only) |
| `/api/assets/upload` | Upload image file to workspace assets |
| `/api/assets/delete` | Remove image file from workspace assets |
| `/api/template/generate` | Regenerate Excel template workbook |
| `/api/validate` | Run build rule validation |
| `/api/preview/plan` | Build preview data from draft/session state |
| `/api/export/pdf` | Export generated PPTX to PDF; hydrates a shared cross-instance PPTX first when necessary |
| `/api/draft/*` | Save, load, update, or delete GUI drafts |
| `/api/agency/save` | Create or update agency |
| `/api/sales-rep/save` | Create or update sales rep |
| `/api/presets/save` | Create or update preset |
| `/api/presets/{id}/clone` | Clone preset with new ID |
| `/api/project/save` | Create or update project |
| `/api/temporary-tags/new` | Create an unsaved temporary-tag batch shell |
| `/api/temporary-tags/save` | Save each composed tag to its vehicle and regenerate the flattened batch PDF |
| `/api/temporary-tags/open-pdf` | Open the current composed tag PDF after incomplete-data confirmation when needed |
| `/api/temporary-tags/print-pdf` | Send every sheet in the current tag composition to the default printer |
| `/api/project/{id}/unit/{uid}/create-draft` | Create build draft for a BuildUnit |
| `/api/project/{id}/unit/{uid}/individual/{iid}/create-draft` | Create build draft for an IndividualUnit |
| `/api/project/{id}/unit/{uid}/finalization/check` | Evaluate PDF currency and final build warnings |
| `/api/project/{id}/unit/{uid}/finalization/finalize` | Finalize the unit against its exact draft fingerprint |
| `/api/project/{id}/unit/{uid}/finalization/reopen` | Reopen a finalized unit with actor and reason |
| `/api/project/{id}/unit/{uid}/individual/{iid}/shop-publication/republish` | Explicitly replace an existing app-owned Shop package after a finalized PDF re-export |
| `/api/project/{id}/export-all-pdf` | Export all generated sheets for a project to PDF |
| `/api/project/{id}/references` | List persisted reference assets/assignments |
| `/api/project/{id}/references/discover` | Browse organized reusable media within the same agency |
| `/api/project/{id}/references/save` | Add/update a portable asset and its scope assignments |
| `/api/project/{id}/references/{reference_id}/delete` | Remove metadata only; never delete source media |
| `/api/project/{id}/references/file-open` | Open one project file authorized by its persisted reference identity |
| `/api/uploads/status` | Read durable background upload progress and recovery state |
| `/api/uploads/project/create` | Create a project-media upload job |
| `/api/uploads/completed/create` | Create an exact-vehicle completed-media upload job |
| `/api/uploads/{project\|completed}/{job_id}/content` | Stream raw browser file bytes into local staging |
| `/api/uploads/{project\|completed}/{job_id}/{retry\|cancel}` | Retry or cancel one upload job |
| `/api/project/{id}/completion` | Mark a project completed or return it to the active list |
| `/api/projects/naming-migration-report` | Read-only canonical names, duplicates, missing IDs, legacy output/folder changes, manual QBO checklist |

### DELETE Routes
| Path | Description |
|---|---|
| `/api/agency/{agency_id}` | Delete agency |
| `/api/sales-rep/{rep_id}` | Delete sales rep |
| `/api/presets/{preset_id}` | Delete workspace preset (cannot delete bundled) |
| `/api/project/{project_id}` | Delete project |

### Template Regeneration Trigger
After saving any config that feeds `template_builder.py`, `app/services/config_service.py` starts template regeneration as a server-side side effect. Adding a new template-feeding config file requires updating `TEMPLATE_REGEN_FILES`.

### pywebview Integration
- `app/server.py:main()` starts the HTTP server (`gui_server.py` is a compatibility shim that calls it).
- With pywebview installed: server moves to daemon thread; pywebview opens a native window (must own macOS main thread).
- Without pywebview: falls back to `webbrowser.open()`.

---

## Asset Upload & Management

**Module**: `app/services/asset_service.py`, `app/routes/assets.py`

### Upload
- Accepts multipart form data with `filename` and `data` (base64 or raw bytes).
- Filename is sanitized (`Path(filename).name` — directory traversal stripped).
- Written to `workspace_assets_dir / filename`.

### Delete
- Accepts `{"filename": "..."}`.
- Removes file from `workspace_assets_dir`.
- Does not update `asset_manifest.json` automatically; the caller is responsible.

---

## String Normalization

**Module**: `naming.py`

### `canonical_name(name)`
- Applies hard-coded corrections from `CANONICAL_NAME_FIXES` for known typos.
- Returns the corrected name or original if no fix applies.

### `safe_project_id(raw)`
- Strips everything except `[A-Za-z0-9._-]`.
- Truncates to 80 characters.
- Returns `"PROJECT"` if result is empty.

### Header Normalization (in `input_reader.py`)
- Lowercases the string.
- Replaces `"\n"` with a space.
- Strips leading/trailing whitespace.

### Location Key Normalization
- All location keys in `vehicle_layouts.json` are UPPERCASE after validation.
- User input is uppercased via `canonical_name()` before lookup.

---

## Warning System

Warnings are strings collected at multiple levels and flattened in `generator.py`.

| Level | Where stored |
|---|---|
| Plan-level | `BuildPlan.warnings` |
| Part-level | `PlannedPart.warnings` |
| Placement-level | `PlannedPlacement.warnings` |
| Instance-level | `RenderInstance.warnings` |

`generator.py` flattens all levels into `GenerationResult.warnings`.

### Common Warning Conditions
- Part name not found in catalog.
- Part location not found in vehicle layout.
- Fixture entry missing for vehicle type or view.
- User quantity does not match location's `slot_count` (when policy is `"location_slots"`).
- Asset file not found.
- `specify_palette` used without per-slot color fields filled.
- Model remap target part_id not found in catalog.

---

## Canonical Parts and Picker

`parts_db.json` is the production catalog and SKU identity source. As counted for v3.4.0 it holds
773 products, 1,339 SKUs, 1,224 QBO-linked SKUs, 120 part types, 58 placements, and 63
manufacturers; 43 products remain in the explicit no-part-type curation queue. Product browsing,
SKU selection, Retail price display, accessories, guided radio/radar/camera/console flows, and most
render metadata start here. Render size and asset identity belong at the part-type level.

The picker supports searchable hierarchy browsing, parent matches without collapsing the child-SKU
catalog, conditional guided components, custom/free-point placement, accessory quantity overrides,
and rich preset round-trip. Center-console setup preserves the exact selected base SKU; compatible
bundle matching is an explicit recommendation, while every selected physical component remains a
nested build row and billing coverage is tracked separately. User-arranged console faceplate order
survives required-item reconciliation and edit round-trip. Guided Camera System setup records antenna
style (whip, cylinder, Axon fin, or custom) and location, defaulting new setups to rear right roof.
All catalog writes must use the validated save path because SharePoint
is the shared settings source of truth.

## SharePoint Collaboration and Export Split

M365/SharePoint is the shared source of truth for agencies, sales reps, presets, projects, and
drafts. Normal development runs cloud-off unless a SharePoint behavior is being tested deliberately.

Production v3.5.0 uses the per-vehicle Company PDF tree. PPTX stays local and is rejected by new
cloud-upload/queue entry points. The Company
`Vehicle Project Database` and finalized Shop `Shop Project Database` publication paths are active
behind separate explicit gates. Both use durable folder/item IDs and retry states. Shop publication owns only its PDF
and copied Build Reference Photos; reopening never lists, deletes, or replaces Completed Build
Photos.

Separate provisioning flags pre-create/reconcile the structure without changing PDF destinations;
they are enabled after the approved initial live-folder run. Project save creates agency/year/reference
folders, and every known vehicle creates its canonical folder directly beneath the year. Existing vehicles without a unit/VIN use
a stable `Pending ID` suffix and retain the same folder item when later renamed. The folder's
existence does not authorize an ambiguous historical-photo match; reviewed source mappings are
copied only during the migration.
Pending/error states retry during cloud sync. The first sync after activation also catches up a
pre-cutover exported Company PDF or finalized Shop package when that exact PDF exists locally.

Agency Manager and QBO Customer import are deliberately outside this lifecycle: a customer record
without a saved app project never creates or retries Company/Shop vehicle folders. Historical Build
Photos agencies become project-scoped through ordinary completed agency/year projects.

Every agency has an editable abbreviation used in the year folder, canonical vehicle name, PDF
filename, card title, and generated/copied QBO Project name. Examples are `ICE - 2026` and
`2026 ICE PIU - Patrol - VIN C43753`. Ampersands are preserved;
actual cross-platform reserved path characters are folded to spaces.

## QuickBooks Project and Estimate Workflow

Production QBO OAuth uses a stateless Netlify exchange/refresh/revoke broker so the Intuit secret is
never shipped. Each workstation's user tokens remain only in that OS keychain. Centralized
owner-authorized QBO is deferred and excluded from production.

The app creates non-posting Estimates, not Projects. A user can open the manual QBO Project setup
and link flow before configuring the unit; Estimate actions still require a configured build. New
copied Project names use the canonical
`{year} {agency abbreviation} {model} | {build type} | Unit {number} | VIN {last six}` identity, omitting only unavailable
identifier segments. Estimate review refreshes Retail prices, excludes customer-supplied
lines, handles zero-price/billed faceplate rules, supports labor/install-supplies presets, delivery,
and a non-compounding 4% card fee. A changed linked QBO Estimate raises a loud conflict and offers
differences, overwrite, or create-new; the service repeats the conflict check just before update.
An individual vehicle may connect an existing Estimate by numeric ID or pasted QBO Estimate URL.
The read verifies the transaction, saves a comparison baseline, and publishes only narrow
ID/number/status/freshness metadata to Operations for non-QBO users. Invoice linking is not exposed.

## Vehicle Design Finalization

**Finalize design** is the last build-card action. It is light green until finalized and solid green
afterward. The review modal requires a current PDF, shows expandable passed/warning/blocked checks,
stores acknowledgements for warnings, and records the actor/timestamp/fingerprint. Finalized drafts
are locked server-side until reopened with an actor and reason.

Checks include Core interface presence, slick-top photo eye/light-bar coverage, docking motion,
radio, camera, expansion module, Patrol radar and partitions, front/side/rear warning, required
unit/VIN identity, and availability of assigned reference photos. With the explicit Shop cutover
enabled, finalization publishes the PDF/effective photos asynchronously; retry state is durable and
reopening withdraws only persisted app-owned item IDs while preserving the vehicle folder and every
Completed Build Photo. A later PDF re-export does not silently change Shop Documents: after the
local/Company export completes, the UI asks whether to replace the existing app-owned Shop PDF and
publishes only if the user accepts. Completed-photo buttons are independent of this state and appear only when
the applicable exact completed-photo folder actually contains a supported image.

## Canonical Supply Model

Parts and guided components normalize to DTM-supplied **New** or **Customer supplied**, with the
latter carrying condition New/Used and a source. Customer-supplied items are installed but excluded
from Estimates; newly edited Used records require the source. Legacy New/Used/Reused fields remain
readable without silently rewriting a draft. Manifest/build-sheet comments and customer-used source
callouts use the red attention treatment.

## v3.4.0 Build and Output Behavior

- Three-inch round lights allocate one total across multiple locations, with one note per location;
  atomic editing/deletion does not resurrect removed allocation rows.
- Quantity-aware custom light placement supports equal spacing and a mirrored two-pairs layout.
  Persisted head/pair identity keeps DUO driver/passenger assets correct. Dual shrouds render paired
  heads as one placement unit and accessories default to an educated quantity with manual override.
- Window Tint uses a multi-window selection and percentage with no vehicle placement, bills $65 per
  window through MISC PART, and omits tint pricing from the customer build-sheet PDF.
- Gamber-Johnson Motorola/Core specialty faceplates appear at $0, OEM is omitted, and later plates
  bill normally. DUO light rows combine only in the shop manifest; QBO retains distinct item lines.
- Concealed speakers remain visible at 80% opacity with a text-sized, 70%-opaque red **Speaker
  behind grille/bumper** callout. The tag can be dragged independently in Build Preview; its
  relative-image offset round-trips through placement overrides, and a red leader in preview/PDF
  points to the nearest speaker instance. Quantity-aware custom points contribute one legend card per
  draft line while still drawing every configured head. Supporting render-card details use black
  text. Manifest body type is at least 9 pt, with compact two-line customer-supplied source labels.
  Categories flow continuously under orange section bars, repeat their heading on continuation
  pages, and move to the next page when the heading would otherwise be orphaned;
  reference-photo titles and 10-point notes overlay the enlarged aspect-preserved image on a
  translucent dark panel. Long titles, dense manifests, and installation notes paginate safely.
  Output order is cover, vehicle renders,
  reference-photo pages when present, manifest, then project/installation/delivery notes; internal
  QB-import labels are omitted.
