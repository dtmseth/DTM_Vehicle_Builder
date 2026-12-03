// Shopmonkey-authoritative Projects page. The build editor remains the existing
// projects/build_editor.js surface and receives a compatibility context here.

const _SMProjects = {
  loaded: false,
  loading: false,
  customers: [],
  summary: {},
  vehicleMap: {},
  presets: [],
  setupOrder: null,
  stripLinkOrder: null,
  stripLinkSelection: "",
  selectedTags: new Set(),
  lastRefreshedAt: 0,
};
let _vehicleYardStatusIconSequence = 0;

function _smpEsc(value) {
  return String(value ?? "").replace(/[&<>'"]/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
  }[char]));
}

window.vehicleYardStatusIcon = function ({atDtm = false, tagged = false} = {}) {
  if (!atDtm && !tagged) return "";
  const label = tagged ? "Vehicle Tagged" : "Vehicle at DTM - no tag";
  const maskId = `vehicle-yard-status-mask-${++_vehicleYardStatusIconSequence}`;
  return `<span class="vehicle-yard-status ${tagged ? "is-tagged" : "is-arrived"}" title="${label}" aria-label="${label}" role="img">
    <svg viewBox="0 0 50 40" preserveAspectRatio="xMidYMid meet" aria-hidden="true" focusable="false">
      <defs><mask id="${maskId}" maskUnits="userSpaceOnUse" x="0" y="0" width="50" height="40">
        <rect width="50" height="40" fill="white"></rect>
        <path d="m17 19.2 5.2 5.2 10.8-11.8" fill="none" stroke="black" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round"></path>
      </mask></defs>
      <g class="vehicle-yard-status-car" mask="url(#${maskId})">
        <path d="M2 29v-8c0-3.2 2-5.6 5-6.3l4.5-1.1 7-8.3C20.2 3.2 22.6 2 25 2s4.8 1.2 6.5 3.3l7 8.3 4.5 1.1c3 .7 5 3.1 5 6.3v8H2Z"></path>
        <circle cx="13" cy="29" r="7.2"></circle>
        <circle cx="37" cy="29" r="7.2"></circle>
      </g>
    </svg>
  </span>`;
};

function _smpTagColorClass(tag) {
  const color = String(tag?.color || "").trim().toLowerCase();
  return ["blue", "green", "orange", "yellow"].includes(color)
    ? ` sm-tag-color-${color}`
    : "";
}

function _smpTags(tags, emphasized = false) {
  if (!Array.isArray(tags) || !tags.length) return "";
  return tags.map(tag => `<span class="sm-tag${emphasized ? " sm-tag-order" : ""}${_smpTagColorClass(tag)}">${_smpEsc(tag.name || tag)}</span>`).join("");
}

function _smpWorkflowIcon() {
  return `<svg class="sm-workflow-icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
    <rect x="1.5" y="2" width="3.25" height="12" rx=".8"></rect>
    <rect x="6.4" y="2" width="3.25" height="8.5" rx=".8"></rect>
    <rect x="11.25" y="2" width="3.25" height="11" rx=".8"></rect>
  </svg>`;
}

function _smpOrderLabel(order) {
  const prefixes = {Estimate: "EST", RepairOrder: "RO", Invoice: "INV"};
  const prefix = prefixes[order.status] || "ORD";
  const number = String(order.number || order.public_id || "").trim();
  if (!number) return prefix;
  if (new RegExp(`^${prefix}[-\\s]`, "i").test(number)) return number.toUpperCase();
  return `${prefix}-${number.replace(/^#/, "")}`;
}

function _smpOrderStatusLine(order, workflow, authorized = "", archived = "") {
  return `<div class="sm-order-status-line">
    <span class="sm-order-status-number">${_smpEsc(_smpOrderLabel(order))}</span>
    ${authorized}
    ${workflow ? `<span class="sm-order-status-card">${_smpWorkflowIcon()}<span>${_smpEsc(workflow)}</span></span>` : ""}
    ${archived}
  </div>`;
}

