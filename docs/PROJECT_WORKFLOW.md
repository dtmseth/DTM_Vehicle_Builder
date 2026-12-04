# Project Workflow

How Shopmonkey order data flows to a generated build sheet.

> **Current system:** Shopmonkey is authoritative for customers, orders,
> vehicles, workflow, and all three tag scopes. One Shopmonkey order is one
> project. The app stores only an order-to-draft build workspace and generated
> output pointer. The ProjectRecord workflow documented below is archived
> compatibility behavior and is not exposed by the Projects tab.

## Current Shopmonkey flow

```text
Shopmonkey Customer
  └── Shopmonkey Order (project identity)
        ├── Shopmonkey Vehicle
        ├── order/customer/vehicle tags
        └── deterministic draft_id ──► BuildDraft
                                      (parts, notes, placements, render context)
```

The Projects page reads `/api/shopmonkey/projects`, groups every non-deleted
order by customer, and includes archived orders. Starting a build creates only
`workspace/shopmonkey_builds/{order_id}.json` plus the existing shared draft;
it never copies Shopmonkey customer/order/vehicle fields into a local project
database. Those fields are rehydrated when the build opens. Temporary-tag
autofill uses the same Shopmonkey order projection. The order action menu opens
the existing builder as a Pre-Viz sheet, prepares one yard-tag batch item, opens
or creates purchase/sale information by exact 17-character VIN, and maintains
a Builder-only link to a separate Shopmonkey strip order.

Customer-level yard-tag actions open the Yard Tags workspace scoped to that
customer. Yard Tags is strictly vehicle-first: only Shopmonkey vehicle records
with a full VIN surface, and any connected order context is displayed on that
vehicle. Vehicleless orders and vehicle records without a full VIN are excluded.
Its dashboard separates Shopmonkey vehicles carrying the exact
`Vehicle at DTM` tag that still need a tag from vehicles whose Shopmonkey
`Vehicle — Intake` inspection has the exact
`Temporary Tag Printed and mounted to front` item set to Green. Two status tabs show
the counts and switch between the needs-tag and tagged vehicle lists. Orders in
the exact Shopmonkey `Delivered` workflow are excluded from
active Yard Tags and selection lists; a secondary modal uses
`workflowStatusDate` to show deliveries from the last 30 days. Customer batches
preselect untagged VINs and leave tagged VINs available but unchecked.
Single-tag creation searches both ordered and orderless Shopmonkey vehicles by
full VIN, with editable prefilled fields, native PDF download, direct
print, and a handoff into the full batch editor. After a direct print, a top-layer
modal asks whether to mark every full-VIN vehicle as tagged; submitting the print
job alone only records the print timestamp. Confirming a physically mounted tag
sets the exact inspection item to Green and verifies the provider readback. If
the order has no intake inspection, the app first creates one from the single
matching Shopmonkey inspection template. Each editable tag is owned by its
vehicle record; a batch is only a temporary print composition. Generated batch
names contain each unique agency represented followed by the creation date.
When a vehicle arrives before its quote, the user creates it first in Shopmonkey
Lists → Vehicles. The app can save the tag against that Shopmonkey vehicle and
automatically attach the same tag record when a later order uses the vehicle.
Manual entry remains available only behind a warning that it has no Shopmonkey
association when created. Every tag requires a full 17-character VIN before it
can be saved or output; that exact VIN allows a later Shopmonkey vehicle/order
to attach safely. Historical partial-VIN tags appear in a correction queue and
cannot be reprinted until corrected.
When that order becomes available, the app automatically synchronizes the
confirmed physical-tag state to the Shopmonkey intake inspection; no manual sync
button is required. Exact-VIN refresh also replaces stale saved vehicle summaries
with current Shopmonkey year/make/model data.
Legacy `STOCK Arrivals` tag records belong to ICE and migrate as owner-confirmed
printed/tagged vehicles; a STOCK record without a full VIN stays in the correction queue.
Legacy TAT tag records are likewise owner-confirmed tagged and reconcile to the
full-VIN TAT vehicle records rather than surfacing empty vehicle/order placeholders.

