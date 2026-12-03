// ── PDF Forms: temporary yard vehicle tags ─────────────────────────────────

let _temporaryTagsInitialized = false;
let _temporaryTagsInitPromise = null;
let _temporaryTagsWired = false;
let _temporaryTagCandidates = [];
let _temporaryTagBatches = [];
let _temporaryTagActive = null;
let _temporaryTagSelectedCandidates = new Set();
let _temporaryTagPendingAction = null;
let _temporaryTagCustomerScope = "";
let _temporaryTagCustomerScopeName = "";
let _temporaryTagCreateMode = "batch";
let _temporaryTagExternalOpenPending = false;
let _singleTagDraft = null;
let _singleTagBatch = null;
let _singleTagEditingItemId = "";
let _yardTagConfirmation = null;
let _yardTagsActiveTab = "needed";
let _temporaryTagBatchKind = "free";
let _temporaryTagBatchDirty = false;
let _temporaryTagBatchPrinted = false;
let _temporaryTagPendingTagged = null;
let _temporaryTagPendingTransition = "";
let _temporaryTagPendingManualMode = "";
let _yardTagPrintDialogResolve = null;

function _temporaryTagsSetLoading(loading, title = "Loading Yard Tags", detail = "Reading Shopmonkey vehicles and tagged status…") {
  const hosts = [...document.querySelectorAll("[data-yard-tags-loading]")];
  const workspaceVisible = $("temporary-tags-workspace")?.hidden === false;
  const activeId = workspaceVisible ? "temporary-tags-loading" : "yard-tags-loading";
  const activeList = workspaceVisible ? $("temporary-tags-candidates") : $("yard-tags-dashboard");
  activeList?.setAttribute("aria-busy", loading ? "true" : "false");
  document.querySelectorAll("#yard-tags-dashboard button, #temporary-tags-picker button").forEach(button => {
    if (loading && !button.disabled) {
      button.dataset.shopmonkeyRefreshDisabled = "true";
      button.disabled = true;
    } else if (!loading && button.dataset.shopmonkeyRefreshDisabled === "true") {
      button.disabled = false;
      delete button.dataset.shopmonkeyRefreshDisabled;
    }
  });
  hosts.forEach(host => {
    const active = host.id === activeId;
    host.hidden = !loading || !active;
    host.classList.toggle("is-refreshing", Boolean(_temporaryTagCandidates.length));
    const heading = host.querySelector("strong");
    const copy = host.querySelector("small");
    if (heading) heading.textContent = _temporaryTagCandidates.length && title === "Loading Yard Tags"
      ? "Refreshing Yard Tags"
      : title;
    if (copy) copy.textContent = detail;
  });
}

async function _temporaryTagsRestoreSnapshot() {
  if (_temporaryTagCandidates.length) return false;
  const browserSnapshot = window.ShopmonkeyReadCache?.read("yard-tag-candidates");
  if (Array.isArray(browserSnapshot?.value)) {
    _temporaryTagCandidates = browserSnapshot.value;
    _yardTagsRenderDashboard();
    return true;
  }
  try {
    const diskSnapshot = await api("/api/temporary-tags/candidates/snapshot");
    if (!diskSnapshot?.cached || !Array.isArray(diskSnapshot.value)) return false;
    _temporaryTagCandidates = diskSnapshot.value;
    _yardTagsRenderDashboard();
    return true;
  } catch (_) {
    return false;
  }
}

function _temporaryTagsInvalidateShopmonkeySnapshots() {
  window.ShopmonkeyReadCache?.remove("yard-tag-candidates", "projects");
  window.invalidateShopmonkeyProjectData?.();
}

function _temporaryTagId() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, character => {
    const value = Math.random() * 16 | 0;
    return (character === "x" ? value : (value & 3 | 8)).toString(16);
  });
}

function _temporaryTagCandidateKey(record) {
  return `${record.source_type || "record"}:${record.source_id || ""}`;
}

function _temporaryTagCandidateCustomerIds(record) {
  const ids = Array.isArray(record.customer_ids) ? record.customer_ids : [record.customer_id || ""];
  return ids.map(value => String(value || "") || "__unassigned__");
}

