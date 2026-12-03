# Architecture

## Runtime Shape

The isolated Stage 1 entry point is `dtm_buildsheet.headless`. It selects `DTM_WORKSPACE_DIR`
before app imports and reuses
`app.server.create_http_server()` without desktop startup workers or GUI launch. The local
pilot handler adds bounded artifact downloads and denies provider/native actions. It is not a
multi-user/public server. Unset workspace overrides preserve normal desktop development paths.

- `dtm_buildsheet.gui_server`
  Compatibility entrypoint for the local GUI server (thin shim → `app.server.main`).
- `dtm_buildsheet.app.server`
  Local HTTP server on `127.0.0.1:7655`, static UI serving, and route dispatch.
- `dtm_buildsheet.app.routes`
  Thin API route modules. Each module exports one `route_xxx(handler, method, path, body, paths) → bool` function. Returns `True` if it handled the request.
- `dtm_buildsheet.app.services`
  Side effects and orchestration: agency CRUD, project CRUD, preset management, config save, assets, drafts, templates, exports, preview, generation, validation.
- `dtm_buildsheet.generator`
  Shared generation service used by both GUI routes and CLI.
- `dtm_buildsheet.inputs`
  Input adapters: Excel reader, GUI draft conversion, draft persistence, project record persistence.
- `dtm_buildsheet.domain`
  Shared dataclasses and geometry: `ProjectRecord`, `AgencyRecord`, `SalesRepRecord`, `BuildPlan`, `PlannedPart`, `PlannedPlacement`, geometry helpers, and rule dataclasses.
- `dtm_buildsheet.planning`
  Mapping project input to render placements through focused resolvers.
- `dtm_buildsheet.rules`
  Build validation/dependency rule engine.
- `dtm_buildsheet.render_ppt`
  PowerPoint rendering.
- `dtm_buildsheet.config`
  Mutable workspace config load/save with migration and validation.
- `dtm_buildsheet.ui`
  Browser UI served by the local app server.
- `dtm_buildsheet.paths`
  Separation between shipped resources and user workspace data.

## Workspace Model

Bundled defaults are stored in package resources.
On first run they are copied into `workspace/`, which becomes the mutable area for:

- config edits made through the GUI
- uploaded workbooks
- uploaded assets
- generated outputs
- saved GUI drafts (`workspace/drafts/`)
- project records (`workspace/projects/`)
- user-created presets (`workspace/presets/` — bundled app; dev writes to `resources/presets/`)
- per-record agency data (`workspace/agencies/{agency_id}.json`)
- per-record sales-rep data (`workspace/sales_reps/{rep_id}.json`)
- minimal Shopmonkey order-to-draft workspaces, Builder-only strip-order links,
  and exact-VIN yard-tag print history

`workspace/` is git-ignored. It lives in `{repo}/workspace/` in dev mode and in the OS user
data folder in a packaged app.

SharePoint mirrors the shared agencies, sales reps, projects, drafts, and presets. The old
`workspace/agencies.json` and `workspace/sales_reps.json` files are one-shot migration inputs only;
fresh-install seeds are used only when neither shared nor local per-record data exists.

**Dev note**: `WORKSPACE_CONFIG_DIR`, `WORKSPACE_ASSETS_DIR`, and `WORKSPACE_PRESETS_DIR` all
collapse back into `src/dtm_buildsheet/resources/` in dev mode so every edit is immediately
visible to git without manual copying.

## Design Rules

The project-level engineering philosophy is maintained in `docs/REPOSITORY_PRINCIPLES.md`.
New work should preserve the central flow:

```text
Input adapter -> ProjectInput -> BuildPlan -> renderer/exporter
```

## UI Structure

The app has four workspace families: **Projects**, capability-gated **Calendar** and
**Operations**, and **Settings**. Calendar owns team assignments and planned dates; its reviewed
saves persist an owner/config-bound local replica and outbox atomically, then publish dates through
the existing Operations command boundary in the background. Provider I/O does not hold the local
editing lock. Shared ETags, three-way merging and reviewed conflict resolution preserve other
schedulers' work. Delivery deadlines stay independent. See [CALENDAR.md](CALENDAR.md) for planning and concurrency rules.