function _smpVehicleCard(vehicle, tags = [], extraClass = "", status = {}) {
  const vehicleName = [vehicle?.year, vehicle?.make, vehicle?.model]
    .map(value => String(value || "").trim()).filter(Boolean).join(" ")
    || vehicle?.name || "No vehicle assigned";
  const unitNumber = String(vehicle?.unit || vehicle?.unit_number || "").trim();
  const vin = String(vehicle?.vin || "").trim().toUpperCase();
  const color = String(vehicle?.color || "").trim();
  const vehicleTags = _smpTags(tags);
  const yardStatus = window.vehicleYardStatusIcon({
    atDtm: Boolean(status?.vehicle_at_dtm ?? status?.shopmonkey_vehicle_at_dtm),
    tagged: Boolean(
      status?.yard_tag_tagged
      ?? status?.shopmonkey_yard_tag_tagged
      ?? status?.yard_tag_printed
      ?? status?.shopmonkey_yard_tag_printed
    ),
  });
  return `<div class="sm-order-vehicle-card${extraClass ? ` ${extraClass}` : ""}">
    <div class="sm-order-vehicle-heading"><strong>${_smpEsc(vehicleName)}</strong>${yardStatus}</div>
    <div class="sm-order-vehicle-details">
      ${unitNumber ? `<span><b>Unit</b> ${_smpEsc(unitNumber)}</span>` : ""}
      ${vin ? `<span class="sm-order-vehicle-vin"><b>VIN</b> ${_smpEsc(vin)}</span>` : ""}
      ${color ? `<span><b>Color</b> ${_smpEsc(color)}</span>` : ""}
    </div>
    ${vehicleTags ? `<div class="sm-scope-tags">${vehicleTags}</div>` : ""}
  </div>`;
}

window.SMProjects_buildHeaderMarkup = function (project, unit, individual, layoutLabel) {
  const order = {
    status: project?.shopmonkey_order_status,
    number: project?.shopmonkey_order_number,
    public_id: project?.shopmonkey_order_id,
  };
  const tags = project?.shopmonkey_tags || {};
  const agency = project?.customer?.agency || "Unassigned customer";
  const authorized = project?.shopmonkey_authorized
    ? `<span class="sm-authorized" title="Authorized" aria-label="Authorized">✓</span>`
    : "";
  const archived = project?.shopmonkey_archived
    ? `<span class="sm-archived-tag">Archived</span>`
    : "";
  const orderTags = _smpTags(tags.order || [], true);
  return `<div class="pbe-context-content">
    <div class="pbe-context-customer-heading"><h2>${_smpEsc(agency)}</h2></div>
    <div class="pbe-context-primary">
      <div class="pbe-context-order-block">
        ${_smpOrderStatusLine(order, project?.shopmonkey_workflow, authorized, archived)}
        ${orderTags ? `<div class="pbe-context-order-tags">${orderTags}</div>` : ""}
      </div>
      ${_smpVehicleCard({...individual, name: layoutLabel || "Vehicle"}, tags.vehicle || [], "pbe-context-vehicle-card", project)}
      <div class="pbe-context-field pbe-context-build"><span>Build</span><strong>${_smpEsc(unit?.build_type || "—")}</strong></div>
    </div>
  </div>`;
};

function _smpAllTagNames(order) {
  return [
    ...(order.tags || []),
    ...(order.customer?.tags || []),
    ...(order.vehicle?.tags || []),
  ].map(tag => String(tag.name || tag).trim()).filter(Boolean);
}

function _smpSearchText(order) {
  return [
    order.number, order.public_id, order.name, order.status, order.workflow,
    order.purchase_order_number, order.customer?.name, order.vehicle?.name,
    order.vehicle?.vin, order.vehicle?.unit, ..._smpAllTagNames(order),
  ].join(" ").toLowerCase();
}

function _smpVisibleOrders(customer) {
  const query = String($("sm-projects-search")?.value || "").trim().toLowerCase();
  const selectedTags = [..._SMProjects.selectedTags];
  const includeArchived = $("sm-projects-archived")?.checked !== false;
  return (customer.orders || []).filter(order => {
    if (!includeArchived && order.archived) return false;
    if (query && !_smpSearchText(order).includes(query)) return false;
    const orderTags = _smpAllTagNames(order).map(name => name.toLowerCase());
    if (selectedTags.length && !selectedTags.some(tag => orderTags.includes(tag))) return false;
    return true;
  });
}