function _temporaryTagAttr(value) {
  return esc(value).replace(/"/g, "&quot;");
}

function _temporaryTagFormatDate(value) {
  const raw = String(value || "").trim();
  const iso = raw.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (iso) return `${iso[2]}/${iso[3]}/${iso[1].slice(-2)}`;
  const digits = raw.replace(/\D/g, "");
  if (digits.length >= 8 && /^(?:19|20)/.test(digits)) {
    return `${digits.slice(4, 6)}/${digits.slice(6, 8)}/${digits.slice(2, 4)}`;
  }
  if (digits.length >= 8) return `${digits.slice(0, 2)}/${digits.slice(2, 4)}/${digits.slice(6, 8)}`;
  const short = digits.slice(0, 6);
  if (short.length <= 2) return short;
  if (short.length <= 4) return `${short.slice(0, 2)}/${short.slice(2)}`;
  return `${short.slice(0, 2)}/${short.slice(2, 4)}/${short.slice(4)}`;
}

function _temporaryTagsAutomaticName(items, createdAt) {
  const agencies = [];
  const seen = new Set();
  (items || []).forEach(item => {
    const agency = String(item.agency || "").trim();
    const key = agency.toLowerCase();
    if (agency && !seen.has(key)) { seen.add(key); agencies.push(agency); }
  });
  const parsed = new Date(createdAt || Date.now());
  const date = Number.isNaN(parsed.getTime()) ? new Date() : parsed;
  const dateLabel = [
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"), date.getFullYear(),
  ].join("-");
  const suffix = ` - ${dateLabel}`;
  const prefix = agencies.length ? agencies.join(" + ") : "Yard Tags";
  return `${prefix.slice(0, Math.max(1, 160 - suffix.length))}${suffix}`;
}

function _temporaryTagDateIsValid(value) {
  const match = String(value || "").match(/^(\d{2})\/(\d{2})\/(\d{2})$/);
  if (!match) return false;
  const month = Number(match[1]);
  const day = Number(match[2]);
  const year = 2000 + Number(match[3]);
  const parsed = new Date(year, month - 1, day);
  return parsed.getFullYear() === year && parsed.getMonth() === month - 1 && parsed.getDate() === day;
}

function _temporaryTagMissingFields(record) {
  const missing = [];
  if (!String(record.agency || "").trim()) missing.push("Agency");
  const vinLength = String(record.vin || "").replace(/[^A-Za-z0-9]/g, "").length;
  if (vinLength !== 17) missing.push("Full 17-character VIN");
  if (record.source_type !== "shopmonkey_vehicle" && !String(record.quote_number || "").trim()) {
    missing.push("Order / Quote #");
  }
  if (!_temporaryTagDateIsValid(_temporaryTagFormatDate(record.date_received))) missing.push("Date received");
  return missing;
}

function _temporaryTagsMarkDirty() {
  _temporaryTagBatchDirty = true;
  _temporaryTagBatchPrinted = false;
  if (_temporaryTagActive) _temporaryTagActive.batch_printed = false;
  _temporaryTagsSetStatus("Unsaved changes", "pending");
}

function _temporaryTagsResizeAgencyField(control) {
  if (!control) return;
  control.style.height = "auto";
  const height = Math.min(Math.max(control.scrollHeight, 34), 92);
  control.style.height = `${height}px`;
  control.style.overflowY = control.scrollHeight > 92 ? "auto" : "hidden";
}

function _temporaryTagLabel(record, fallback = "Vehicle") {
  const vehicle = record.vehicle_summary || fallback;
  const unit = record.unit_number ? ` · Unit ${record.unit_number}` : "";
  const vin = record.vin ? ` · VIN ${String(record.vin)}` : "";
  return `${vehicle}${unit}${vin}`;
}

function _temporaryTagsSetStatus(text, state = "") {
  const host = $("temporary-tags-save-state");
  if (!host) return;
  host.textContent = text;
  host.dataset.state = state;
}

function _yardTagsDeliveredDate(record) {
  const parsed = new Date(record.delivered_at || "");
  return Number.isNaN(parsed.getTime()) ? "" : parsed.toLocaleDateString();
}

function _yardTagsDeliveredRecently(record, days = 30) {
  if (!record.delivered) return false;
  const deliveredAt = new Date(record.delivered_at || "").getTime();
  if (!Number.isFinite(deliveredAt)) return false;
  const now = Date.now();
  return deliveredAt <= now && deliveredAt >= now - days * 24 * 60 * 60 * 1000;
}

function _yardTagIsTagged(record) {
  return Boolean(
    record.yard_tag_tagged
    || record.yard_tag_physical_confirmed
    || record.yard_tag_inspection_passed,
  );
}

function _yardTagPrintedLabel(value, confirmed = false) {
  const printed = new Date(value || "");
  if (Number.isNaN(printed.getTime())) return confirmed ? "Printed · date unavailable" : "Never printed";
  const date = printed.toLocaleDateString(undefined, {
    month: "2-digit", day: "2-digit", year: "2-digit",
  });
  const time = printed.toLocaleTimeString(undefined, {
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
  return `Printed on ${date} at ${time}`;
}

function _yardTagsVehicleCard(record, actionMode = "") {
  const key = _temporaryTagCandidateKey(record);
  const icon = window.vehicleYardStatusIcon?.({
    atDtm: Boolean(record.vehicle_at_dtm), tagged: _yardTagIsTagged(record),
  }) || "";
  const details = [
    record.unit_number ? `Unit ${record.unit_number}` : "",
    record.yard_tag_vin_correction_required
      ? `Full VIN required · Current ${record.vin || "missing"}`
      : record.vin ? `VIN ${record.vin}` : "VIN missing",
    record.order_label || "",
    record.source_type === "vehicle_tag_record" ? record.project_status || "Not linked to Shopmonkey" : "",
    record.delivered ? `Delivered ${_yardTagsDeliveredDate(record) || "date unavailable"}` : "",
  ].filter(Boolean).join(" · ");
  let actions = "";
  if (actionMode === "needs" || actionMode === "tagged") {
    const moreMenu = actionMode === "tagged" ? `<div class="yard-tags-card-menu">
      <button class="yard-tags-card-menu-trigger" type="button" aria-label="More vehicle tag actions" aria-haspopup="menu" aria-expanded="false" data-yard-tag-action="menu" data-yard-tag-candidate-key="${_temporaryTagAttr(key)}">•••</button>
      <div class="yard-tags-card-menu-items" role="menu" hidden>
        <button type="button" role="menuitem" data-yard-tag-action="unmark" data-yard-tag-candidate-key="${_temporaryTagAttr(key)}">Mark as untagged</button>
      </div>
    </div>` : "";
    if (record.yard_tag_exists) {
      actions = `<div class="yard-tags-vehicle-actions">
        <button class="btn btn-secondary btn-sm" type="button" data-yard-tag-action="edit" data-yard-tag-candidate-key="${_temporaryTagAttr(key)}">Edit Tag</button>
        <span class="yard-tags-print-action"><button class="btn btn-secondary btn-sm" type="button" data-yard-tag-action="print" data-yard-tag-candidate-key="${_temporaryTagAttr(key)}">Print Tag</button><small>${esc(_yardTagPrintedLabel(record.yard_tag_last_printed_at, record.yard_tag_printed_confirmed))}</small></span>
        ${actionMode === "needs" ? `<button class="btn btn-secondary btn-sm yard-tags-mark-tagged" type="button" data-yard-tag-action="mark" data-yard-tag-candidate-key="${_temporaryTagAttr(key)}">Mark Vehicle as Tagged</button>` : ""}
        ${moreMenu}
      </div>`;
    } else {
      actions = `<div class="yard-tags-vehicle-actions"><button class="btn btn-secondary btn-sm" type="button" data-yard-tag-action="create" data-yard-tag-candidate-key="${_temporaryTagAttr(key)}">Create Tag</button>${moreMenu}</div>`;
    }
  }
  if (actionMode === "correction" && record.yard_tag_exists) {
    actions = `<div class="yard-tags-vehicle-actions"><button class="btn btn-primary btn-sm" type="button" data-yard-tag-action="edit" data-yard-tag-candidate-key="${_temporaryTagAttr(key)}">Add Full VIN</button></div>`;
  }
  return `<article class="yard-tags-vehicle-card">
    <div class="yard-tags-vehicle-card-heading"><div><strong>${esc(record.vehicle_summary || "Vehicle")}</strong><span>${esc(record.agency || "Unassigned customer")}</span></div>${icon}</div>
    <p>${esc(details)}</p>
    ${actions}
  </article>`;
}

function _yardTagsRenderDashboard() {
  const active = _temporaryTagCandidates.filter(record => !record.delivered);
  const tagged = active.filter(_yardTagIsTagged);
  const needsTag = active.filter(
    record => record.vehicle_at_dtm && !_yardTagIsTagged(record),
  );
  const deliveredRecently = _temporaryTagCandidates
    .filter(record => _yardTagsDeliveredRecently(record))
    .sort((left, right) => new Date(right.delivered_at).getTime() - new Date(left.delivered_at).getTime());
  const vinCorrections = _temporaryTagCandidates.filter(
    record => record.yard_tag_exists && record.yard_tag_vin_correction_required,
  );
  const neededHost = $("yard-tags-needed");
  const taggedHost = $("yard-tags-tagged");
  const deliveredHost = $("yard-tags-delivered-list");
  const correctionPanel = $("yard-tags-vin-corrections");
  const correctionHost = $("yard-tags-vin-correction-list");
  if (!neededHost || !taggedHost || !deliveredHost || !correctionPanel || !correctionHost) return;
  $("yard-tags-needed-count").textContent = String(needsTag.length);
  $("yard-tags-tagged-count").textContent = String(tagged.length);
  $("yard-tags-needed-icon").innerHTML = window.vehicleYardStatusIcon?.({atDtm: true}) || "";
  $("yard-tags-tagged-icon").innerHTML = window.vehicleYardStatusIcon?.({tagged: true}) || "";
  $("yard-tags-delivered-open").textContent = `Delivered in Last 30 Days (${deliveredRecently.length})`;
  correctionPanel.hidden = vinCorrections.length === 0;
  $("yard-tags-vin-correction-count").textContent = String(vinCorrections.length);
  correctionHost.innerHTML = vinCorrections.map(
    record => _yardTagsVehicleCard(record, "correction"),
  ).join("");
  neededHost.innerHTML = needsTag.length
    ? needsTag.map(record => _yardTagsVehicleCard(record, "needs")).join("")
    : `<p class="yard-tags-empty">Every vehicle currently tagged “Vehicle at DTM” is marked as tagged.</p>`;
  taggedHost.innerHTML = tagged.length
    ? tagged.map(record => _yardTagsVehicleCard(record, "tagged")).join("")
    : `<p class="yard-tags-empty">No active vehicles are marked as tagged yet.</p>`;
  deliveredHost.innerHTML = deliveredRecently.length
    ? deliveredRecently.map(record => _yardTagsVehicleCard(record)).join("")
    : `<p class="yard-tags-empty">No Shopmonkey orders moved to Delivered in the last 30 days.</p>`;
  _yardTagsSelectTab(_yardTagsActiveTab);
}

function _yardTagsSelectTab(tab) {
  _yardTagsActiveTab = tab === "tagged" ? "tagged" : "needed";
  document.querySelectorAll("[data-yard-tags-tab]").forEach(button => {
    const active = button.dataset.yardTagsTab === _yardTagsActiveTab;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", active ? "true" : "false");
    button.tabIndex = active ? 0 : -1;
  });
  $("yard-tags-needed-view").hidden = _yardTagsActiveTab !== "needed";
  $("yard-tags-tagged-view").hidden = _yardTagsActiveTab !== "tagged";
}

function _yardTagsOpenDeliveredModal() {
  const modal = $("yard-tags-delivered-modal");
  modal.hidden = false;
  modal.classList.add("open");
}

function _yardTagsCloseDeliveredModal() {
  const modal = $("yard-tags-delivered-modal");
  modal.classList.remove("open");
  modal.hidden = true;
}

function _yardTagClosePrintDialog(confirmed = false) {
  const modal = $("yard-tag-print-modal");
  modal.classList.remove("open");
  modal.hidden = true;
  const resolve = _yardTagPrintDialogResolve;
  _yardTagPrintDialogResolve = null;
  if (resolve) resolve(confirmed);
}

function _yardTagOpenPrintDialog(count = 1) {
  if (_yardTagPrintDialogResolve) _yardTagClosePrintDialog(false);
  const total = Math.max(1, Number(count) || 1);
  $("yard-tag-print-intro").textContent = total === 1
    ? "Before printing, load one yard-tag sheet into the DTM tag printer in the orientation shown below."
    : `Before printing, load ${total} yard-tag sheets into the DTM tag printer in the orientation shown below.`;
  $("yard-tag-print-confirm").textContent = total === 1 ? "Print Tag" : `Print ${total} Tags`;
  const modal = $("yard-tag-print-modal");
  modal.hidden = false;
  modal.classList.add("open");
  setTimeout(() => $("yard-tag-print-confirm")?.focus(), 0);
  return new Promise(resolve => { _yardTagPrintDialogResolve = resolve; });
}

function _singleTagSetStatus(message = "", state = "") {
  const host = $("yard-tag-single-status");
  if (!host) return;
  host.hidden = !message;
  host.textContent = message;
  host.classList.toggle("is-success", state === "success");
}

function _yardTagOpenConfirmation(result) {
  const confirmation = result?.tag_confirmation;
  if (!confirmation || !Array.isArray(confirmation.vehicles)) return;
  _yardTagConfirmation = confirmation;
  const vehicles = confirmation.vehicles;
  const count = vehicles.length;
  const trackableCount = Number(confirmation.trackable_count || 0);
  const untagging = confirmation.action === "untag";
  $("yard-tag-confirm-title").textContent = untagging
    ? `Mark ${count === 1 ? "Vehicle" : "Vehicles"} as Untagged?`
    : `Mark ${count === 1 ? "Vehicle" : "Vehicles"} as Tagged?`;
  $("yard-tag-confirm-intro").textContent = untagging
    ? `${count === 1 ? "This vehicle" : "These vehicles"} will return to No tag. Saved tag details and print history will be kept.`
    : confirmation.printed
      ? `${count === 1 ? "The yard tag was" : "The yard tags were"} sent to ${confirmation.printer_name || "the default printer"}. Only continue after confirming ${count === 1 ? "the tag is" : "the tags are"} physically mounted.`
      : `Only continue after confirming ${count === 1 ? "this vehicle has" : "these vehicles have"} a temporary tag physically mounted.`;
  $("yard-tag-confirm-warning").innerHTML = untagging
    ? "<strong>Correct a tagged-status mistake.</strong> This changes the Shopmonkey intake inspection from Green to Yellow. It does not erase the saved tag or its print history."
    : "<strong>Confirm the physical tag—not the print job.</strong> Continuing will set “Temporary Tag Printed and mounted to front” to Green in the Shopmonkey Vehicle — Intake inspection. If that inspection does not exist, the app will add it from the Shopmonkey template first.";
  $("yard-tag-confirm-list").innerHTML = vehicles.map(vehicle => {
    const title = vehicle.vehicle_summary || vehicle.agency || "Vehicle";
    const detail = [
      vehicle.agency,
      vehicle.unit_number ? `Unit ${vehicle.unit_number}` : "",
      vehicle.quote_number ? `Order ${vehicle.quote_number}` : "",
    ].filter(Boolean).join(" · ");
    return `<div class="yard-tag-confirm-vehicle${vehicle.trackable ? "" : " is-untrackable"}">
      <strong>${esc(title)}</strong><span>${esc(detail || "Yard tag")}</span>
      <em>${vehicle.trackable ? esc(vehicle.vin) : "Full VIN required"}</em>
    </div>`;
  }).join("");
  const note = $("yard-tag-confirm-note");
  const unavailable = count - trackableCount;
  note.hidden = unavailable === 0;
  note.textContent = unavailable
    ? `${unavailable} ${unavailable === 1 ? "tag has" : "tags have"} no full VIN and cannot be tracked automatically.`
    : "";
  const save = $("yard-tag-confirm-save");
  save.disabled = trackableCount === 0;
  save.textContent = untagging
    ? (trackableCount === 1 ? "Mark as Untagged" : `Mark ${trackableCount} as Untagged`)
    : (trackableCount === 1 ? "Mark as Tagged" : `Mark ${trackableCount} as Tagged`);
  const modal = $("yard-tag-confirm-modal");
  modal.hidden = false;
  modal.classList.add("open");
  setTimeout(() => (trackableCount ? save : $("yard-tag-confirm-later"))?.focus(), 0);
}

function _yardTagOpenMarkConfirmation(record) {
  const orderIds = Array.from(new Set(
    (record.source_ids || [record.source_id]).map(value => String(value || "").trim()).filter(Boolean),
  ));
  const vin = String(record.vin || "").toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 17);
  _yardTagOpenConfirmation({tag_confirmation: {
    action: "tag",
    printed: false,
    vehicles: [{
      agency: record.agency || "",
      vehicle_summary: record.vehicle_summary || "Vehicle",
      unit_number: record.unit_number || "",
      quote_number: record.quote_number || record.order_label || "",
      vin,
      order_ids: orderIds,
      record_id: record.yard_tag_record_id || "",
      trackable: vin.length === 17 && orderIds.length > 0,
    }],
    trackable_count: vin.length === 17 && orderIds.length > 0 ? 1 : 0,
  }});
}

function _yardTagOpenUntagConfirmation(record) {
  const orderIds = Array.from(new Set(
    (record.source_ids || [record.source_id]).map(value => String(value || "").trim()).filter(Boolean),
  ));
  const vin = String(record.vin || "").toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 17);
  _yardTagOpenConfirmation({tag_confirmation: {
    action: "untag",
    printed: false,
    vehicles: [{
      agency: record.agency || "",
      vehicle_summary: record.vehicle_summary || "Vehicle",
      unit_number: record.unit_number || "",
      quote_number: record.quote_number || record.order_label || "",
      vin,
      order_ids: orderIds,
      record_id: record.yard_tag_record_id || "",
      trackable: vin.length === 17 && orderIds.length > 0,
    }],
    trackable_count: vin.length === 17 && orderIds.length > 0 ? 1 : 0,
  }});
}

function _yardTagCloseConfirmation() {
  const modal = $("yard-tag-confirm-modal");
  modal.classList.remove("open");
  modal.hidden = true;
  _yardTagConfirmation = null;
}

async function _yardTagDismissConfirmation() {
  const printed = Boolean(_yardTagConfirmation?.printed);
  _yardTagCloseConfirmation();
  if (printed) await _temporaryTagsLoad({refreshCandidates: true});
}

async function _yardTagConfirmTagged() {
  if (!_yardTagConfirmation) return;
  const confirmation = _yardTagConfirmation;
  const button = $("yard-tag-confirm-save");
  const original = button.textContent;
  button.disabled = true;
  button.textContent = "Saving…";
  try {
    const untagging = confirmation.action === "untag";
    const orderIds = Array.from(new Set(
      confirmation.vehicles.flatMap(vehicle => vehicle.order_ids || []),
    ));
    const recordId = confirmation.vehicles.length === 1
      ? confirmation.vehicles[0].record_id || ""
      : "";
    const result = untagging
      ? await api("/api/temporary-tags/mark-untagged", {
        order_ids: orderIds,
        record_id: recordId,
      })
      : confirmation.batch_id
        ? await api("/api/temporary-tags/confirm-tagged", {
          batch_id: confirmation.batch_id,
          item_ids: confirmation.item_ids || [],
        })
        : await api("/api/temporary-tags/mark-tagged", {
        order_ids: Array.from(new Set(
          confirmation.vehicles.flatMap(vehicle => vehicle.order_ids || []),
        )),
          record_id: recordId,
        });
    if (!result?.ok) throw new Error(
      result?.detail || result?.error || "Tagged status could not be saved",
    );
    _temporaryTagsInvalidateShopmonkeySnapshots();
    _yardTagCloseConfirmation();
    toast(result.message || (untagging ? "Vehicle moved to No tag" : "Vehicle tagged status saved"), "success");
    await _temporaryTagsLoad({refreshCandidates: true});
  } catch (error) {
    toast(error?.message || "Vehicle tag status could not be saved", "error");
    button.disabled = false;
    button.textContent = original;
  }
}

function _singleTagSearchText(record) {
  return [
    record.agency, record.vehicle_summary, record.vin, record.unit_number,
    record.order_label, ...(record.order_tags || []), ...(record.customer_tags || []),
    ...(record.vehicle_tags || []),
  ].join(" ").toLowerCase();
}

function _singleTagRenderCandidates() {
  const host = $("yard-tag-single-results");
  if (!host) return;
  const query = String($("yard-tag-single-search")?.value || "").trim().toLowerCase();
  const candidates = _temporaryTagCandidates
    .filter(record => !record.delivered && !record.archived)
    .filter(record => !query || _singleTagSearchText(record).includes(query));
  host.innerHTML = candidates.length ? candidates.map(record => {
    const key = _temporaryTagCandidateKey(record);
    const detail = [
      record.agency || "Unassigned customer",
      record.unit_number ? `Unit ${record.unit_number}` : "",
      record.vin ? `VIN ${record.vin}` : "VIN missing",
    ].filter(Boolean).join(" · ");
    return `<button class="yard-tag-single-option" type="button" data-yard-tag-single-candidate="${_temporaryTagAttr(key)}">
      <strong>${esc(record.vehicle_summary || "Vehicle")}</strong><span>${esc(detail)}</span><small>${esc(record.order_label || (record.source_type === "shopmonkey_vehicle" ? "No order yet" : ""))}</small>
    </button>`;
  }).join("") : `<p class="yard-tag-single-empty">${query ? "No Shopmonkey vehicles match this search." : "No active Shopmonkey vehicles are available."}</p>`;
}

function _singleTagShowPicker() {
  _singleTagDraft = null;
  _singleTagBatch = null;
  _singleTagEditingItemId = "";
  $("yard-tag-single-editor").hidden = true;
  $("yard-tag-single-picker").hidden = false;
  $("yard-tag-single-search").value = "";
  _singleTagSetStatus();
  _singleTagRenderCandidates();
  setTimeout(() => $("yard-tag-single-search")?.focus(), 0);
}

function _singleTagShowEditor(candidate = null, saved = null) {
  _singleTagBatch = saved?.batch ? JSON.parse(JSON.stringify(saved.batch)) : null;
  _singleTagEditingItemId = String(saved?.item?.item_id || "");
  _singleTagDraft = saved?.item ? {...saved.item} : candidate ? {
    ...candidate,
    source_id: String(candidate.source_id || ""),
    item_id: _temporaryTagId(),
  } : {
    item_id: _temporaryTagId(), source_type: "manual", source_id: "",
    source_label: "Manual entry", agency: "", vin: "", quote_number: "",
    date_received: "", vehicle_summary: "", unit_number: "",
  };
  $("yard-tag-single-picker").hidden = true;
  $("yard-tag-single-editor").hidden = false;
  $("yard-tag-single-change").hidden = Boolean(saved);
  $("yard-tag-single-another").hidden = Boolean(saved);
  $("yard-tag-single-download").hidden = Boolean(saved);
  $("yard-tag-single-save").hidden = !saved;
  const display = candidate || saved?.item || _singleTagDraft;
  $("yard-tag-single-selected").innerHTML = display?.source_type !== "manual"
    ? `<strong>${esc(display?.vehicle_summary || "Vehicle")}</strong>${esc([display?.agency, display?.order_label || (display?.source_type === "shopmonkey_vehicle" ? "No order yet" : ""), display?.unit_number ? `Unit ${display.unit_number}` : ""].filter(Boolean).join(" · "))}`
    : `<strong>Manual yard tag · not connected</strong>No Shopmonkey data or automatic tracking is associated with this tag.`;
  $("yard-tag-single-agency").value = _singleTagDraft.agency || "";
  $("yard-tag-single-vin").value = _singleTagDraft.vin || "";
  $("yard-tag-single-quote").value = _singleTagDraft.quote_number || "";
  $("yard-tag-single-date").value = _temporaryTagFormatDate(_singleTagDraft.date_received);
  _temporaryTagsResizeAgencyField($("yard-tag-single-agency"));
  _singleTagSetStatus();
}

function _singleTagReadDraft() {
  if (!_singleTagDraft) return null;
  _singleTagDraft.agency = String($("yard-tag-single-agency")?.value || "").trim();
  _singleTagDraft.vin = String($("yard-tag-single-vin")?.value || "")
    .toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 17);
  _singleTagDraft.quote_number = String($("yard-tag-single-quote")?.value || "").trim();
  _singleTagDraft.date_received = _temporaryTagFormatDate($("yard-tag-single-date")?.value || "");
  $("yard-tag-single-vin").value = _singleTagDraft.vin;
  $("yard-tag-single-date").value = _singleTagDraft.date_received;
  return _singleTagDraft;
}