**Operations** provides a project-grouped shared-vehicle backlog, Builder projection preview,
explicit vehicle creation, and capability-gated status updates. Its header tab appears only
when the signed-in identity has `operations.view` and the validated operations repository is
configured. Every Operations API route repeats the capability check; browser visibility is not the
authorization decision. The projection preview additionally requires `projects.edit`, compares
rows by opaque `IndividualUnit.individual_id`, and uses the repository's strictly read-only list
query. The pilot POST additionally requires explicit selection confirmation and a one-use request
ID, re-derives the projection from server-side project records, and calls only the create command;
existing rows cannot be changed through it. Its write repository lazily requests the separate
`Sites.ReadWrite.All` scope only during that foreground action. The add picker is also lazy: after
the first row exists, it queries projection candidates only when an authorized user clicks the
header action, avoiding duplicate full-list reads during ordinary backlog viewing. The tested
general mutation service can merge only Builder-owned fields while preserving production state,
but no project-save write hook is enabled yet. Bulk seeding is browser orchestration over that same
one-vehicle route, not a more powerful mutation API: requests run sequentially, have independent
idempotency IDs, and stop safely at the first failure. A later preview derives the remaining set.
Project-wide status changes follow the same bounded pattern through the one-vehicle
`/api/operations/status` route. Each request supplies the vehicle's expected revision and produces
its own immutable history event; the service remains the authority for capabilities, normal
transitions, corrections, and milestone timestamps. Individual vehicle actions use the same route
for exceptions to the usual common project status. The vehicle history route reads applied events
through the ordinary `Sites.Read.All` repository and never invokes pending-event reconciliation;
viewing a timeline therefore cannot trigger a write or an interactive write-consent prompt.
Scheduling is another one-vehicle command boundary. Project-level scheduling is browser
orchestration over that route, not a project-row write: each vehicle is revision checked, receives
only the fields the user changed, and records its own schedule event. The schedule bucket remains
derived from acceptance plus Scheduled Week. **Must Deliver On** uses the 60-day calculation unless
the separate manual override date is present; keeping both fields prevents later calculation from
silently erasing an explicit commitment.

**Projects tab** is Shopmonkey-authoritative. `#sm-projects-view` groups every
Shopmonkey order by customer and surfaces order, customer, and vehicle tags.
`shopmonkey_project_service.py` is the boundary: provider fields are live data;
the app owns only the small order-to-draft attachment under
`workspace/shopmonkey_builds/`. `#proj-build-editor` remains the established
embedded editor and receives a compatibility context for the selected order.
The old `#proj-list-view`, `#proj-detail-view`, and `#proj-editor` DOM and route
code remain archived and hidden for recovery, but normal navigation does not
load their project database.

**Settings** has **General** and **Advanced** header tabs. General contains project defaults,
agencies, sales reps, presets, and QuickBooks. Advanced contains placements/fixtures, sizes, the
Part Manager, vehicles, and Workbook Tools. See `UI_STRUCTURE.md` for the current DOM and nested-tab
map.

## Route Module Pattern

```python
# module signature
def route_xxx(handler, method, path, body, paths) -> bool:
    ...
    return True   # if handled

# server.py registration
elif path == "/api/foo":
    if not foo_routes.route_foo(self, "GET", path, {}, self.paths):
        self._send(404, b"Not found", "text/plain")
```

## Hosted Shopmonkey Pricing Boundary

Shopmonkey pricing is intentionally independent of the desktop process. Shopmonkey sends signed
Order INSERT/UPDATE events to the Netlify `shopmonkey-webhook` function, which reads server-side
rules from a site-wide Netlify Blob store and applies only automatic part-line prices. Builder's
Settings UI edits those hosted rules through `shopmonkey-pricing-admin`; the desktop signs each
management request with the keychain-held Shopmonkey API key, but never transmits the key itself.
Optimistic revisions and conditional Blob writes reject concurrent edits.
Customer-label and Part-brand choices come from Shopmonkey's live list APIs. Saved rules retain the
provider IDs and canonical names; hosted pricing matches the IDs, with exact-name matching only as a
compatibility path for the original test configuration.

Production pricing is webhook-only so a delayed background pass cannot mutate a quote after manual
review. The reconciliation logic remains covered as a non-deployed recovery path, but no scheduled
or publicly routable function invokes it. The public, data-free `shopmonkey-health` endpoint fails
closed when configuration or credentials are unavailable and explicitly reports reconciliation as
disabled. Provider credentials and webhook bodies are never logged.

## JS Patterns

**`api()` helper** (`ui/js/api.js`):
- `api(url)` → GET
- `api(url, payload)` → POST JSON
- DELETE → raw `fetch(url, {method:"DELETE"}).then(r => r.json())`

**Modal pattern**: `.modal-overlay` + `.modal` toggled via `classList.add/remove("open")`. Each modal's save button is owned by exactly one IIFE.

**`state.js` `initSettings()`**: called every time the Settings tab is activated. Lazy-loads config, then calls `initAgenciesTab()`, `initSalesRepsTab()`, `initPresetsTab()` if present.

## Packaging Direction

`PyInstaller` is the current packaging target for both Mac and Windows. CI handles parallel builds on the correct platform for each target.

## Hosted request boundary (local Stage 2 proof)

`app/request_context.py` binds an immutable per-request bundle. `get_active_bundle()` resolves
it before the desktop singleton and fails closed without a context in hosted/deployed processes.
Desktop startup still uses its existing bundle and workers. `app/hosted/` supplies a separate
WSGI boundary with tenant-specific signed identity, durable sessions/CAS job metadata, revision
preconditions and owner-bound artifact IDs. The production factory uses managed identity for
Azure Tables; synthetic SQLite/resource adapters exist only under `tools/pilot/`.

No legacy HTTP route or desktop background loop is exposed by this boundary. Provider-dependent
document/job dispatch remains unavailable until the shared service integrations enforce resource
ACLs, provider ETags and reviewed snapshots. Stage 1 continues to serve the existing UI locally.
See [HOSTED_ARCHITECTURE.md](HOSTED_ARCHITECTURE.md) for the complete route audit and limits; the new
boundary is not a claim of full hosted Builder parity.