Batch creation has two presentations over the same vehicle-owned tag records. A
custom batch uses a full-size searchable, status/customer-filtered Shopmonkey
sidebar and an editable print card; adding already-tagged vehicles requires
explicit confirmation. A customer batch has no sidebar. It lists all active,
non-archived customer vehicles with included vehicles first, tagged vehicles
excluded by default, missing tag data highlighted, and an option to apply one
agency name to every included tag. Delivered and archived orders never appear
as customer-batch choices. Starting another batch warns when the current work
is unsaved or has not all been printed. Tags are reopened from their vehicle,
not from a saved-batch picker.

The current build editor remains `#proj-build-editor`. Shopmonkey supplies its
project/vehicle context; manifest, preview, preset, notes, and generation code
continue using the established draft APIs.

---

## Archived legacy ProjectRecord workflow

---

### Data model hierarchy

```
ProjectRecord                        workspace/projects/{project_id}/project.json
  ├── reference_assets[]             portable Company/Shop identity + unit-group assignment notes
  └── BuildUnit[]                    vehicle model + build type + preset + quantity
        └── IndividualUnit[]         one unit per vehicle (VIN, year, color, unit #)
              └── draft_id ──────►  BuildDraft    workspace/drafts/{draft_id}.json
                                    (parts list + vehicle info + unit notes + shared project note + overrides)
              ├── output_path ───►  local .pptx conversion artifact / exported .pdf
              ├── source_used_vehicle_id ─► UsedVehicle workspace/used_vehicles/{id}.json
              └── folder item IDs ► durable Company/Shop physical-vehicle package identity
```

A **Preset** is a reusable parts template that seeds a new BuildDraft. Applying a preset copies its parts into the draft; subsequent edits to the draft do not affect the preset.

---

## File ownership

| Data | Canonical location | Owner |
|---|---|---|
| Project records | `workspace/projects/{project_id}/project.json` | `inputs/project_entry.py`, `app/services/project_service.py` |
| Build drafts | `workspace/drafts/{draft_id}.json` | `inputs/project_drafts.py`, `app/services/draft_service.py` |
| Presets | `workspace/presets/*.json` (bundled app) or `resources/presets/` (dev) — synced from SharePoint `/Settings/presets/` | `app/services/preset_service.py` |
| Agencies (per-record) | `workspace/agencies/{agency_id}.json` — synced from SharePoint `/Settings/agencies/` | `app/services/agency_service.py` |
| Sales reps (per-record) | `workspace/sales_reps/{rep_id}.json` — synced from SharePoint `/Settings/sales_reps/` | `app/services/sales_rep_service.py` |
| Canonical used vehicles | `workspace/used_vehicles/{used_vehicle_id}.json` — synced from SharePoint `/Used Vehicles/Record Data/` | `app/services/used_vehicle_service.py` |
| Buyback/sale records | `workspace/vehicle_sales/{record_id}.json` | `app/services/vehicle_sale_service.py` |
| Strip records and PDFs | `workspace/strip_documentation/{record_id}.json` and `workspace/output/strip_documentation/` — synced under `/Strip Documentation/` | `app/services/strip_documentation_service.py` |
| Vehicle-owned temporary tags | Shared canonical JSON under SharePoint `Yard Tags/Record Data/{tag_record_id}.json`, cached locally at `workspace/temporary_vehicle_tags_by_vehicle/{tag_record_id}.json`; legacy/print-composition batches remain local under `workspace/temporary_vehicle_tags/`; flattened PDFs under `workspace/output/Forms/Temporary Vehicle Tags/{year}/` | `app/services/temporary_tag_service.py` |
| Yard-tag print history | `workspace/temporary_vehicle_tag_prints.json`; exact VIN, last successful printer submission, and count | `app/services/yard_tag_status_service.py` |
| Shopmonkey strip-order links | `workspace/shopmonkey_order_links.json`; Builder order ID → strip order ID only | `app/services/shopmonkey_project_service.py` |
| Generated outputs | Timestamped local files in `workspace/output/`; PDF-only cloud distribution | `generation_service.py`, `export_service.py`, `company_vehicle_folder_service.py`, `shop_publication_service.py` |