function _smpOrderMarkup(order) {
  const vehicle = order.vehicle || {};
  const orderTags = _smpTags(order.tags, true);
  const canEdit = typeof appHasCapability !== "function" || appHasCapability("projects.edit");
  const authorized = order.authorized
    ? `<span class="sm-authorized" title="Authorized" aria-label="Authorized">✓</span>`
    : "";
  return `<article class="sm-order-row${order.archived ? " is-archived" : ""}" data-sm-order-id="${_smpEsc(order.id)}">
    <div>
      ${_smpOrderStatusLine(order, order.workflow, authorized, order.archived ? `<span class="sm-archived-tag">Archived</span>` : "")}
      ${orderTags ? `<div class="sm-order-tags">${orderTags}</div>` : ""}
      ${order.strip_link ? `<div class="sm-strip-link-note">Strip: ${_smpEsc(_smpOrderLabel({status: order.strip_link.order_status, number: order.strip_link.order_number, public_id: order.strip_link.order_id}))}</div>` : ""}
    </div>
    ${_smpVehicleCard(vehicle, vehicle.tags, "", order)}
    <div class="sm-order-action sm-project-action-menu">
      <button class="sm-project-menu-trigger" type="button" data-sm-menu-trigger="order-${_smpEsc(order.id)}" aria-label="Order actions" aria-expanded="false">⋯</button>
      <div class="sm-project-action-menu-items" data-sm-menu="order-${_smpEsc(order.id)}" hidden>
        ${canEdit ? `<button type="button" data-sm-order-action="previz" data-sm-order-id="${_smpEsc(order.id)}">Create Pre-Viz Sheet</button>` : ""}
        <button type="button" data-sm-order-action="yard-tag" data-sm-order-id="${_smpEsc(order.id)}">Print Yard Tag</button>
        ${canEdit ? `<button type="button" data-sm-order-action="vehicle-sale" data-sm-order-id="${_smpEsc(order.id)}">Add Purchase / Sale Info</button>
        <button type="button" data-sm-order-action="strip-link" data-sm-order-id="${_smpEsc(order.id)}">${order.strip_link ? "Change Strip Order" : "Link to Strip Order"}</button>` : ""}
      </div>
    </div>
  </article>`;
}

function _smpRenderTagFilter() {
  const options = $("sm-projects-tag-filter-options");
  const summary = $("sm-projects-tag-filter-summary");
  if (!options || !summary) return;
  const tagsByName = new Map();
  _SMProjects.customers.forEach(customer => (customer.orders || []).forEach(order => {
    [...(order.tags || []), ...(order.customer?.tags || []), ...(order.vehicle?.tags || [])]
      .forEach(tag => {
        const name = String(tag.name || tag).trim();
        if (name && !tagsByName.has(name.toLowerCase())) tagsByName.set(name.toLowerCase(), tag);
      });
  }));
  _SMProjects.selectedTags = new Set(
    [..._SMProjects.selectedTags].filter(name => tagsByName.has(name)),
  );
  options.innerHTML = [...tagsByName.entries()]
    .sort(([, a], [, b]) => String(a.name || a).localeCompare(String(b.name || b)))
    .map(([key, tag]) => `<label class="sm-tag-filter-option">
      <input type="checkbox" value="${_smpEsc(key)}"${_SMProjects.selectedTags.has(key) ? " checked" : ""}>
      <span class="sm-tag${_smpTagColorClass(tag)}">${_smpEsc(tag.name || tag)}</span>
    </label>`).join("");
  const selected = [..._SMProjects.selectedTags];
  summary.textContent = selected.length === 0
    ? "All tags"
    : selected.length === 1
      ? String(tagsByName.get(selected[0])?.name || selected[0])
      : `${selected.length} tags selected`;
}