function _singleTagValidation() {
  const item = _singleTagReadDraft();
  if (!item) return ["Select a Shopmonkey vehicle or explicitly choose manual entry."];
  const missing = [];
  if (!item.agency) missing.push("Agency");
  if (item.vin.length !== 17) missing.push("full 17-character VIN");
  if (item.source_type !== "shopmonkey_vehicle" && !item.quote_number) missing.push("Order / Quote #");
  if (!_temporaryTagDateIsValid(item.date_received)) missing.push("Date received (MM/DD/YY)");
  return missing;
}

async function _singleTagSave() {
  const missing = _singleTagValidation();
  if (missing.length) {
    _singleTagSetStatus(`Complete: ${missing.join(", ")}.`);
    return null;
  }
  if (!_singleTagBatch) {
    const created = await api("/api/temporary-tags/new", {});
    if (!created?.ok) throw new Error(created?.error || "A yard tag could not be created");
    _singleTagBatch = created.record;
  }
  const itemIndex = (_singleTagBatch.items || []).findIndex(
    item => item.item_id === _singleTagDraft.item_id,
  );
  if (itemIndex >= 0) _singleTagBatch.items[itemIndex] = {..._singleTagDraft};
  else _singleTagBatch.items = [...(_singleTagBatch.items || []), {..._singleTagDraft}];
  _singleTagBatch.name = _temporaryTagsAutomaticName(
    _singleTagBatch.items, _singleTagBatch.created_at,
  );
  const saved = await api("/api/temporary-tags/save", _singleTagBatch);
  if (!saved?.ok) throw new Error(saved?.error || "The yard tag could not be saved");
  _singleTagBatch = saved.record;
  const index = _temporaryTagBatches.findIndex(batch => batch.batch_id === saved.record.batch_id);
  if (index >= 0) _temporaryTagBatches[index] = saved.record;
  else _temporaryTagBatches.unshift(saved.record);
  return saved.record;
}