---

## API ownership

| Operation | Route | Service |
|---|---|---|
| List / get / save / delete project | `GET/POST/DELETE /api/project/*` | `project_service.py` |
| Create draft for a unit | `POST /api/project/{id}/unit/{uid}/create-draft` | `project_service.py` → `draft_service.py` |
| Load / save / update draft | `GET/POST /api/draft/*` | `draft_service.py` |
| List / get / save / clone / delete preset | `GET/POST/DELETE /api/presets/*` | `preset_service.py` |
| Generate build sheet | `POST /generate` | `generation_service.py` → `generator.py` |
| Export PDF | `POST /api/export/pdf` | `export_service.py` |
| List/save/discover/import/remove references | `GET/POST /api/project/{id}/references/*` | `reference_photo_service.py`, `reference_library_service.py` |
| Reconcile direct project-folder photo uploads | `POST /api/project/{id}/photo-gallery` with `discover_folder` | `project_photo_folder_service.py`, `photo_gallery_service.py` |
| Finalize/reopen vehicle | `GET/POST /api/project/{id}/unit/{uid}/individual/{iid}/finalization/*` | `finalization_service.py` → `shop_publication_service.py` |
| Suggest/link/update used vehicles | `GET/POST /api/used-vehicles/*` | `used_vehicle_service.py` |
| Buyback/sale records | `GET/POST /api/vehicle-sales/*` | `vehicle_sale_service.py` |
| Strip intake and technician documentation | `GET/POST /api/strip-documentation/*` | `strip_documentation_service.py` |
| List vehicle choices and save/open/print temporary-tag batches | `GET/POST /api/temporary-tags/*` | `temporary_tag_service.py` |
| Open exact-VIN purchase/sale information | `POST /api/shopmonkey/projects/{id}/vehicle-sale` | `shopmonkey_project_service.py` → `vehicle_sale_service.py` |
| Link/unlink a Builder order to its strip order | `POST /api/shopmonkey/projects/{id}/strip-link` | `shopmonkey_project_service.py` |

---

## Workflow: new project to generated sheet

1. **Create project** — user fills 4-step wizard (`#proj-editor`). API: `POST /api/project/save`.
   Project record written to `workspace/projects/{project_id}.json`. While it is not inactive or
   completed, its unaccepted vehicles appear in Started and its accepted vehicles appear in Active.
   A partially accepted project therefore appears in both views with split unit counts, without
   changing its stored lifecycle value.

2. **Add fleet units** — each `BuildUnit` specifies a vehicle model, build type, and optional preset.
   `IndividualUnit` entries are created within each `BuildUnit` (one per physical vehicle).

3. **Setup Build** — clicking "Setup Build" on a unit calls:
   `POST /api/project/{id}/unit/{uid}/individual/{iid}/create-draft`
   This creates a `BuildDraft` seeded from the unit's preset (if any) and stores the `draft_id` on the `IndividualUnit`.

4. **Edit draft** — the embedded build editor (`#proj-build-editor`) loads the draft into the preview canvas
   and manifest editor. Part and placement changes persist immediately; installation notes and
   delivery requirements save as they are typed.
   Project Details owns one shared note that is carried into every build draft without replacing unit-specific notes.
   **Reset Build** is a warned, finalized-build-guarded operation that removes all manifest parts,
   placement overrides, and stale validation messages while preserving vehicle details and notes.

5. **Assign references** — the project-photo gallery adds organized media as assigned or unassigned;
   the unit-group thumbnail gallery assigns multiple project/reusable photos to every vehicle in that
   group, edits shop notes inline, and stores only portable drive/item identity plus the note. New project-wide and individual assignments are
   not created, though the shared UI/renderer/finalization/publisher resolver continues honoring
   legacy records at those scopes. The exact year-level Company **Reference Photos & Videos** folder
   is the unassigned-photo inbox: opening the project reconciles direct OneDrive/SharePoint JPG/PNG
   uploads into project metadata. Videos remain Company-only design context.