function _smpRender() {
  const host = $("sm-projects-groups");
  if (!host) return;
  const groups = _SMProjects.customers.map(customer => ({
    customer,
    orders: _smpVisibleOrders(customer),
  })).filter(group => group.orders.length);
  if (!groups.length) {
    host.innerHTML = `<div class="sm-empty-state">No Shopmonkey orders match these filters.</div>`;
    return;
  }
  host.innerHTML = groups.map(({customer, orders}) => `<div class="sm-customer-group-shell"><details class="sm-customer-group">
      <summary>
        <span class="sm-customer-name">${_smpEsc(customer.name)}</span>
        ${customer.tags?.length ? `<span class="sm-scope-tags">${_smpTags(customer.tags)}</span>` : ""}
        <span class="sm-customer-count">${orders.length} order${orders.length === 1 ? "" : "s"}</span>
        <button class="sm-project-menu-trigger" type="button" data-sm-menu-trigger="customer-${_smpEsc(customer.id || "unassigned")}" aria-label="Customer actions" aria-expanded="false">⋯</button>
      </summary>
      <div class="sm-order-list">${orders.map(_smpOrderMarkup).join("")}</div>
    </details>
    <div class="sm-project-action-menu-items sm-customer-action-menu-items" data-sm-menu="customer-${_smpEsc(customer.id || "unassigned")}" hidden>
      <button type="button" data-sm-customer-action="yard-tags" data-sm-customer-id="${_smpEsc(customer.id)}">Print Yard Tags for Select Vehicles</button>
    </div>
  </div>`).join("");
}

function _smpStatus(message, isError = false) {
  const host = $("sm-projects-status");
  if (!host) return;
  host.hidden = !message;
  host.textContent = message || "";
  host.style.color = isError ? "var(--red)" : "";
}

function _smpSetLoading(loading, title = "Loading Shopmonkey projects", detail = "Reading customers, orders, vehicles, workflows, and tags…") {
  const host = $("sm-projects-loading");
  if (!host) return;
  $("sm-projects-groups")?.setAttribute("aria-busy", loading ? "true" : "false");
  document.querySelectorAll("#sm-projects-groups button").forEach(button => {
    if (loading && !button.disabled) {
      button.dataset.shopmonkeyRefreshDisabled = "true";
      button.disabled = true;
    } else if (!loading && button.dataset.shopmonkeyRefreshDisabled === "true") {
      button.disabled = false;
      delete button.dataset.shopmonkeyRefreshDisabled;
    }
  });
  host.hidden = !loading;
  host.classList.toggle("is-refreshing", Boolean(_SMProjects.customers.length));
  const heading = host.querySelector("strong");
  const copy = host.querySelector("small");
  if (heading) heading.textContent = _SMProjects.customers.length && title === "Loading Shopmonkey projects"
    ? "Refreshing Shopmonkey projects"
    : title;
  if (copy) copy.textContent = detail;
}

window.setShopmonkeyProjectsLoading = _smpSetLoading;

function _smpApplySnapshot(projects, {cached = false, savedAt = 0} = {}) {
  _SMProjects.customers = projects?.customers || [];
  _SMProjects.summary = projects?.summary || {};
  const summary = _SMProjects.summary;
  $("sm-projects-summary").textContent = `${summary.orders || 0} Shopmonkey orders · ${summary.customers || 0} customers · ${summary.builds || 0} build sheets attached${summary.archived ? ` · ${summary.archived} archived` : ""}`;
  _smpRenderTagFilter();
  _smpRender();
  if (cached) {
    const ageMinutes = Math.max(0, Math.round((Date.now() - savedAt) / 60000));
    _smpStatus(`Showing saved Shopmonkey data${ageMinutes ? ` from ${ageMinutes} minute${ageMinutes === 1 ? "" : "s"} ago` : ""} while it refreshes…`);
  }
}