async function _singleTagDownload() {
  const button = $("yard-tag-single-download");
  const original = button.textContent;
  button.disabled = true;
  button.textContent = "Preparing…";
  try {
    const batch = await _singleTagSave();
    if (!batch) return;
    if (window.pywebview?.api?.save_temporary_tag_pdf) {
      const saved = await window.pywebview.api.save_temporary_tag_pdf(batch.batch_id);
      if (!saved?.ok) throw new Error(saved?.error || "The yard-tag PDF could not be saved");
      if (saved.cancelled) return;
    } else {
      const link = document.createElement("a");
      link.href = `/api/temporary-tags/download/${encodeURIComponent(batch.batch_id)}`;
      link.download = batch.pdf_filename || "yard-tag.pdf";
      document.body.appendChild(link); link.click(); link.remove();
    }
    _singleTagSetStatus("Yard-tag PDF downloaded.", "success");
  } catch (error) {
    _singleTagSetStatus(error?.message || "The yard-tag PDF could not be downloaded.");
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

async function _singleTagSaveOnly() {
  const button = $("yard-tag-single-save");
  const original = button.textContent;
  button.disabled = true;
  button.textContent = "Saving…";
  try {
    if (!await _singleTagSave()) return;
    _singleTagSetStatus("Yard tag saved.", "success");
    await _temporaryTagsLoad({refreshCandidates: true});
  } catch (error) {
    _singleTagSetStatus(error?.message || "The yard tag could not be saved.");
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

async function _singleTagPrint() {
  const button = $("yard-tag-single-print");
  const original = button.textContent;
  button.disabled = true;
  button.textContent = "Preparing…";
  try {
    const batch = await _singleTagSave();
    if (!batch) return;
    if (!await _yardTagOpenPrintDialog(1)) return;
    button.textContent = "Printing…";
    const result = _singleTagEditingItemId
      ? await api("/api/temporary-tags/print-tag", {
        batch_id: batch.batch_id, item_id: _singleTagEditingItemId,
      })
      : await api("/api/temporary-tags/print-pdf", {
        batch_id: batch.batch_id, allow_incomplete: false,
      });
    if (!result?.ok) throw new Error(result?.error || "The yard tag could not be printed");
    _singleTagSetStatus(result.message || "Yard tag sent to the default printer.", "success");
    _yardTagOpenConfirmation(result);
  } catch (error) {
    _singleTagSetStatus(error?.message || "The yard tag could not be printed.");
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

async function _singleTagCreateAnother() {
  const item = _singleTagReadDraft();
  if (!item) return;
  try {
    if (!_singleTagBatch) {
      const created = await api("/api/temporary-tags/new", {});
      if (!created?.ok) throw new Error(created?.error || "A tag batch could not be created");
      _singleTagBatch = created.record;
    }
    const itemIndex = (_singleTagBatch.items || []).findIndex(
      record => record.item_id === item.item_id,
    );
    if (itemIndex >= 0) _singleTagBatch.items[itemIndex] = {...item};
    else _singleTagBatch.items = [...(_singleTagBatch.items || []), {...item}];
    _singleTagBatch.name = _temporaryTagsAutomaticName(
      _singleTagBatch.items, _singleTagBatch.created_at,
    );
    _temporaryTagActive = _singleTagBatch;
    _singleTagClose();
    _temporaryTagsShowWorkspace("free");
    _temporaryTagsRenderItems();
    _temporaryTagsMarkDirty();
  } catch (error) {
    _singleTagSetStatus(error?.message || "The tag could not be moved into a batch.");
  }
}

function _singleTagOpen(candidate = null) {
  $("temporary-tags-workspace").hidden = true;
  $("yard-tags-dashboard").hidden = false;
  const modal = $("yard-tag-single-modal");
  $("yard-tag-single-title").textContent = "Create New Yard Tag";
  modal.hidden = false;
  modal.classList.add("open");
  if (candidate) _singleTagShowEditor(candidate);
  else _singleTagShowPicker();
}

function _yardTagsEditSavedTag(record, title = "Edit Yard Tag") {
  const sourceBatch = _temporaryTagBatches.find(
    value => value.batch_id === record.yard_tag_batch_id,
  );
  const authoritativeItem = record.yard_tag_item;
  const legacyItem = sourceBatch?.items?.find(
    value => value.item_id === record.yard_tag_item_id,
  );
  const item = authoritativeItem || legacyItem;
  if (!item) {
    toast("The saved yard tag could not be found. Refresh Yard Tags and try again.", "error");
    return;
  }
  const batch = sourceBatch ? JSON.parse(JSON.stringify(sourceBatch)) : {
    batch_id: _temporaryTagId(),
    name: _temporaryTagsAutomaticName([item], new Date().toISOString()),
    created_at: new Date().toISOString(),
    items: [],
  };
  const itemIndex = (batch.items || []).findIndex(value => value.item_id === item.item_id);
  if (itemIndex >= 0) batch.items[itemIndex] = {...item};
  else batch.items = [...(batch.items || []), {...item}];
  $("temporary-tags-workspace").hidden = true;
  $("yard-tags-dashboard").hidden = false;
  $("yard-tag-single-title").textContent = title;
  const modal = $("yard-tag-single-modal");
  modal.hidden = false;
  modal.classList.add("open");
  _singleTagShowEditor(record, {batch, item});
}

function _singleTagClose() {
  const modal = $("yard-tag-single-modal");
  modal.classList.remove("open");
  modal.hidden = true;
  _singleTagEditingItemId = "";
}

function _temporaryTagsShowWorkspace(kind = "free") {
  _temporaryTagBatchKind = kind === "customer" ? "customer" : "free";
  _temporaryTagCreateMode = "batch";
  $("yard-tags-dashboard").hidden = true;
  $("temporary-tags-workspace").hidden = false;
  $("temporary-tags-page-title").textContent = _temporaryTagBatchKind === "customer"
    ? `${_temporaryTagCustomerScopeName || "Customer"} Tag Batch` : "Custom Tag Batch";
  $("temporary-tags-page-subtitle").textContent = _temporaryTagBatchKind === "customer"
    ? "Review every available Shopmonkey vehicle for this customer"
    : "Search Shopmonkey, choose vehicles, and build a custom batch";
  $("temporary-tags-picker").hidden = _temporaryTagBatchKind === "customer";
  $("temporary-tags-customer-guidance").hidden = _temporaryTagBatchKind !== "customer";
  $("temporary-tags-customer-name").textContent =
    `${_temporaryTagCustomerScopeName || "Customer"} vehicles`;
  if ($("temporary-tags-agency-override")) {
    $("temporary-tags-agency-override").value = _temporaryTagCustomerScopeName || "";
  }
  $("temporary-tags-workspace").classList.toggle(
    "is-customer-batch", _temporaryTagBatchKind === "customer",
  );
  _temporaryTagsRenderCandidates();
  _temporaryTagsRenderItems();
}

function _yardTagsShowDashboard() {
  $("temporary-tags-workspace").hidden = true;
  $("yard-tags-dashboard").hidden = false;
  _yardTagsActiveTab = "needed";
  _yardTagsRenderDashboard();
}

async function _yardTagsStart(mode) {
  _temporaryTagCustomerScope = "";
  _temporaryTagCustomerScopeName = "";
  _temporaryTagSelectedCandidates.clear();
  await _temporaryTagsNew();
  _temporaryTagsShowWorkspace(mode === "customer" ? "customer" : "free");
}

function _temporaryTagsValidation() {
  const warnings = [];
  (_temporaryTagActive?.items || []).forEach((item, index) => {
    const missing = [];
    if (!String(item.agency || "").trim()) missing.push("agency");
    const vin = String(item.vin || "").replace(/[^A-Za-z0-9]/g, "");
    if (!vin || vin.length < 4) missing.push("vin");
    if (!String(item.quote_number || "").trim()) missing.push("quote_number");
    if (!_temporaryTagDateIsValid(item.date_received)) missing.push("date_received");
    if (missing.length) warnings.push({
      item_id: item.item_id,
      label: _temporaryTagLabel(item, `Tag ${index + 1}`),
      missing,
    });
  });
  return {complete: Boolean(_temporaryTagActive?.items?.length) && !warnings.length, warnings};
}

function _temporaryTagsApplyValidation() {
  const validation = _temporaryTagsValidation();
  const banner = $("temporary-tags-warning");
  const labelByField = {
    agency: "Agency",
    vin: "VIN",
    quote_number: "Quote number",
    date_received: "Date received",
  };
  document.querySelectorAll("[data-temporary-tag-item]").forEach(row => {
    const warning = validation.warnings.find(item => item.item_id === row.dataset.temporaryTagItem);
    row.classList.toggle("temporary-tags-item--warning", Boolean(warning));
    row.querySelectorAll("[data-temporary-tag-field]").forEach(input => {
      input.classList.toggle("field-missing", Boolean(warning?.missing.includes(input.dataset.temporaryTagField)));
    });
    const chip = row.querySelector("[data-temporary-tag-missing]");
    if (chip) {
      chip.hidden = !warning;
      chip.textContent = warning
        ? `Missing: ${warning.missing.map(field => labelByField[field]).join(", ")}`
        : "";
    }
  });
  if (!_temporaryTagActive?.items?.length) {
    banner.hidden = true;
  } else if (validation.warnings.length) {
    const fieldCount = validation.warnings.reduce((total, warning) => total + warning.missing.length, 0);
    banner.hidden = false;
    banner.innerHTML = `<strong>${validation.warnings.length} tag${validation.warnings.length === 1 ? "" : "s"} need attention.</strong> ${fieldCount} required field${fieldCount === 1 ? " is" : "s are"} missing. You can save now; opening or printing will ask for confirmation.`;
  } else {
    banner.hidden = true;
  }
  return validation;
}

function _temporaryTagsVisibleCandidates() {
  const query = String($("temporary-tags-search")?.value || "").trim().toLowerCase();
  const statusFilter = String($("temporary-tags-status-filter")?.value || "all");
  const customerFilter = String($("temporary-tags-customer-filter")?.value || "");
  return _temporaryTagCandidates.filter(record => {
    if (record.delivered || record.archived) return false;
    if (_temporaryTagCustomerScope && !_temporaryTagCandidateCustomerIds(record).includes(_temporaryTagCustomerScope)) return false;
    if (customerFilter && !_temporaryTagCandidateCustomerIds(record).includes(customerFilter)) return false;
    if (statusFilter === "at_dtm" && !record.vehicle_at_dtm) return false;
    if (statusFilter === "needs_tag" && (!record.vehicle_at_dtm || _yardTagIsTagged(record))) return false;
    if (statusFilter === "tagged" && !_yardTagIsTagged(record)) return false;
    if (statusFilter === "missing" && !_temporaryTagMissingFields(record).length) return false;
    if (!query) return true;
    return [
      record.agency, record.vin, record.quote_number, record.date_received,
      record.vehicle_summary, record.unit_number, record.source_label,
      ...(record.order_tags || []), ...(record.customer_tags || []),
      ...(record.vehicle_tags || []),
    ].join(" ").toLowerCase().includes(query);
  });
}

function _temporaryTagsUpdateSelectionControls(visible) {
  const toolbar = $("temporary-tags-selection-toolbar");
  if (!toolbar) return;
  toolbar.hidden = _temporaryTagCreateMode === "single";
  const visibleKeys = visible.map(record => _temporaryTagCandidateKey(record));
  const selectedVisible = visibleKeys.filter(key => _temporaryTagSelectedCandidates.has(key)).length;
  const selectedTotal = _temporaryTagSelectedCandidates.size;
  const selectAll = $("temporary-tags-select-visible");
  if (selectAll) {
    selectAll.disabled = visibleKeys.length === 0;
    selectAll.textContent = visibleKeys.length > 0 && selectedVisible === visibleKeys.length
      ? `Deselect all (${visibleKeys.length})`
      : `Select all (${visibleKeys.length})`;
  }
  if ($("temporary-tags-add-selected")) {
    $("temporary-tags-add-selected").disabled = selectedTotal === 0;
    $("temporary-tags-add-selected").textContent = selectedTotal
      ? `Add selected vehicles (${selectedTotal})`
      : "Add selected vehicles";
  }
}

function _temporaryTagsRenderCandidates() {
  const host = $("temporary-tags-candidates");
  if (!host) return;
  const legend = $("temporary-tags-status-legend");
  if (legend) {
    const needsIcon = window.vehicleYardStatusIcon?.({atDtm: true}) || "";
    const taggedIcon = window.vehicleYardStatusIcon?.({tagged: true}) || "";
    legend.innerHTML = `<span>${needsIcon}<small>At DTM — tag needed</small></span><span>${taggedIcon}<small>Vehicle tagged</small></span>`;
  }
  const validKeys = new Set(_temporaryTagCandidates.map(record => _temporaryTagCandidateKey(record)));
  _temporaryTagSelectedCandidates.forEach(key => {
    if (!validKeys.has(key)) _temporaryTagSelectedCandidates.delete(key);
  });
  const query = String($("temporary-tags-search")?.value || "").trim().toLowerCase();
  const visible = _temporaryTagsVisibleCandidates();
  const scopeLabel = $("temporary-tags-picker-scope");
  if (scopeLabel) scopeLabel.textContent = _temporaryTagCustomerScope
    ? `${_temporaryTagCustomerScopeName || "Selected customer"} orders`
    : "Shopmonkey orders";
  const clearScope = $("temporary-tags-clear-scope");
  if (clearScope) clearScope.hidden = !_temporaryTagCustomerScope;
  const customerSelect = $("temporary-tags-customer-filter");
  if (customerSelect) {
    const selected = customerSelect.value;
    const customers = new Map();
    _temporaryTagCandidates.forEach(record => {
      if (record.delivered || record.archived) return;
      _temporaryTagCandidateCustomerIds(record).forEach(id => {
        if (id && id !== "__unassigned__") customers.set(id, record.agency || "Customer");
      });
    });
    customerSelect.innerHTML = [
      `<option value="">All customers</option>`,
      ...[...customers.entries()].sort((left, right) => left[1].localeCompare(right[1])).map(
        ([id, name]) => `<option value="${_temporaryTagAttr(id)}">${esc(name)}</option>`,
      ),
    ].join("");
    customerSelect.value = customers.has(selected) ? selected : "";
  }
  _temporaryTagsUpdateSelectionControls(visible);
  if (!visible.length) {
    host.innerHTML = `<p class="temporary-tags-candidate-empty">${query ? "No vehicles match this search." : "No Shopmonkey orders are available."}</p>`;
    return;
  }
  host.innerHTML = visible.map(record => {
    const key = _temporaryTagCandidateKey(record);
    const details = [
      record.agency || "Agency missing",
      record.order_label || (record.quote_number ? String(record.quote_number) : record.source_type === "shopmonkey_vehicle" ? "No order yet" : "Order number missing"),
      record.date_received || "Received date missing",
    ].join(" · ");
    const tags = [
      ...(record.order_tags || []),
      ...(record.customer_tags || []),
      ...(record.vehicle_tags || []),
    ];
    const tagged = _yardTagIsTagged(record);
    const statusIcon = window.vehicleYardStatusIcon?.({
      atDtm: Boolean(record.vehicle_at_dtm), tagged,
    }) || "";
    return `<label class="temporary-tags-candidate">
      <input type="${_temporaryTagCreateMode === "single" ? "radio" : "checkbox"}"${_temporaryTagCreateMode === "single" ? ` name="temporary-tag-single-vehicle"` : ""} data-temporary-tag-candidate="${_temporaryTagAttr(key)}"${_temporaryTagSelectedCandidates.has(key) ? " checked" : ""}>
      <span><strong>${esc(_temporaryTagLabel(record))}</strong><small>${esc(details)}</small>${tags.length ? `<small>${esc(tags.join(" · "))}</small>` : ""}</span>
      ${statusIcon ? `<span class="temporary-tags-candidate-status">${statusIcon}</span>` : ""}
    </label>`;
  }).join("");
}

function _temporaryTagsEditableItemMarkup(item, index, {customer = false} = {}) {
  const missing = _temporaryTagMissingFields(item);
  const icon = customer ? (window.vehicleYardStatusIcon?.({
    atDtm: Boolean(item.vehicle_at_dtm), tagged: _yardTagIsTagged(item),
  }) || "") : "";
  const toggle = customer
    ? `<button class="temporary-tags-include is-included" type="button" data-temporary-tag-customer-toggle="${_temporaryTagAttr(_temporaryTagCandidateKey(item))}" aria-pressed="true">✓ Include</button>`
    : `<button class="btn btn-secondary btn-sm" type="button" data-temporary-tag-remove="${_temporaryTagAttr(item.item_id)}">Remove</button>`;
  return `<article class="temporary-tags-item${missing.length ? " temporary-tags-item--warning" : ""}${customer ? " temporary-tags-customer-item is-included" : ""}" data-temporary-tag-item="${_temporaryTagAttr(item.item_id)}">
    <div class="temporary-tags-item-heading">
      <div>${icon}<strong>${customer ? esc(item.vehicle_summary || `Vehicle ${index + 1}`) : `Sheet ${index + 1}`}</strong><span>${esc(_temporaryTagLabel(item, item.source_type === "manual" ? "Manual tag" : "Vehicle tag"))}</span></div>
      ${toggle}
    </div>
    <div class="temporary-tags-item-grid">
      <label>Agency<textarea data-temporary-tag-field="agency" maxlength="200" rows="1" placeholder="Agency name">${esc(item.agency || "")}</textarea></label>
      <label>VIN<input data-temporary-tag-field="vin" maxlength="17" value="${_temporaryTagAttr(item.vin || "")}" placeholder="Full VIN or at least last 4"></label>
      <label>Quote #<input data-temporary-tag-field="quote_number" maxlength="80" value="${_temporaryTagAttr(item.quote_number || "")}" placeholder="Quote number"></label>
      <label>Date received<input data-temporary-tag-field="date_received" type="text" inputmode="numeric" maxlength="8" value="${_temporaryTagAttr(_temporaryTagFormatDate(item.date_received))}" placeholder="MM/DD/YY" aria-label="Date received in MM/DD/YY format"></label>
    </div>
    <div class="temporary-tags-item-footer"><small>${esc(item.source_label || "Manual entry")}</small><span data-temporary-tag-missing${missing.length ? "" : " hidden"}>${missing.length ? esc(`Missing: ${missing.join(", ")}`) : ""}</span></div>
  </article>`;
}

function _temporaryTagsCustomerCandidates() {
  return _temporaryTagCandidates.filter(record => (
    !record.delivered && !record.archived && _temporaryTagCustomerScope &&
    _temporaryTagCandidateCustomerIds(record).includes(_temporaryTagCustomerScope)
  ));
}

function _temporaryTagsItemMatchesCandidate(item, candidate) {
  const candidateIds = new Set(candidate.source_ids || [candidate.source_id]);
  const vin = String(candidate.vin || "").toUpperCase();
  const itemIds = item.source_ids || [item.source_id];
  return itemIds.some(id => candidateIds.has(id)) || (
    vin.length === 17 && String(item.vin || "").toUpperCase() === vin
  );
}

function _temporaryTagsIncludedItem(candidate) {
  return (_temporaryTagActive?.items || []).find(
    item => _temporaryTagsItemMatchesCandidate(item, candidate),
  );
}

function _temporaryTagsRenderItems() {
  const host = $("temporary-tags-items");
  const empty = $("temporary-tags-empty");
  const count = _temporaryTagActive?.items?.length || 0;
  if (_temporaryTagActive) {
    _temporaryTagActive.name = _temporaryTagsAutomaticName(
      _temporaryTagActive.items, _temporaryTagActive.created_at,
    );
  }
  if ($("temporary-tags-count")) $("temporary-tags-count").textContent = `${count} sheet${count === 1 ? "" : "s"}`;
  if ($("temporary-tags-name")) $("temporary-tags-name").textContent = _temporaryTagActive?.name || "Yard Tags";
  if (!host) return;
  if (_temporaryTagBatchKind === "customer") {
    const customerCandidates = _temporaryTagsCustomerCandidates();
    const roster = customerCandidates.map(candidate => {
      const savedItem = _temporaryTagsIncludedItem(candidate);
      return {candidate, item: savedItem ? {...candidate, ...savedItem} : null};
    });
    (_temporaryTagActive?.items || []).forEach(item => {
      if (!customerCandidates.some(candidate => _temporaryTagsItemMatchesCandidate(item, candidate))) {
        roster.push({candidate: item, item});
      }
    });
    roster.sort((left, right) => {
      if (Boolean(left.item) !== Boolean(right.item)) return left.item ? -1 : 1;
      return String(left.candidate.vehicle_summary || "").localeCompare(
        String(right.candidate.vehicle_summary || ""),
      );
    });
    if (empty) {
      empty.hidden = roster.length > 0;
      empty.textContent = roster.length
        ? ""
        : "No active, non-archived Shopmonkey orders are available for this customer.";
    }
    host.innerHTML = roster.map(({candidate, item}, index) => {
      if (item) return _temporaryTagsEditableItemMarkup(item, index, {customer: true});
      const missing = _temporaryTagMissingFields(candidate);
      const tagged = _yardTagIsTagged(candidate);
      const icon = window.vehicleYardStatusIcon?.({
        atDtm: Boolean(candidate.vehicle_at_dtm), tagged,
      }) || "";
      const detail = [
        candidate.unit_number ? `Unit ${candidate.unit_number}` : "",
        candidate.vin ? `VIN ${candidate.vin}` : "VIN missing",
        candidate.order_label || "",
      ].filter(Boolean).join(" · ");
      return `<article class="temporary-tags-customer-excluded${missing.length ? " has-missing" : ""}">
        <div>${icon}<span><strong>${esc(candidate.vehicle_summary || "Vehicle")}</strong><small>${esc(detail)}</small></span></div>
        <span class="temporary-tags-customer-reason">${missing.length ? esc(`Missing: ${missing.join(", ")}`) : tagged ? "Already tagged" : "Excluded from batch"}</span>
        <button class="temporary-tags-include" type="button" data-temporary-tag-customer-toggle="${_temporaryTagAttr(_temporaryTagCandidateKey(candidate))}" aria-pressed="false">Include</button>
      </article>`;
    }).join("");
  } else {
    if (empty) {
      empty.hidden = count > 0;
      empty.textContent = "Select vehicles or add a manual tag. Each vehicle prints on its own Letter sheet with a large tag and matching tear-off tag.";
    }
    host.innerHTML = (_temporaryTagActive?.items || []).map(
      (item, index) => _temporaryTagsEditableItemMarkup(item, index),
    ).join("");
  }
  host.querySelectorAll('textarea[data-temporary-tag-field="agency"]').forEach(_temporaryTagsResizeAgencyField);
  _temporaryTagsApplyValidation();
}

function _temporaryTagsUseBatch(record) {
  _temporaryTagActive = JSON.parse(JSON.stringify(record));
  _temporaryTagBatchDirty = false;
  _temporaryTagBatchPrinted = Boolean(record.batch_printed);
  _temporaryTagsRenderItems();
  const saved = _temporaryTagBatches.some(batch => batch.batch_id === record.batch_id);
  _temporaryTagsSetStatus(
    saved ? (_temporaryTagBatchPrinted ? "Saved · Printed" : "Saved · Not printed") : "Not saved",
    saved ? "saved" : "pending",
  );
}

async function _temporaryTagsNew() {
  try {
    const result = await api("/api/temporary-tags/new", {});
    if (!result?.ok) throw new Error(result?.error || "A new batch could not be created");
    _temporaryTagSelectedCandidates.clear();
    _temporaryTagBatchDirty = false;
    _temporaryTagBatchPrinted = false;
    _temporaryTagsRenderCandidates();
    _temporaryTagsUseBatch(result.record);
  } catch (error) {
    toast(error?.message || "A new tag batch could not be created", "error");
  }
}

function _temporaryTagsShowTaggedWarning(mode, candidates) {
  _temporaryTagPendingTagged = {
    mode,
    keys: candidates.map(candidate => _temporaryTagCandidateKey(candidate)),
  };
  $("temporary-tags-tagged-warning-list").innerHTML = candidates.map(candidate =>
    `<li><strong>${esc(candidate.vehicle_summary || "Vehicle")}</strong><span>${esc([candidate.agency, candidate.unit_number ? `Unit ${candidate.unit_number}` : "", candidate.vin].filter(Boolean).join(" · "))}</span></li>`,
  ).join("");
  const modal = $("temporary-tags-tagged-warning-modal");
  modal.hidden = false;
  modal.classList.add("open");
}

function _temporaryTagsCloseTaggedWarning() {
  const modal = $("temporary-tags-tagged-warning-modal");
  modal.classList.remove("open");
  modal.hidden = true;
}

function _temporaryTagsAddSelected(allowTagged = false) {
  if (!_temporaryTagActive) return;
  const alreadyAdded = new Set((_temporaryTagActive.items || []).map(item => _temporaryTagCandidateKey(item)));
  const selected = _temporaryTagCandidates.filter(candidate => (
    _temporaryTagSelectedCandidates.has(_temporaryTagCandidateKey(candidate)) &&
    !alreadyAdded.has(_temporaryTagCandidateKey(candidate))
  ));
  const tagged = selected.filter(_yardTagIsTagged);
  if (tagged.length && !allowTagged) {
    _temporaryTagsShowTaggedWarning("free", tagged);
    return;
  }
  let added = 0;
  selected.forEach(candidate => {
    const key = _temporaryTagCandidateKey(candidate);
    _temporaryTagActive.items.push({...candidate, item_id: _temporaryTagId()});
    added += 1;
  });
  _temporaryTagSelectedCandidates.clear();
  _temporaryTagsRenderCandidates();
  _temporaryTagsRenderItems();
  if (!added) toast("Select at least one vehicle that is not already in this batch", "info");
  else _temporaryTagsMarkDirty();
}

function _temporaryTagsIncludeCustomerCandidate(candidate) {
  if (!_temporaryTagActive || _temporaryTagsIncludedItem(candidate)) return;
  _temporaryTagActive.items.push({...candidate, item_id: _temporaryTagId()});
  _temporaryTagsRenderItems();
  _temporaryTagsMarkDirty();
}

function _temporaryTagsToggleCustomerCandidate(candidate) {
  const included = _temporaryTagsIncludedItem(candidate);
  if (included) {
    _temporaryTagActive.items = _temporaryTagActive.items.filter(
      item => item.item_id !== included.item_id,
    );
    _temporaryTagsRenderItems();
    _temporaryTagsMarkDirty();
    return;
  }
  if (_yardTagIsTagged(candidate)) {
    _temporaryTagsShowTaggedWarning("customer", [candidate]);
    return;
  }
  _temporaryTagsIncludeCustomerCandidate(candidate);
}

function _temporaryTagsPopulateCustomerBatch() {
  if (!_temporaryTagActive) return;
  _temporaryTagActive.items = _temporaryTagsCustomerCandidates()
    .filter(candidate => !_yardTagIsTagged(candidate))
    .map(candidate => ({...candidate, item_id: _temporaryTagId()}));
  _temporaryTagBatchDirty = Boolean(_temporaryTagActive.items.length);
  _temporaryTagBatchPrinted = false;
  _temporaryTagsRenderItems();
  _temporaryTagsSetStatus(
    _temporaryTagActive.items.length ? "New batch · Not saved" : "No vehicles included",
    "pending",
  );
}

function _yardTagOpenManualWarning(mode) {
  _temporaryTagPendingManualMode = mode === "batch" ? "batch" : "single";
  const modal = $("yard-tag-manual-warning-modal");
  modal.hidden = false;
  modal.classList.add("open");
  setTimeout(() => $("yard-tag-manual-warning-cancel")?.focus(), 0);
}

function _yardTagCloseManualWarning() {
  const modal = $("yard-tag-manual-warning-modal");
  modal.classList.remove("open");
  modal.hidden = true;
}

function _yardTagContinueManual() {
  const mode = _temporaryTagPendingManualMode;
  _temporaryTagPendingManualMode = "";
  _yardTagCloseManualWarning();
  if (mode === "batch") _temporaryTagsAddManual();
  else if (mode === "single") _singleTagShowEditor();
}

async function _singleTagRefreshVehicles() {
  const button = $("yard-tag-single-refresh");
  const original = button.textContent;
  button.disabled = true;
  button.textContent = "Refreshing…";
  try {
    await _temporaryTagsLoad({refreshCandidates: true});
    _singleTagRenderCandidates();
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

function _temporaryTagsAddManual() {
  if (!_temporaryTagActive) return;
  _temporaryTagActive.items.push({
    item_id: _temporaryTagId(), source_type: "manual", source_id: "",
    source_label: "Manual entry", agency: "", vin: "", quote_number: "",
    date_received: "", vehicle_summary: "", unit_number: "",
  });
  _temporaryTagsRenderItems();
  _temporaryTagsMarkDirty();
  const rows = document.querySelectorAll("[data-temporary-tag-item]");
  rows[rows.length - 1]?.querySelector("input")?.focus();
}

async function _temporaryTagsSave() {
  if (!_temporaryTagActive) return null;
  if (!(_temporaryTagActive.items || []).length) {
    toast("Add at least one vehicle before saving this batch", "error");
    return null;
  }
  _temporaryTagsSetStatus("Saving…", "pending");
  const result = await api("/api/temporary-tags/save", _temporaryTagActive);
  if (!result?.ok) throw new Error(result?.error || "The tag batch could not be saved");
  _temporaryTagActive = result.record;
  const index = _temporaryTagBatches.findIndex(batch => batch.batch_id === result.record.batch_id);
  if (index >= 0) _temporaryTagBatches[index] = result.record;
  else _temporaryTagBatches.unshift(result.record);
  _temporaryTagBatchDirty = false;
  result.record.batch_printed = _temporaryTagBatchPrinted;
  _temporaryTagsRenderItems();
  _temporaryTagsSetStatus(
    _temporaryTagBatchPrinted ? "Saved · Printed" : "Saved · Not printed", "saved",
  );
  return result;
}

function _temporaryTagsShowWarning(action, validation) {
  _temporaryTagPendingAction = action;
  const labels = {agency: "Agency", vin: "VIN", quote_number: "Quote number", date_received: "Date received"};
  $("temporary-tags-warning-list").innerHTML = validation.warnings.map(warning =>
    `<li><strong>${esc(warning.label)}</strong><span>${esc(warning.missing.map(field => labels[field]).join(", "))}</span></li>`,
  ).join("");
  $("temporary-tags-warning-continue").textContent = action === "print" ? "Print anyway" : "Open anyway";
  $("temporary-tags-warning-modal").classList.add("open");
}

async function _temporaryTagsRunOutput(action, allowIncomplete = false) {
  const button = action === "print" ? $("temporary-tags-print") : $("temporary-tags-open-pdf");
  const original = button?.textContent;
  if (button) {
    button.disabled = true;
    button.textContent = action === "print" ? "Preparing…" : "Opening…";
  }
  try {
    const saved = await _temporaryTagsSave();
    if (!saved) return;
    const validation = _temporaryTagsValidation();
    if (!validation.complete && !allowIncomplete) {
      _temporaryTagsShowWarning(action, validation);
      return;
    }
    if (action === "print") {
      const count = _temporaryTagActive.items.length;
      if (!await _yardTagOpenPrintDialog(count)) return;
      if (button) button.textContent = "Printing…";
    }
    const result = await api(`/api/temporary-tags/${action === "print" ? "print-pdf" : "open-pdf"}`, {
      batch_id: _temporaryTagActive.batch_id,
      allow_incomplete: allowIncomplete,
    });
    if (!result?.ok) throw new Error(result?.error || `The tag PDF could not be ${action === "print" ? "printed" : "opened"}`);
    if (action === "print") {
      _temporaryTagBatchPrinted = true;
      _temporaryTagBatchDirty = false;
      if (_temporaryTagActive) _temporaryTagActive.batch_printed = true;
      const savedIndex = _temporaryTagBatches.findIndex(
        batch => batch.batch_id === _temporaryTagActive?.batch_id,
      );
      if (savedIndex >= 0) _temporaryTagBatches[savedIndex].batch_printed = true;
      _temporaryTagsSetStatus("Saved · Printed", "saved");
      toast(result.message || "Temporary tags sent to the default printer", "success");
      _yardTagOpenConfirmation(result);
    }
  } catch (error) {
    toast(error?.message || "The temporary tag PDF could not be prepared", "error");
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = original;
    }
  }
}

async function _temporaryTagsLoad({refreshCandidates = true} = {}) {
  _temporaryTagsSetLoading(
    true,
    refreshCandidates ? "Loading Yard Tags" : "Loading saved yard-tag batches",
    refreshCandidates
      ? "Reading Shopmonkey vehicles and tagged status…"
      : "Refreshing saved tag batches…",
  );
  try {
    const requests = [api("/api/temporary-tags")];
    if (refreshCandidates) requests.push(api("/api/temporary-tags/candidates"));
    const [batches, candidates] = await Promise.all(requests);
    if (!batches?.ok) throw new Error(batches?.error || "Saved tag batches could not be loaded");
    _temporaryTagBatches = batches.records || [];
    const refreshedActive = _temporaryTagBatches.find(
      batch => batch.batch_id === _temporaryTagActive?.batch_id,
    );
    if (refreshedActive && !_temporaryTagBatchDirty) {
      _temporaryTagBatchPrinted = Boolean(refreshedActive.batch_printed);
      if (_temporaryTagActive) _temporaryTagActive.batch_printed = _temporaryTagBatchPrinted;
      _temporaryTagsSetStatus(
        _temporaryTagBatchPrinted ? "Saved · Printed" : "Saved · Not printed", "saved",
      );
    }
    if (candidates) {
      if (!candidates?.ok) throw new Error(candidates?.error || "Vehicle choices could not be loaded");
      _temporaryTagCandidates = candidates.records || [];
      window.ShopmonkeyReadCache?.write("yard-tag-candidates", _temporaryTagCandidates);
    }
    // Never delete open-batch items because a live provider refresh omitted them.
    // Shopmonkey's paginated collections can briefly return an incomplete page union.
    _yardTagsRenderDashboard();
    _temporaryTagsRenderCandidates();
    if (!_temporaryTagActive) await _temporaryTagsNew();
    else {
      _temporaryTagsRenderItems();
    }
  } catch (error) {
    toast(error?.message || "Temporary tag forms could not be loaded", "error");
  } finally {
    _temporaryTagsSetLoading(false);
  }
}

function _temporaryTagsCloseLeaveWarning() {
  const modal = $("temporary-tags-leave-warning-modal");
  modal.classList.remove("open");
  modal.hidden = true;
}

function _temporaryTagsNeedsLeaveWarning() {
  if (!(_temporaryTagActive?.items || []).length) return false;
  const saved = _temporaryTagBatches.some(
    batch => batch.batch_id === _temporaryTagActive.batch_id,
  ) && !_temporaryTagBatchDirty;
  return !saved || !_temporaryTagBatchPrinted;
}

function _temporaryTagsRequestTransition(action) {
  _temporaryTagPendingTransition = action;
  if (!_temporaryTagsNeedsLeaveWarning()) {
    _temporaryTagsContinueTransition();
    return;
  }
  const saved = _temporaryTagBatches.some(
    batch => batch.batch_id === _temporaryTagActive?.batch_id,
  ) && !_temporaryTagBatchDirty;
  const missing = [!saved ? "saved" : "", !_temporaryTagBatchPrinted ? "printed" : ""]
    .filter(Boolean).join(" or ");
  $("temporary-tags-leave-warning-copy").textContent =
    `This batch has not been ${missing}. Continuing will leave the current batch behind.`;
  const modal = $("temporary-tags-leave-warning-modal");
  modal.hidden = false;
  modal.classList.add("open");
}

async function _temporaryTagsBeginNew() {
  await _temporaryTagsNew();
  if (_temporaryTagBatchKind === "customer") _temporaryTagsPopulateCustomerBatch();
  _temporaryTagsShowWorkspace(_temporaryTagBatchKind);
}

async function _temporaryTagsContinueTransition() {
  const action = _temporaryTagPendingTransition;
  _temporaryTagPendingTransition = "";
  _temporaryTagsCloseLeaveWarning();
  if (action === "new") await _temporaryTagsBeginNew();
}

function _temporaryTagsWire() {
  if (_temporaryTagsWired) return;
  _temporaryTagsWired = true;
  $("temporary-tags-new")?.addEventListener("click", () => _temporaryTagsRequestTransition("new"));
  $("temporary-tags-refresh")?.addEventListener("click", async event => {
    event.currentTarget.disabled = true;
    try { await _temporaryTagsLoad({refreshCandidates: true}); }
    finally { event.currentTarget.disabled = false; }
  });
  $("temporary-tags-search")?.addEventListener("input", _temporaryTagsRenderCandidates);
  $("temporary-tags-status-filter")?.addEventListener("change", _temporaryTagsRenderCandidates);
  $("temporary-tags-customer-filter")?.addEventListener("change", _temporaryTagsRenderCandidates);
  $("temporary-tags-candidates")?.addEventListener("change", event => {
    const key = event.target.dataset.temporaryTagCandidate;
    if (!key) return;
    if (_temporaryTagCreateMode === "single") _temporaryTagSelectedCandidates.clear();
    if (event.target.checked) _temporaryTagSelectedCandidates.add(key);
    else _temporaryTagSelectedCandidates.delete(key);
    _temporaryTagsUpdateSelectionControls(_temporaryTagsVisibleCandidates());
  });
  $("temporary-tags-select-visible")?.addEventListener("click", () => {
    const visible = _temporaryTagsVisibleCandidates();
    const shouldSelect = visible.some(
      record => !_temporaryTagSelectedCandidates.has(_temporaryTagCandidateKey(record)),
    );
    visible.forEach(record => {
      const key = _temporaryTagCandidateKey(record);
      if (shouldSelect) _temporaryTagSelectedCandidates.add(key);
      else _temporaryTagSelectedCandidates.delete(key);
    });
    _temporaryTagsRenderCandidates();
  });
  $("temporary-tags-add-selected")?.addEventListener("click", _temporaryTagsAddSelected);
  $("temporary-tags-add-manual")?.addEventListener("click", () => _yardTagOpenManualWarning("batch"));
  $("temporary-tags-clear-scope")?.addEventListener("click", () => {
    _temporaryTagCustomerScope = "";
    _temporaryTagCustomerScopeName = "";
    _temporaryTagSelectedCandidates.clear();
    _temporaryTagsRenderCandidates();
  });
  $("temporary-tags-items")?.addEventListener("input", event => {
    const field = event.target.dataset.temporaryTagField;
    const row = event.target.closest("[data-temporary-tag-item]");
    if (!field || !row || !_temporaryTagActive) return;
    const item = _temporaryTagActive.items.find(record => record.item_id === row.dataset.temporaryTagItem);
    if (!item) return;
    item[field] = field === "vin"
      ? String(event.target.value || "").toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 17)
      : field === "date_received" ? _temporaryTagFormatDate(event.target.value) : event.target.value;
    if (field === "vin" || field === "date_received") event.target.value = item[field];
    if (field === "agency") {
      _temporaryTagsResizeAgencyField(event.target);
      _temporaryTagActive.name = _temporaryTagsAutomaticName(
        _temporaryTagActive.items, _temporaryTagActive.created_at,
      );
      if ($("temporary-tags-name")) $("temporary-tags-name").textContent = _temporaryTagActive.name;
    }
    _temporaryTagsApplyValidation();
    _temporaryTagsMarkDirty();
  });
  $("temporary-tags-items")?.addEventListener("click", event => {
    const customerToggle = event.target.closest("[data-temporary-tag-customer-toggle]");
    if (customerToggle) {
      const candidate = _temporaryTagCandidates.find(
        record => _temporaryTagCandidateKey(record) === customerToggle.dataset.temporaryTagCustomerToggle,
      );
      if (candidate) _temporaryTagsToggleCustomerCandidate(candidate);
      return;
    }
    const itemId = event.target.dataset.temporaryTagRemove;
    if (!itemId || !_temporaryTagActive) return;
    _temporaryTagActive.items = _temporaryTagActive.items.filter(item => item.item_id !== itemId);
    _temporaryTagsRenderItems();
    _temporaryTagsMarkDirty();
  });
  $("temporary-tags-save")?.addEventListener("click", async () => {
    try { if (await _temporaryTagsSave()) toast("Vehicle tags saved", "success"); }
    catch (error) { toast(error?.message || "The vehicle tags could not be saved", "error"); }
  });
  $("temporary-tags-open-pdf")?.addEventListener("click", () => _temporaryTagsRunOutput("open"));
  $("temporary-tags-print")?.addEventListener("click", () => _temporaryTagsRunOutput("print"));
  $("temporary-tags-warning-cancel")?.addEventListener("click", () => {
    $("temporary-tags-warning-modal").classList.remove("open");
    _temporaryTagPendingAction = null;
  });
  $("temporary-tags-warning-continue")?.addEventListener("click", () => {
    const action = _temporaryTagPendingAction;
    $("temporary-tags-warning-modal").classList.remove("open");
    _temporaryTagPendingAction = null;
    if (action) _temporaryTagsRunOutput(action, true);
  });
  $("temporary-tags-tagged-remove")?.addEventListener("click", () => {
    const pending = _temporaryTagPendingTagged;
    _temporaryTagsCloseTaggedWarning();
    _temporaryTagPendingTagged = null;
    if (!pending) return;
    if (pending.mode === "free") {
      pending.keys.forEach(key => _temporaryTagSelectedCandidates.delete(key));
      _temporaryTagsAddSelected(true);
    }
  });
  $("temporary-tags-tagged-include")?.addEventListener("click", () => {
    const pending = _temporaryTagPendingTagged;
    _temporaryTagsCloseTaggedWarning();
    _temporaryTagPendingTagged = null;
    if (!pending) return;
    if (pending.mode === "free") _temporaryTagsAddSelected(true);
    else {
      const candidate = _temporaryTagCandidates.find(
        record => pending.keys.includes(_temporaryTagCandidateKey(record)),
      );
      if (candidate) _temporaryTagsIncludeCustomerCandidate(candidate);
    }
  });
  $("temporary-tags-leave-cancel")?.addEventListener("click", () => {
    _temporaryTagPendingTransition = "";
    _temporaryTagsCloseLeaveWarning();
  });
  $("temporary-tags-leave-continue")?.addEventListener("click", _temporaryTagsContinueTransition);
  $("temporary-tags-agency-apply")?.addEventListener("click", () => {
    const agency = String($("temporary-tags-agency-override")?.value || "").trim();
    if (!agency || !_temporaryTagActive?.items?.length) {
      toast("Enter an agency name and include at least one vehicle", "info");
      return;
    }
    _temporaryTagActive.items.forEach(item => { item.agency = agency; });
    _temporaryTagsRenderItems();
    _temporaryTagsMarkDirty();
    toast(`Applied ${agency} to every included tag`, "success");
  });
  $("temporary-tags-date-today")?.addEventListener("click", () => {
    if (!(_temporaryTagActive?.items || []).length) {
      toast("Add at least one vehicle before applying today’s date", "info");
      return;
    }
    const today = new Date();
    const value = [
      String(today.getMonth() + 1).padStart(2, "0"),
      String(today.getDate()).padStart(2, "0"),
      String(today.getFullYear()).slice(-2),
    ].join("/");
    _temporaryTagActive.items.forEach(item => { item.date_received = value; });
    _temporaryTagsRenderItems();
    _temporaryTagsMarkDirty();
    toast(`Applied ${value} to ${_temporaryTagActive.items.length} tag${_temporaryTagActive.items.length === 1 ? "" : "s"}`, "success");
  });
  $("yard-tags-back")?.addEventListener("click", _yardTagsShowDashboard);
  $("yard-tags-delivered-open")?.addEventListener("click", _yardTagsOpenDeliveredModal);
  $("yard-tags-delivered-close")?.addEventListener("click", _yardTagsCloseDeliveredModal);
  $("yard-tags-delivered-done")?.addEventListener("click", _yardTagsCloseDeliveredModal);
  $("yard-tags-delivered-modal")?.addEventListener("click", event => {
    if (event.target === event.currentTarget) _yardTagsCloseDeliveredModal();
  });
  $("yard-tags-create-single")?.addEventListener("click", () => _singleTagOpen());
  $("yard-tag-single-search")?.addEventListener("input", _singleTagRenderCandidates);
  $("yard-tag-single-results")?.addEventListener("click", event => {
    const button = event.target.closest("[data-yard-tag-single-candidate]");
    if (!button) return;
    const candidate = _temporaryTagCandidates.find(
      record => _temporaryTagCandidateKey(record) === button.dataset.yardTagSingleCandidate,
    );
    if (candidate) _singleTagShowEditor(candidate);
  });
  $("yard-tag-single-refresh")?.addEventListener("click", _singleTagRefreshVehicles);
  $("yard-tag-single-manual")?.addEventListener("click", () => _yardTagOpenManualWarning("single"));
  $("yard-tag-manual-warning-cancel")?.addEventListener("click", () => {
    _temporaryTagPendingManualMode = "";
    _yardTagCloseManualWarning();
  });
  $("yard-tag-manual-warning-continue")?.addEventListener("click", _yardTagContinueManual);
  $("yard-tag-manual-warning-modal")?.addEventListener("click", event => {
    if (event.target === event.currentTarget) {
      _temporaryTagPendingManualMode = "";
      _yardTagCloseManualWarning();
    }
  });
  $("yard-tag-single-change")?.addEventListener("click", _singleTagShowPicker);
  $("yard-tag-single-download")?.addEventListener("click", _singleTagDownload);
  $("yard-tag-single-save")?.addEventListener("click", _singleTagSaveOnly);
  $("yard-tag-single-print")?.addEventListener("click", _singleTagPrint);
  $("yard-tag-single-another")?.addEventListener("click", _singleTagCreateAnother);
  $("yard-tag-single-close")?.addEventListener("click", _singleTagClose);
  $("yard-tag-single-modal")?.addEventListener("click", event => {
    if (event.target === event.currentTarget) _singleTagClose();
  });
  $("yard-tag-confirm-later")?.addEventListener("click", _yardTagDismissConfirmation);
  $("yard-tag-confirm-save")?.addEventListener("click", _yardTagConfirmTagged);
  $("yard-tag-print-cancel")?.addEventListener("click", () => _yardTagClosePrintDialog(false));
  $("yard-tag-print-confirm")?.addEventListener("click", () => _yardTagClosePrintDialog(true));
  $("yard-tag-print-modal")?.addEventListener("click", event => {
    if (event.target === event.currentTarget) _yardTagClosePrintDialog(false);
  });
  $("yard-tag-single-editor")?.addEventListener("input", event => {
    _singleTagSetStatus();
    if (event.target.id === "yard-tag-single-agency") _temporaryTagsResizeAgencyField(event.target);
    if (event.target.id === "yard-tag-single-vin") {
      event.target.value = String(event.target.value || "")
        .toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 17);
    }
  });
  $("yard-tag-single-date")?.addEventListener("blur", event => {
    event.target.value = _temporaryTagFormatDate(event.target.value);
  });
  $("yard-tags-create-menu-trigger")?.addEventListener("click", event => {
    event.stopPropagation();
    const menu = $("yard-tags-create-menu-items");
    menu.hidden = !menu.hidden;
    event.currentTarget.setAttribute("aria-expanded", menu.hidden ? "false" : "true");
  });
  $("yard-tags-create-batch")?.addEventListener("click", () => {
    $("yard-tags-create-menu-items").hidden = true;
    $("yard-tags-create-menu-trigger").setAttribute("aria-expanded", "false");
    _yardTagsStart("free");
  });
  $("yard-tags-dashboard")?.addEventListener("click", event => {
    const tab = event.target.closest("[data-yard-tags-tab]");
    if (tab) {
      _yardTagsSelectTab(tab.dataset.yardTagsTab);
      return;
    }
    const button = event.target.closest("[data-yard-tag-action]");
    if (!button) return;
    const record = _temporaryTagCandidates.find(
      candidate => _temporaryTagCandidateKey(candidate) === button.dataset.yardTagCandidateKey,
    );
    if (!record) return;
    const action = button.dataset.yardTagAction;
    if (action === "menu") {
      event.stopPropagation();
      const menu = button.closest(".yard-tags-card-menu")?.querySelector(".yard-tags-card-menu-items");
      document.querySelectorAll(".yard-tags-card-menu-items").forEach(value => {
        if (value !== menu) value.hidden = true;
      });
      if (menu) menu.hidden = !menu.hidden;
      button.setAttribute("aria-expanded", menu && !menu.hidden ? "true" : "false");
    } else if (action === "create") _singleTagOpen(record);
    else if (action === "edit") _yardTagsEditSavedTag(record);
    else if (action === "print") _yardTagsEditSavedTag(record, "Print Yard Tag");
    else if (action === "mark") _yardTagOpenMarkConfirmation(record);
    else if (action === "unmark") {
      document.querySelectorAll(".yard-tags-card-menu-items").forEach(value => { value.hidden = true; });
      _yardTagOpenUntagConfirmation(record);
    }
  });
  $("yard-tags-dashboard")?.addEventListener("keydown", event => {
    const tab = event.target.closest("[data-yard-tags-tab]");
    if (!tab || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const next = tab.dataset.yardTagsTab === "needed" ? "tagged" : "needed";
    _yardTagsSelectTab(next);
    document.querySelector(`[data-yard-tags-tab="${next}"]`)?.focus();
  });
  document.addEventListener("click", event => {
    if (event.target.closest("#yard-tags-create-menu-trigger, #yard-tags-create-menu-items")) return;
    if ($("yard-tags-create-menu-items")) $("yard-tags-create-menu-items").hidden = true;
    if ($("yard-tags-create-menu-trigger")) $("yard-tags-create-menu-trigger").setAttribute("aria-expanded", "false");
    if (!event.target.closest(".yard-tags-card-menu")) {
      document.querySelectorAll(".yard-tags-card-menu-items").forEach(value => { value.hidden = true; });
      document.querySelectorAll(".yard-tags-card-menu-trigger").forEach(value => {
        value.setAttribute("aria-expanded", "false");
      });
    }
  });
}

async function initTemporaryTagsTab() {
  _temporaryTagsWire();
  if (!_temporaryTagsInitialized) {
    _temporaryTagsInitialized = true;
    _temporaryTagsInitPromise = (async () => {
      await _temporaryTagsRestoreSnapshot();
      await _temporaryTagsLoad({refreshCandidates: true});
    })();
  } else if (!_temporaryTagExternalOpenPending) {
    _temporaryTagsInitPromise = _temporaryTagsLoad({refreshCandidates: true});
  }
  await _temporaryTagsInitPromise;
  if (!_temporaryTagExternalOpenPending) _yardTagsShowDashboard();
}

window.initTemporaryTagsTab = initTemporaryTagsTab;

window.openTemporaryTagsForShopmonkey = async function ({
  orderIds = [], customerId = "", customerName = "",
} = {}) {
  const loadedBeforeOpen = _temporaryTagsInitialized;
  _temporaryTagExternalOpenPending = true;
  switchTab("forms");
  _temporaryTagCustomerScope = String(customerId || "");
  _temporaryTagCustomerScopeName = String(customerName || "");
  try {
    await initTemporaryTagsTab();
    if (loadedBeforeOpen) await _temporaryTagsLoad({refreshCandidates: true});
    const requestedOrders = new Set(orderIds.map(value => String(value || "")));
    if (requestedOrders.size) {
      const candidate = _temporaryTagCandidates.find(record => {
        if (record.delivered || record.archived) return false;
        const sourceIds = Array.isArray(record.source_ids)
          ? record.source_ids.map(value => String(value || ""))
          : [String(record.source_id || "")];
        return sourceIds.some(sourceId => requestedOrders.has(sourceId));
      });
      _yardTagsShowDashboard();
      if (candidate) _singleTagOpen(candidate);
      else toast("That Shopmonkey vehicle is not available for a new yard tag", "info");
      return;
    }
    await _temporaryTagsNew();
    _temporaryTagBatchKind = "customer";
    _temporaryTagsPopulateCustomerBatch();
    _temporaryTagsShowWorkspace("customer");
  } finally {
    _temporaryTagExternalOpenPending = false;
  }
};