6. **Export PDF** — **PDF Options → Export / update PDF** checks whether the local conversion source
   is fresh, regenerates internally when needed, places adaptive reference-photo pages immediately
   after the vehicle visuals and before the parts manifest, converts to PDF, and adds sanitized
   relative links to full-resolution copied photos. There is no user-facing PowerPoint action.
   Generation/export stamps paths, actor, and timestamps server-side. If the vehicle is already
   finalized and owns a published Shop PDF, the completed export prompts before explicitly
   replacing that Shop package; declining keeps the prior Shop copy.

7. **Finalize design** — individual vehicles require a unit number or VIN, current PDF, available
   assigned references, and acknowledgement of advisory equipment warnings. Design finalization locks the
   draft and, only when the Shop cutover is explicitly enabled, publishes the PDF and effective
   photos. Reopening records actor/reason and withdraws exact app-owned Shop item IDs without touching
   Completed Build Photos.

8. **View PDF / Open folder** — View PDF opens/hydrates the current PDF by its durable Company-file
   item ID, so another workstation is not dependent on the creating computer's local path or a
   renamed agency folder. Re-export regenerates the workstation-local PowerPoint conversion source
   before converting it; new PPTX files are not shared artifacts. Once a Shop package exists,
   the folder action uses the stored Shop PDF path to open the exact vehicle folder through a local
   OneDrive sync or its SharePoint URL; otherwise it retains the legacy agency/year fallback.

9. **Past-photo project and archive** — old completed-build photos map to an ordinary project for
   their actual agency/build year, with only known model/build-type/unit data. No historical marker,
   label, draft, PDF, finalization, or QBO data is invented. After the copied photos are verified,
   mark the project completed; it moves from Active Projects to the Agency → Build Year Project
   Archives tree and can be reopened later.

10. **Repeated agency/year work** — creating another active Build project for the same agency and
    build year first shows both vehicle sets. The user must cancel, append the distinct new build
    groups/vehicles to the existing project, or explicitly create a separate project. A repeated VIN
    or internal build/vehicle identity blocks merging but does not block the reviewed separate choice.
    Explicitly separate projects remain independently editable and can also be completed separately.
    When a newer project is completed and an older completed project exists, the same comparison
    additionally offers reviewed Merge or Overwrite. Merge retains both distinct vehicle sets under
    the older completed project identity. Overwrite removes the older completed vehicles and
    Operations history, requires typing `OVERWRITE`, then substitutes the active vehicles.

---

## Export Location

Generated `.pptx` and `.pdf` files are written with timestamps to the local app output folder
(`workspace/output/`). PPTX is a conversion artifact and new cloud upload/queue entry points reject
it. The legacy pre-v3.5.0 PDF path was:

```text
{exports_base_folder}/{agency}/{year}/{stable vehicle name}.pdf
```

The two independent v3.5.0 production paths are:

```text
Company Files/Vehicle Project Database/{agency}/{agency abbreviation} - {year}/
  Reference Photos & Videos/
  {canonical vehicle}/{canonical vehicle}.pdf

Shop Documents/Shop Project Database/{agency}/{agency abbreviation} - {year}/{canonical vehicle}/
  {canonical vehicle}.pdf
  Build Reference Photos/
  Completed Build Photos/
```

`Completed Build Photos` is captured in the Shop vehicle folder and mirrored additively to a
same-named folder under the matching Company vehicle folder during cloud sync. New and changed
files are copied with the same relative paths; Company-only copies are never deleted by the mirror.