async function _smpRestoreSnapshot() {
  if (_SMProjects.customers.length) return false;
  const browserSnapshot = window.ShopmonkeyReadCache?.read("projects");
  if (browserSnapshot?.value) {
    _smpApplySnapshot(browserSnapshot.value, {
      cached: true, savedAt: browserSnapshot.savedAt,
    });
    return true;
  }
  try {
    const diskSnapshot = await api("/api/shopmonkey/projects/snapshot");
    if (!diskSnapshot?.cached || !diskSnapshot.value) return false;
    _smpApplySnapshot(diskSnapshot.value, {
      cached: true, savedAt: Number(diskSnapshot.saved_at || 0) * 1000,
    });
    return true;
  } catch (_) {
    return false;
  }
}

window.invalidateShopmonkeyProjectData = function () {
  _SMProjects.loaded = false;
  _SMProjects.lastRefreshedAt = 0;
  window.ShopmonkeyReadCache?.remove("projects");
};

async function _smpLoad(force = false) {
  if (_SMProjects.loading || (_SMProjects.loaded && !force)) return;
  _SMProjects.loading = true;
  _smpSetLoading(true);
  _smpStatus("Loading Shopmonkey orders…");
  try {
    const [projects, layouts, presets] = await Promise.all([
      api("/api/shopmonkey/projects"),
      api("/api/layouts"),
      api("/api/presets"),
    ]);
    if (!projects?.ok) throw new Error(projects?.detail || "Could not load Shopmonkey projects");
    _SMProjects.vehicleMap = layouts?.vehicles || {};
    _SMProjects.presets = presets?.presets || [];
    _SMProjects.loaded = true;
    _SMProjects.lastRefreshedAt = Date.now();
    _PT.vehicleMap = _SMProjects.vehicleMap;
    _PT.vehicles = Object.keys(_SMProjects.vehicleMap).sort();
    _PT.presets = _SMProjects.presets;
    _smpApplySnapshot(projects);
    window.ShopmonkeyReadCache?.write("projects", {
      customers: projects.customers || [],
      summary: projects.summary || {},
    });
    _smpStatus("");
  } catch (error) {
    _smpStatus(error.message || "Could not load Shopmonkey projects", true);
    if (!_SMProjects.customers.length) {
      $("sm-projects-groups").innerHTML = `<div class="sm-empty-state">Connect Shopmonkey in Settings, then refresh this page.</div>`;
    }
  } finally {
    _SMProjects.loading = false;
    _smpSetLoading(false);
  }
}

function _smpFindOrder(orderId) {
  for (const customer of _SMProjects.customers) {
    const order = (customer.orders || []).find(candidate => candidate.id === orderId);
    if (order) return order;
  }
  return null;
}

function _smpSuggestedLayout(order) {
  const vehicle = order?.vehicle || {};
  const make = String(vehicle.make || "").toLowerCase();
  const model = String(vehicle.model || "").toLowerCase();
  let best = "";
  let score = 0;
  Object.entries(_SMProjects.vehicleMap).forEach(([id, config]) => {
    const configMake = String(config.make || "").toLowerCase();
    const configModel = String(config.model || "").toLowerCase();
    const aliases = (config.aliases || []).map(value => String(value).toLowerCase());
    let candidate = 0;
    if (make && configMake && make === configMake) candidate += 2;
    if (model && configModel && (model.includes(configModel) || configModel.includes(model))) candidate += 4;
    if (aliases.some(alias => alias && (model.includes(alias) || alias.includes(model)))) candidate += 5;
    if (candidate > score) { score = candidate; best = id; }
  });
  return best;
}

function _smpOpenSetup(order) {
  _SMProjects.setupOrder = order;
  $("sm-build-setup-order").textContent = `${order.customer?.name || "Customer"} · ${order.number ? `Order ${order.number}` : "Shopmonkey order"} · ${order.vehicle?.name || "No vehicle"}`;
  const suggestion = _smpSuggestedLayout(order);
  $("sm-build-layout").innerHTML = `<option value="">Choose a layout…</option>${Object.entries(_SMProjects.vehicleMap).sort(([a], [b]) => a.localeCompare(b)).map(([id, config]) => {
    const label = [id, [config.make, config.model].filter(Boolean).join(" ")].filter(Boolean).join(" — ");
    return `<option value="${_smpEsc(id)}"${id === suggestion ? " selected" : ""}>${_smpEsc(label)}</option>`;
  }).join("")}`;
  $("sm-build-preset").innerHTML = `<option value="blank_custom">Blank custom build</option>${_SMProjects.presets.filter(preset => preset.preset_id !== "blank_custom").map(preset => `<option value="${_smpEsc(preset.preset_id)}">${_smpEsc(preset.label || preset.preset_id)}</option>`).join("")}`;
  $("sm-build-setup-status").hidden = true;
  const modal = $("sm-build-setup-modal");
  modal.hidden = false;
  modal.classList.add("open");
}