The canonical vehicle label is `{year} {agency abbreviation} {short model} - {build type} - Unit {number} - VIN {last
six}` with unavailable identifier segments omitted. The make is not included; Police Interceptor
Utility is `PIU`, while other vehicles use recognizable model names such as `Durango`, `F-150`, and
`Traverse`. Unit number and VIN always mean the actual/new vehicle identifiers. Existing or trade-in
identifiers are shown only as optional metadata in the dedicated **Existing Vehicle** fields/card;
they are never current card identity or folder, filename, export, or QBO naming fallbacks. The cover
uses separate **Build Type** and **Unit #** rows for both vehicles rather than combining them into an
ambiguous `Patrol #1`-style value. Stored folder item IDs, not the mutable current-vehicle label, own
the physical vehicle. A naming change moves/renames the existing folder by ID so completed photos
remain attached.

Agency Abbreviation is editable in Agency Manager. It defaults to initials of meaningful words,
the county name for a county sheriff, or a short explicit acronym; the saved override wins. `&` is
supported and preserved in visible names. Agency Manager and project search also recover identities
retained by projects when an agency file is absent, and prevent deletion of in-use agencies.

Folder pre-creation is independently gated from PDF publication. The provisioning flags are enabled
in the current working-tree configuration after the approved live skeleton run. Project save
creates/reconciles agency/year/reference folders, and every known individual creates the
applicable vehicle/photo folders. Standalone Agency Manager and imported QBO Customer records never
create roots. Existing records without a
unit number or VIN use a stable `Pending ID` suffix derived from `individual_id`; saved folder item
IDs drive the later rename when real identity arrives, while periodic cloud sync retries durable
pending/error states. Ordinary project edits preserve these server-owned folder IDs, publication
state, output metadata, and QBO links even when an older/partial browser payload omits them.

The `project_id` is passed with every `/api/draft/generate` call so the backend can refresh unit labels and agency/year metadata from the current project record before rendering. Custom per-project output folders and the old standalone export-folder picker are no longer used.

Before replacing an existing local export, the UI still permits Replace or Keep both for backward
compatibility. A separate post-export confirmation controls replacement of an existing finalized
Shop PDF. Cloud per-vehicle publication is deterministic and item-ID based. The migration dry
run reports legacy outputs/folders, missing identifiers, and same-agency/year duplicate
projects; it never moves or merges them automatically. Existing Shop photos must be copied and
verified before app cutover; source-location deletion is a separate final approval.

---

## Preset seeding vs. preset linking

Presets are **applied once at draft-creation time**, not linked live. After a draft is created:
- Editing the preset does not change existing drafts.
- Changing `BuildUnit.preset_id` does not update existing drafts — the user must re-create the draft
  (or edit the manifest manually) to apply a different preset.
- `blank_custom` is hardcoded in `preset_service` (not a file) and is always available as the zero-parts preset. Every other preset comes from the cloud — synced down from SharePoint `/Settings/presets/` into `workspace_presets_dir`. Bundled presets (the old `resources/presets/*.json` files) were removed in v2.2.10; cloud is the single source.

---

## Dev vs. bundled paths

In dev mode (`pyproject.toml` present), several paths collapse back into the source tree so changes are git-trackable:

| Path alias | Dev points to | Bundled app points to |
|---|---|---|
| `workspace_config_dir` | `resources/config/` | `~/Library/Application Support/.../config/` |
| `workspace_assets_dir` | `resources/assets/` | `~/Library/Application Support/.../assets/` |
| `workspace_presets_dir` | `resources/presets/` | `~/Library/Application Support/.../presets/` |
| `workspace_dir` | `{repo}/workspace/` | `~/Library/Application Support/DTM Vehicle Builder/` |

`workspace/agencies.json` and `workspace/sales_reps.json` are legacy flat-file fallbacks. The live data lives in per-record directories (`workspace/agencies/{id}.json`, etc.) and is synced from `/Settings/agencies/` and `/Settings/sales_reps/` on SharePoint. The legacy seeds in `resources/default_data/` only run if a fresh install has nothing local yet AND no cloud is reachable.

Saves go directly to SharePoint via `save_setting_to_cloud_in_background` (added in v2.2.9 alongside `save_via_proposal`). Deletes go through `delete_setting_from_cloud` (v2.2.6). Both routes make SP authoritative within seconds of the local write, independent of the dtm-shared-settings publish workflow's cron cadence.