function _smpCloseSetup() {
  const modal = $("sm-build-setup-modal");
  modal.classList.remove("open");
  modal.hidden = true;
  _SMProjects.setupOrder = null;
}

async function _smpOpenBuild(order, setup = null) {
  if (!order) return;
  const setupButton = setup ? $("sm-build-setup-submit") : null;
  const setupStatus = setup ? $("sm-build-setup-status") : null;
  if (setupButton) {
    setupButton.disabled = true;
    setupButton.textContent = "Creating…";
  }
  if (setupStatus) {
    setupStatus.textContent = "Connecting this order to the Pre-Viz builder…";
    setupStatus.hidden = false;
  }
  _smpSetLoading(true, "Opening Pre-Viz builder", "Connecting this Shopmonkey order to its build sheet…");
  _smpStatus("Opening Pre-Viz builder…");
  try {
    const result = await api(`/api/shopmonkey/projects/${encodeURIComponent(order.id)}/build`, setup || {});
    if (!result?.ok) {
      if (result?.error === "layout_required") {
        _smpStatus("");
        _smpOpenSetup(order);
        return;
      }
      throw new Error(result?.detail || result?.error || "Could not open build sheet");
    }
    _smpCloseSetup();
    hide("sm-projects-view");
    await _ptShowBuildEditor(result.draft_id, result.unit, result.project, "shopmonkey", result.individual);
    _smpStatus("");
  } catch (error) {
    const message = error.message || "Could not open build sheet";
    _smpStatus(message, true);
    if (setupStatus) {
      setupStatus.textContent = message;
      setupStatus.hidden = false;
    }
  } finally {
    _smpSetLoading(false);
    if (setupButton) {
      setupButton.disabled = false;
      setupButton.textContent = "Open Pre-Viz Builder";
    }
  }
}

window.SMProjects_returnFromBuild = async function () {
  show("sm-projects-view");
  _SMProjects.loaded = false;
  await _smpLoad(true);
};

window.initShopmonkeyProjectsTab = async function () {
  show("sm-projects-view");
  hide("proj-list-view");
  hide("proj-detail-view");
  hide("proj-editor");
  hide("proj-build-editor");
  await _smpRestoreSnapshot();
  const stale = !_SMProjects.loaded || Date.now() - _SMProjects.lastRefreshedAt > 30_000;
  await _smpLoad(stale);
};

function _smpAllOrders() {
  return _SMProjects.customers.flatMap(customer => customer.orders || []);
}

function _smpCloseMenus(except = "") {
  document.querySelectorAll("[data-sm-menu]").forEach(menu => {
    if (menu.dataset.smMenu !== except) menu.hidden = true;
  });
  document.querySelectorAll("[data-sm-menu-trigger]").forEach(trigger => {
    trigger.setAttribute("aria-expanded", trigger.dataset.smMenuTrigger === except ? "true" : "false");
  });
}

function _smpToggleMenu(key) {
  const menu = [...document.querySelectorAll("[data-sm-menu]")]
    .find(item => item.dataset.smMenu === key);
  if (!menu) return;
  const willOpen = menu.hidden;
  _smpCloseMenus(willOpen ? key : "");
  menu.hidden = !willOpen;
}

function _smpStripCandidateText(order) {
  return [
    _smpOrderLabel(order), order.customer?.name, order.vehicle?.name,
    order.vehicle?.vin, order.vehicle?.unit, order.workflow, ..._smpAllTagNames(order),
  ].join(" ").toLowerCase();
}

function _smpLooksLikeStrip(order) {
  return [order.name, order.workflow, ..._smpAllTagNames(order)]
    .some(value => /\bstrip\b/i.test(String(value || "")));
}

function _smpRenderStripCandidates() {
  const host = $("sm-strip-link-candidates");
  if (!host || !_SMProjects.stripLinkOrder) return;
  const query = String($("sm-strip-link-search")?.value || "").trim().toLowerCase();
  const candidates = _smpAllOrders()
    .filter(order => order.id !== _SMProjects.stripLinkOrder.id)
    .filter(order => !query || _smpStripCandidateText(order).includes(query))
    .sort((left, right) => Number(_smpLooksLikeStrip(right)) - Number(_smpLooksLikeStrip(left)) ||
      _smpOrderLabel(left).localeCompare(_smpOrderLabel(right)));
  if (!candidates.length) {
    host.innerHTML = `<p class="sm-strip-link-empty">No other Shopmonkey orders match this search.</p>`;
    return;
  }
  host.innerHTML = candidates.map(order => `<label class="sm-strip-link-option">
    <input type="radio" name="sm-strip-link-order" value="${_smpEsc(order.id)}"${order.id === _SMProjects.stripLinkSelection ? " checked" : ""}>
    <span><strong>${_smpEsc(_smpOrderLabel(order))}</strong><small>${_smpEsc(order.customer?.name || "Unassigned customer")} · ${_smpEsc(order.vehicle?.name || "No vehicle")}</small></span>
    ${_smpLooksLikeStrip(order) ? `<em>Strip</em>` : ""}
  </label>`).join("");
}

function _smpOpenStripLink(order) {
  _SMProjects.stripLinkOrder = order;
  _SMProjects.stripLinkSelection = order.strip_link?.order_id || "";
  $("sm-strip-link-title").textContent = `Link ${_smpOrderLabel(order)} to a strip order`;
  $("sm-strip-link-search").value = "";
  $("sm-strip-link-status").hidden = true;
  $("sm-strip-link-remove").hidden = !order.strip_link;
  _smpRenderStripCandidates();
  const modal = $("sm-strip-link-modal");
  modal.hidden = false;
  modal.classList.add("open");
}

function _smpCloseStripLink() {
  const modal = $("sm-strip-link-modal");
  modal.classList.remove("open");
  modal.hidden = true;
  _SMProjects.stripLinkOrder = null;
  _SMProjects.stripLinkSelection = "";
}

async function _smpSaveStripLink(stripOrderId) {
  const order = _SMProjects.stripLinkOrder;
  if (!order) return;
  const status = $("sm-strip-link-status");
  const save = $("sm-strip-link-save");
  status.hidden = true;
  save.disabled = true;
  _smpSetLoading(true, "Updating strip-order link", "Saving the Builder relationship and refreshing Shopmonkey orders…");
  try {
    const result = await api(`/api/shopmonkey/projects/${encodeURIComponent(order.id)}/strip-link`, {
      strip_order_id: stripOrderId,
    });
    if (!result?.ok) throw new Error(result?.detail || result?.error || "The strip order could not be linked");
    _smpCloseStripLink();
    await _smpLoad(true);
    toast(stripOrderId ? "Strip order linked" : "Strip order link removed", "success");
  } catch (error) {
    status.textContent = error?.message || "The strip order could not be linked";
    status.hidden = false;
  } finally {
    _smpSetLoading(false);
    save.disabled = false;
  }
}

function _smpBind() {
  $("sm-projects-refresh")?.addEventListener("click", () => _smpLoad(true));
  $("sm-projects-search")?.addEventListener("input", _smpRender);
  $("sm-projects-tag-filter-options")?.addEventListener("change", event => {
    const checkbox = event.target.closest('input[type="checkbox"]');
    if (!checkbox) return;
    if (checkbox.checked) _SMProjects.selectedTags.add(checkbox.value);
    else _SMProjects.selectedTags.delete(checkbox.value);
    _smpRenderTagFilter();
    _smpRender();
  });
  $("sm-projects-tag-filter-clear")?.addEventListener("click", () => {
    _SMProjects.selectedTags.clear();
    _smpRenderTagFilter();
    _smpRender();
  });
  $("sm-projects-archived")?.addEventListener("change", _smpRender);
  $("sm-projects-groups")?.addEventListener("click", async event => {
    const trigger = event.target.closest("[data-sm-menu-trigger]");
    if (trigger) {
      event.preventDefault();
      event.stopPropagation();
      _smpToggleMenu(trigger.dataset.smMenuTrigger);
      return;
    }
    const orderAction = event.target.closest("[data-sm-order-action]");
    if (orderAction) {
      event.preventDefault();
      _smpCloseMenus();
      const order = _smpFindOrder(orderAction.dataset.smOrderId);
      if (!order) return;
      if (orderAction.dataset.smOrderAction === "previz") {
        if (order.build?.attached) _smpOpenBuild(order);
        else _smpOpenSetup(order);
      } else if (orderAction.dataset.smOrderAction === "yard-tag") {
        window.openTemporaryTagsForShopmonkey?.({
          orderIds: [order.id], customerId: order.customer?.id || "__unassigned__",
          customerName: order.customer?.name || "",
        });
      } else if (orderAction.dataset.smOrderAction === "vehicle-sale") {
        _smpSetLoading(true, "Opening purchase / sale information", "Matching this Shopmonkey vehicle by its full VIN…");
        try { await window.SM_openVehicleSale?.(order.id); }
        finally { _smpSetLoading(false); }
      } else if (orderAction.dataset.smOrderAction === "strip-link") {
        _smpOpenStripLink(order);
      }
      return;
    }
    const customerAction = event.target.closest("[data-sm-customer-action]");
    if (customerAction?.dataset.smCustomerAction === "yard-tags") {
      event.preventDefault();
      _smpCloseMenus();
      const customer = _SMProjects.customers.find(item => item.id === customerAction.dataset.smCustomerId);
      window.openTemporaryTagsForShopmonkey?.({
        customerId: customer?.id || "__unassigned__", customerName: customer?.name || "",
      });
      return;
    }
    _smpCloseMenus();
  });
  $("sm-build-setup-close")?.addEventListener("click", _smpCloseSetup);
  $("sm-build-setup-cancel")?.addEventListener("click", _smpCloseSetup);
  $("sm-build-setup-form")?.addEventListener("submit", event => {
    event.preventDefault();
    const order = _SMProjects.setupOrder;
    if (!order) return;
    const layoutId = $("sm-build-layout").value;
    const status = $("sm-build-setup-status");
    if (!layoutId) {
      status.textContent = "Choose a vehicle layout.";
      status.hidden = false;
      return;
    }
    status.hidden = true;
    _smpOpenBuild(order, {
      layout_id: layoutId,
      build_type: $("sm-build-type").value,
      preset_id: $("sm-build-preset").value,
    });
  });
  $("sm-strip-link-search")?.addEventListener("input", _smpRenderStripCandidates);
  $("sm-strip-link-candidates")?.addEventListener("change", event => {
    if (event.target.name === "sm-strip-link-order") {
      _SMProjects.stripLinkSelection = event.target.value;
    }
  });
  $("sm-strip-link-close")?.addEventListener("click", _smpCloseStripLink);
  $("sm-strip-link-cancel")?.addEventListener("click", _smpCloseStripLink);
  $("sm-strip-link-save")?.addEventListener("click", () => {
    const status = $("sm-strip-link-status");
    if (!_SMProjects.stripLinkSelection) {
      status.textContent = "Choose a strip order.";
      status.hidden = false;
      return;
    }
    _smpSaveStripLink(_SMProjects.stripLinkSelection);
  });
  $("sm-strip-link-remove")?.addEventListener("click", () => _smpSaveStripLink(""));
  document.addEventListener("click", event => {
    if (!event.target.closest("[data-sm-menu-trigger], [data-sm-menu]")) _smpCloseMenus();
  });
}

document.addEventListener("DOMContentLoaded", _smpBind);
