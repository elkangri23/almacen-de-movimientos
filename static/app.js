const $ = (selector) => document.querySelector(selector);
const inventoryBody = $("#inventory-body");
const historyList = $("#history-list");
let items = [];
let itemsLoaded = false;
let pendingInventoryLocationFilter = "";
let toastTimer;
let historyCursor = null;
let historySearchTimer;
let historyRequestId = 0;
let resolveImportPreview;
let resolveCountSheetPreview;
let resolveMinimumStockPreview;
let resolveLocationSheetPreview;
let resolveCrudStockSheetPreview;
let countSheetImportActive = false;
let pendingInventoryUpdates = 0;
let pendingInlineConflict = null;
let manualRefreshActive = false;
let dataRefreshRequestId = 0;
let pendingDataRefreshes = 0;
let lastSuccessfulDataRefreshAt = 0;
const DATA_REFRESH_VISIBILITY_INTERVAL_MS = 30_000;
const inventoryViewKey = "almacen.inventoryView";
const historyViewKey = "almacen.historyView";
let historyViewRestored = false;

async function readCsvUtf8(file) {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    throw new Error("El archivo debe ser un CSV codificado en UTF-8 válido.");
  }
}

function restoreInventoryView() {
  try {
    const saved = JSON.parse(localStorage.getItem(inventoryViewKey) || "null");
    if (!saved || typeof saved !== "object") return;
    if (typeof saved.search === "string") $("#inventory-search").value = saved.search.slice(0, 120);
    if (["location", "items", "crud", "stock", "zero-stock", "crud-zero", "minimum", "no-minimum", "restock", "differences"].includes(saved.locationSummarySort)) $("#location-summary-sort").value = saved.locationSummarySort;
    if (typeof saved.location === "string") {
      const savedLocation = saved.location.slice(0, 85);
      if (saved.locationFilterVersion === 2) {
        pendingInventoryLocationFilter = savedLocation === "missing" || savedLocation.startsWith("loc:") ? savedLocation : "";
      } else {
        pendingInventoryLocationFilter = savedLocation ? `loc:${normalizeText(savedLocation)}` : "";
      }
    }
    if (["name", "sku", "location", "low-stock", "stock-asc", "stock-desc", "crud-asc", "crud-desc", "minimum-asc", "minimum-desc", "crud-excess", "events-excess", "difference", "activity", "archived"].includes(saved.sort)) $("#inventory-sort").value = saved.sort;
    if (typeof saved.differencesOnly === "boolean") $("#inventory-differences-only").checked = saved.differencesOnly;
    if (["", "crud-more", "events-more"].includes(saved.differenceDirection)) $("#inventory-difference-direction").value = saved.differenceDirection;
    if (typeof saved.lowStockOnly === "boolean") $("#inventory-low-stock-only").checked = saved.lowStockOnly;
    if (typeof saved.noMinimumOnly === "boolean") $("#inventory-no-minimum-only").checked = saved.noMinimumOnly;
    if (typeof saved.zeroStockOnly === "boolean") $("#inventory-zero-stock-only").checked = saved.zeroStockOnly;
    if (typeof saved.crudZeroOnly === "boolean") $("#inventory-crud-zero-only").checked = saved.crudZeroOnly;
    if (typeof saved.noMovementsOnly === "boolean") $("#inventory-no-movements-only").checked = saved.noMovementsOnly;
    if (typeof saved.showArchived === "boolean") $("#show-archived-items").checked = saved.showArchived;
  } catch { /* La vista funciona también si el almacenamiento local está bloqueado. */ }
}

function restoreSharedInventoryView() {
  const params = new URLSearchParams(window.location.search);
  if (![...params.keys()].some((key) => key.startsWith("inv_"))) return;
  if (params.has("inv_q")) $("#inventory-search").value = params.get("inv_q").slice(0, 120);
  if (params.has("inv_location")) {
    const sharedLocation = params.get("inv_location").slice(0, 85);
    pendingInventoryLocationFilter = sharedLocation === "missing" || sharedLocation.startsWith("loc:") ? sharedLocation : "";
  }
  const validSorts = ["name", "sku", "location", "low-stock", "stock-asc", "stock-desc", "crud-asc", "crud-desc", "minimum-asc", "minimum-desc", "crud-excess", "events-excess", "difference", "activity", "archived"];
  const sort = params.get("inv_sort");
  if (validSorts.includes(sort)) $("#inventory-sort").value = sort;
  const differenceDirection = params.get("inv_difference_direction");
  if (["", "crud-more", "events-more"].includes(differenceDirection)) $("#inventory-difference-direction").value = differenceDirection;
  for (const [key, selector] of [
    ["inv_differences_only", "#inventory-differences-only"],
    ["inv_low_stock", "#inventory-low-stock-only"],
    ["inv_no_minimum", "#inventory-no-minimum-only"],
    ["inv_zero_stock", "#inventory-zero-stock-only"],
    ["inv_crud_zero", "#inventory-crud-zero-only"],
    ["inv_no_movements", "#inventory-no-movements-only"],
    ["inv_archived", "#show-archived-items"],
  ]) {
    if (params.has(key)) $(selector).checked = params.get(key) === "true";
  }
}

function shareInventoryView() {
  const url = new URL(window.location.href);
  for (const key of [...url.searchParams.keys()]) {
    if (key.startsWith("inv_") || key.startsWith("hist_") || key === "event_detail") url.searchParams.delete(key);
  }
  const values = {
    inv_q: $("#inventory-search").value.trim(),
    inv_location: $("#inventory-location-filter").value,
    inv_sort: $("#inventory-sort").value,
    inv_difference_direction: $("#inventory-difference-direction").value,
    inv_differences_only: $("#inventory-differences-only").checked,
    inv_low_stock: $("#inventory-low-stock-only").checked,
    inv_no_minimum: $("#inventory-no-minimum-only").checked,
    inv_zero_stock: $("#inventory-zero-stock-only").checked,
    inv_crud_zero: $("#inventory-crud-zero-only").checked,
    inv_no_movements: $("#inventory-no-movements-only").checked,
    inv_archived: $("#show-archived-items").checked,
  };
  for (const [key, value] of Object.entries(values)) {
    url.searchParams.set(key, String(value));
  }
  url.hash = "inventory-heading";
  return url.href;
}

function saveInventoryView() {
  try {
    localStorage.setItem(inventoryViewKey, JSON.stringify({
      search: $("#inventory-search").value,
      location: $("#inventory-location-filter").value || pendingInventoryLocationFilter,
      locationFilterVersion: 2,
      locationSummarySort: $("#location-summary-sort").value,
      sort: $("#inventory-sort").value,
      differencesOnly: $("#inventory-differences-only").checked,
      differenceDirection: $("#inventory-difference-direction").value,
      lowStockOnly: $("#inventory-low-stock-only").checked,
      noMinimumOnly: $("#inventory-no-minimum-only").checked,
      zeroStockOnly: $("#inventory-zero-stock-only").checked,
      crudZeroOnly: $("#inventory-crud-zero-only").checked,
      noMovementsOnly: $("#inventory-no-movements-only").checked,
      showArchived: $("#show-archived-items").checked,
    }));
  } catch { /* La vista funciona también si el almacenamiento local está bloqueado. */ }
}

function prepareActiveCatalogView() {
  $("#show-archived-items").checked = false;
  $("#inventory-search").value = "";
  $("#inventory-location-filter").value = "";
  $("#inventory-differences-only").checked = false;
  $("#inventory-difference-direction").value = "";
  $("#inventory-low-stock-only").checked = false;
  $("#inventory-no-minimum-only").checked = false;
  $("#inventory-zero-stock-only").checked = false;
  $("#inventory-crud-zero-only").checked = false;
  $("#inventory-no-movements-only").checked = false;
  saveInventoryView();
}

function clearInventoryFilters() {
  prepareActiveCatalogView();
  renderItems();
  $("#inventory-search").focus({ preventScroll: true });
}

function updateRefreshButtonState() {
  const isBusy = manualRefreshActive || pendingInventoryUpdates > 0;
  const button = $("#refresh-data-button");
  button.disabled = isBusy;
  button.setAttribute("aria-busy", String(isBusy));
}

function updateInventoryBusyState() {
  if (pendingInventoryUpdates > 0 || pendingDataRefreshes > 0) {
    inventoryBody.setAttribute("aria-busy", "true");
  } else {
    inventoryBody.removeAttribute("aria-busy");
  }
}

function trackInventoryUpdate(starting) {
  pendingInventoryUpdates = Math.max(0, pendingInventoryUpdates + (starting ? 1 : -1));
  updateRefreshButtonState();
  updateInventoryBusyState();
}

async function showInlineInventoryConflict(error, itemId, field, value) {
  if (error.status !== 409 || !error.message.includes("otra sesión")) return false;
  pendingInlineConflict = { itemId, field, value };
  let refreshed = false;
  try {
    await refresh();
    refreshed = true;
  } catch {
    // Keep the intended value until a fresh catalog snapshot is available.
  }
  const latest = refreshed ? items.find((item) => item.id === itemId && !item.archived_at) : null;
  const labels = { location: "ubicación", minimum_stock: "stock mínimo", crud_stock: "stock CRUD" };
  const fieldLabel = labels[field];
  const currentValue = latest?.[field];
  const shownCurrent = field === "location" ? currentValue || "sin ubicación" : Number.isSafeInteger(currentValue) ? formatInteger(currentValue) : "desconocido";
  const shownDesired = field === "location" ? value || "sin ubicación" : formatInteger(value);
  $("#inventory-conflict-message").textContent = latest
    ? `${latest.name}: ${fieldLabel} ahora es ${shownCurrent}; tu cambio era ${shownDesired}.`
    : `No se pudo cargar la versión actual de ${fieldLabel}. Actualiza el catálogo antes de reaplicar el cambio.`;
  $("#inventory-conflict-reapply").textContent = latest ? "Revisar y reaplicar" : "Actualizar y revisar";
  $("#inventory-conflict-reapply").hidden = false;
  $("#inventory-conflict-panel").hidden = false;
  $("#inventory-conflict-reapply").focus({ preventScroll: true });
  showToast(error.message, true);
  return true;
}

function datesForHistoryRange(days) {
  const end = new Date();
  end.setUTCHours(0, 0, 0, 0);
  const start = new Date(end);
  start.setUTCDate(start.getUTCDate() - days + 1);
  return { from: start.toISOString().slice(0, 10), to: end.toISOString().slice(0, 10) };
}

function syncHistoryDateBounds(changedSelector) {
  const from = $("#history-from");
  const to = $("#history-to");
  if (from.value && to.value && from.value > to.value) {
    if (changedSelector === "#history-from") to.value = from.value;
    else from.value = to.value;
  }
  from.max = to.value;
  to.min = from.value;
}

function restoreHistoryView() {
  try {
    const saved = JSON.parse(localStorage.getItem(historyViewKey) || "null");
    if (!saved || typeof saved !== "object") return;
    if (typeof saved.itemId === "string" && items.some((item) => String(item.id) === saved.itemId)) {
      $("#history-filter").value = saved.itemId;
    }
    if (["", "RECEIPT", "CONSUMPTION", "ADJUSTMENT"].includes(saved.eventType)) {
      $("#event-type-filter").value = saved.eventType;
    }
    if (["", "in", "out"].includes(saved.direction)) $("#event-direction-filter").value = saved.direction;
    if (["25", "50", "100"].includes(saved.pageSize)) $("#history-page-size").value = saved.pageSize;
    if (typeof saved.search === "string") $("#history-search").value = saved.search.slice(0, 120);
    if (typeof saved.fromDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(saved.fromDate)) {
      $("#history-from").value = saved.fromDate;
    }
    if (typeof saved.toDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(saved.toDate)) {
      $("#history-to").value = saved.toDate;
    }
    if (["1", "7", "30", "90"].includes(saved.range)) {
      $("#history-range").value = saved.range;
      const { from, to } = datesForHistoryRange(Number(saved.range));
      $("#history-from").value = from;
      $("#history-to").value = to;
    }
    if ($("#history-from").value && $("#history-to").value && $("#history-from").value > $("#history-to").value) {
      $("#history-from").value = "";
      $("#history-to").value = "";
    }
    syncHistoryDateBounds();
  } catch { /* El historial funciona también si el almacenamiento local está bloqueado. */ }
}

function restoreSharedHistoryView() {
  const params = new URLSearchParams(window.location.search);
  if (![...params.keys()].some((key) => key.startsWith("hist_"))) return;
  if (params.has("hist_item")) {
    const itemId = params.get("hist_item");
    $("#history-filter").value = items.some((item) => String(item.id) === itemId) ? itemId : "";
  }
  if (["", "RECEIPT", "CONSUMPTION", "ADJUSTMENT"].includes(params.get("hist_type"))) {
    $("#event-type-filter").value = params.get("hist_type");
  }
  if (["", "in", "out"].includes(params.get("hist_direction"))) {
    $("#event-direction-filter").value = params.get("hist_direction");
  }
  if (["25", "50", "100"].includes(params.get("hist_page_size"))) {
    $("#history-page-size").value = params.get("hist_page_size");
  }
  if (params.has("hist_q")) $("#history-search").value = params.get("hist_q").slice(0, 120);
  if (params.has("hist_from")) {
    const date = params.get("hist_from");
    $("#history-from").value = /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : "";
  }
  if (params.has("hist_to")) {
    const date = params.get("hist_to");
    $("#history-to").value = /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : "";
  }
  if (["", "1", "7", "30", "90"].includes(params.get("hist_range"))) {
    $("#history-range").value = params.get("hist_range");
    if (params.get("hist_range")) {
      const { from, to } = datesForHistoryRange(Number(params.get("hist_range")));
      $("#history-from").value = from;
      $("#history-to").value = to;
    }
  }
  if ($("#history-from").value && $("#history-to").value && $("#history-from").value > $("#history-to").value) {
    $("#history-from").value = "";
    $("#history-to").value = "";
  }
  syncHistoryDateBounds();
}

function shareHistoryView() {
  const url = new URL(window.location.href);
  for (const key of [...url.searchParams.keys()]) {
    if (key.startsWith("hist_") || key.startsWith("inv_") || key === "event_detail") url.searchParams.delete(key);
  }
  const values = {
    hist_item: $("#history-filter").value,
    hist_type: $("#event-type-filter").value,
    hist_direction: $("#event-direction-filter").value,
    hist_page_size: $("#history-page-size").value,
    hist_q: $("#history-search").value.trim(),
    hist_from: $("#history-from").value,
    hist_to: $("#history-to").value,
    hist_range: $("#history-range").value,
  };
  for (const [key, value] of Object.entries(values)) url.searchParams.set(key, value);
  url.hash = "history-heading-title";
  return url.href;
}

function saveHistoryView() {
  try {
    localStorage.setItem(historyViewKey, JSON.stringify({
      itemId: $("#history-filter").value,
      eventType: $("#event-type-filter").value,
      direction: $("#event-direction-filter").value,
      pageSize: $("#history-page-size").value,
      search: $("#history-search").value,
      fromDate: $("#history-from").value,
      toDate: $("#history-to").value,
      range: $("#history-range").value,
    }));
  } catch { /* El historial funciona también si el almacenamiento local está bloqueado. */ }
}

async function api(path, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  let response;
  for (let attempt = 0; attempt < 2; attempt += 1) {
    response = await fetch(path, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    });
    if (method !== "GET" || response.status !== 503 || attempt === 1) break;
    const retryAfterHeader = response.headers.get("Retry-After");
    if (retryAfterHeader === null || !retryAfterHeader.trim()) break;
    const retryAfter = Number(retryAfterHeader);
    if (!Number.isFinite(retryAfter) || retryAfter < 0 || retryAfter > 5) break;
    await new Promise((resolve) => setTimeout(resolve, retryAfter * 1000));
  }
  let data;
  try {
    data = await response.json();
  } catch {
    const error = new Error(response.ok
      ? "El servidor devolvió una respuesta no válida"
      : `El servidor respondió con HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  if (!response.ok) {
    const error = new Error(data.error || `El servidor respondió con HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return data;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function normalizeText(value) {
  return String(value).normalize("NFKD").replace(/\p{M}/gu, "").toLocaleLowerCase("es").replace(/ß/g, "ss").replace(/ς/g, "σ");
}

function summarizeLocations(sourceItems) {
  const locations = new Map();
  sourceItems.forEach((item) => {
    const label = (item.location || "").trim();
    const key = normalizeText(label);
    if (!locations.has(key)) {
      locations.set(key, {
        key,
        label: label || "Sin ubicación",
        items: 0,
        crudStock: 0n,
        eventStock: 0n,
        zeroStockItems: 0,
        crudZeroItems: 0,
        minimumStock: 0n,
        noMinimumItems: 0,
        differentItems: 0,
        differenceUnits: 0n,
        lowStockItems: 0,
        restockUnits: 0n,
      });
    }
    const summary = locations.get(key);
    const crudStock = BigInt(item.crud_stock);
    const eventStock = BigInt(item.event_stock);
    const minimumStock = BigInt(item.minimum_stock);
    const difference = crudStock - eventStock;
    summary.items += 1;
    summary.crudStock += crudStock;
    summary.eventStock += eventStock;
    if (item.event_stock === 0) summary.zeroStockItems += 1;
    if (item.crud_stock === 0) summary.crudZeroItems += 1;
    summary.minimumStock += minimumStock;
    if (item.minimum_stock === 0) summary.noMinimumItems += 1;
    if (difference) {
      summary.differentItems += 1;
      summary.differenceUnits += difference < 0n ? -difference : difference;
    }
    if (item.minimum_stock > 0 && item.event_stock < item.minimum_stock) {
      summary.lowStockItems += 1;
      summary.restockUnits += BigInt(item.minimum_stock - item.event_stock);
    }
  });
  return [...locations.values()].sort((a, b) => Number(!a.key) - Number(!b.key) || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
}

function renderLocationSummary() {
  const activeItems = items.filter((item) => !item.archived_at);
  const summaries = summarizeLocations(activeItems);
  const sortMode = $("#location-summary-sort").value;
  updateLocationSummaryExportLinks();
  const byLocation = (a, b) => Number(!a.key) - Number(!b.key) || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0);
  summaries.sort((a, b) => {
    let order = 0;
    if (sortMode === "items") order = b.items - a.items;
    if (sortMode === "crud") order = b.crudStock === a.crudStock ? 0 : b.crudStock > a.crudStock ? 1 : -1;
    if (sortMode === "stock") order = b.eventStock === a.eventStock ? 0 : b.eventStock > a.eventStock ? 1 : -1;
    if (sortMode === "zero-stock") order = b.zeroStockItems - a.zeroStockItems;
    if (sortMode === "crud-zero") order = b.crudZeroItems - a.crudZeroItems;
    if (sortMode === "minimum") order = b.minimumStock === a.minimumStock ? 0 : b.minimumStock > a.minimumStock ? 1 : -1;
    if (sortMode === "no-minimum") order = b.noMinimumItems - a.noMinimumItems;
    if (sortMode === "restock") order = b.restockUnits === a.restockUnits ? 0 : b.restockUnits > a.restockUnits ? 1 : -1;
    if (sortMode === "differences") order = b.differenceUnits === a.differenceUnits ? 0 : b.differenceUnits > a.differenceUnits ? 1 : -1;
    return order || byLocation(a, b);
  });
  const sortHeaderId = {
    location: "location-summary-sort-location",
    items: "location-summary-sort-items",
    crud: "location-summary-sort-crud",
    stock: "location-summary-sort-stock",
    "zero-stock": "location-summary-sort-zero-stock",
    "crud-zero": "location-summary-sort-crud-zero",
    minimum: "location-summary-sort-minimum",
    "no-minimum": "location-summary-sort-no-minimum",
    restock: "location-summary-sort-restock",
    differences: "location-summary-sort-differences",
  }[sortMode];
  document.querySelectorAll("#location-summary-dialog thead th").forEach((header) => header.removeAttribute("aria-sort"));
  $(`#${sortHeaderId}`).setAttribute("aria-sort", sortMode === "location" ? "ascending" : "descending");
  const total = summaries.reduce((result, summary) => ({
    items: result.items + summary.items,
    crudStock: result.crudStock + summary.crudStock,
    eventStock: result.eventStock + summary.eventStock,
    zeroStockItems: result.zeroStockItems + summary.zeroStockItems,
    crudZeroItems: result.crudZeroItems + summary.crudZeroItems,
    minimumStock: result.minimumStock + summary.minimumStock,
    noMinimumItems: result.noMinimumItems + summary.noMinimumItems,
    differentItems: result.differentItems + summary.differentItems,
    differenceUnits: result.differenceUnits + summary.differenceUnits,
    lowStockItems: result.lowStockItems + summary.lowStockItems,
    restockUnits: result.restockUnits + summary.restockUnits,
  }), {
    items: 0, crudStock: 0n, eventStock: 0n, zeroStockItems: 0, crudZeroItems: 0, minimumStock: 0n, noMinimumItems: 0, differentItems: 0,
    differenceUnits: 0n, lowStockItems: 0, restockUnits: 0n,
  });
  $("#location-summary-rows").innerHTML = summaries.map((summary) => `<tr>
    <td><button class="location-summary-link" type="button" data-location-summary-filter="${summary.key ? `loc:${escapeHtml(summary.key)}` : "missing"}" aria-label="Ver artículos de ${escapeHtml(summary.label)}">${escapeHtml(summary.label)}</button></td><td>${formatInteger(summary.items)}</td>
    <td>${summary.crudStock.toLocaleString("es-ES")}</td><td>${summary.eventStock.toLocaleString("es-ES")}</td>
    <td><button class="location-summary-link" type="button" data-location-summary-filter="${summary.key ? `loc:${escapeHtml(summary.key)}` : "missing"}" data-summary-condition="zero-stock" aria-label="Ver ${formatInteger(summary.zeroStockItems)} artículos sin stock de eventos en ${escapeHtml(summary.label)}" ${summary.zeroStockItems ? "" : "disabled"}>${formatInteger(summary.zeroStockItems)}</button></td>
    <td><button class="location-summary-link" type="button" data-location-summary-filter="${summary.key ? `loc:${escapeHtml(summary.key)}` : "missing"}" data-summary-condition="crud-zero" aria-label="Ver ${formatInteger(summary.crudZeroItems)} artículos con stock CRUD cero en ${escapeHtml(summary.label)}" ${summary.crudZeroItems ? "" : "disabled"}>${formatInteger(summary.crudZeroItems)}</button></td><td>${summary.minimumStock.toLocaleString("es-ES")}</td>
    <td><button class="location-summary-link" type="button" data-location-summary-filter="${summary.key ? `loc:${escapeHtml(summary.key)}` : "missing"}" data-summary-condition="no-minimum" aria-label="Ver ${formatInteger(summary.noMinimumItems)} artículos sin mínimo configurado en ${escapeHtml(summary.label)}" ${summary.noMinimumItems ? "" : "disabled"}>${formatInteger(summary.noMinimumItems)}</button></td>
    <td>${renderLocationDifference(summary.crudStock, summary.eventStock)}</td>
    <td><button class="location-summary-link" type="button" data-location-summary-filter="${summary.key ? `loc:${escapeHtml(summary.key)}` : "missing"}" data-summary-condition="differences" aria-label="Ver ${formatInteger(summary.differentItems)} artículos con diferencias en ${escapeHtml(summary.label)}" ${summary.differentItems ? "" : "disabled"}>${formatInteger(summary.differentItems)}</button></td><td>${summary.differenceUnits.toLocaleString("es-ES")}</td>
    <td><button class="location-summary-link" type="button" data-location-summary-filter="${summary.key ? `loc:${escapeHtml(summary.key)}` : "missing"}" data-summary-condition="low-stock" aria-label="Ver ${formatInteger(summary.lowStockItems)} artículos bajo el mínimo en ${escapeHtml(summary.label)}" ${summary.lowStockItems ? "" : "disabled"}>${formatInteger(summary.lowStockItems)}</button></td><td>${summary.restockUnits.toLocaleString("es-ES")}</td>
  </tr>`).join("");
  $("#location-summary-total").innerHTML = `<tr>
    <td>Total activo</td><td>${formatInteger(total.items)}</td>
    <td>${total.crudStock.toLocaleString("es-ES")}</td><td>${total.eventStock.toLocaleString("es-ES")}</td>
    <td>${formatInteger(total.zeroStockItems)}</td><td>${formatInteger(total.crudZeroItems)}</td><td>${total.minimumStock.toLocaleString("es-ES")}</td><td>${formatInteger(total.noMinimumItems)}</td>
    <td>${renderLocationDifference(total.crudStock, total.eventStock)}</td>
    <td>${formatInteger(total.differentItems)}</td><td>${total.differenceUnits.toLocaleString("es-ES")}</td>
    <td>${formatInteger(total.lowStockItems)}</td><td>${total.restockUnits.toLocaleString("es-ES")}</td>
  </tr>`;
  if (!$("#location-summary-dialog").open) $("#location-summary-dialog").showModal();
}

function formatInteger(value) {
  return value.toLocaleString("es-ES");
}

function updateLocationSummaryExportLinks() {
  const query = new URLSearchParams({ sort: $("#location-summary-sort").value }).toString();
  const href = `/api/locations/export.csv?${query}`;
  $("#location-summary-export-csv").href = href;
  $("#location-summary-download").href = href;
}

function renderLocationDifference(crudStock, eventStock) {
  const difference = crudStock - eventStock;
  const kind = difference === 0n ? "same" : difference > 0n ? "positive" : "negative";
  const text = `${difference > 0n ? "+" : ""}${difference.toLocaleString("es-ES")}`;
  return `<span class="difference-pill ${kind}">${text}</span>`;
}

function formatStockDifference(item, eventStock) {
  const difference = item.crud_stock - eventStock;
  return `Diferencia CRUD − eventos: ${difference > 0 ? "+" : ""}${formatInteger(difference)} uds.`;
}

function updateCharacterCounts() {
  for (const [input, counter] of [
    [$("#movement-form").elements.reason, $("#movement-reason-count")],
    [$("#correction-form").elements.reason, $("#correction-reason-count")],
    [$("#item-form").elements.sku, $("#item-sku-count")],
    [$("#item-form").elements.name, $("#item-name-count")],
    [$("#item-form").elements.location, $("#item-location-count")],
  ]) {
    counter.textContent = `${input.value.length} / ${input.maxLength}`;
  }
}

function showToast(message, isError = false) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("toast-error", isError);
  toast.classList.add("toast-visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("toast-visible"), 3200);
}

function scrollToElement(element, block = "start") {
  element.scrollIntoView({
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    block,
  });
}

async function copyToClipboard(value) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value);
      return true;
    }
  } catch { /* En contextos no seguros, intenta el método compatible con navegadores antiguos. */ }
  const field = document.createElement("textarea");
  const previousFocus = document.activeElement;
  field.value = value;
  field.readOnly = true;
  field.setAttribute("aria-hidden", "true");
  field.className = "clipboard-copy-buffer";
  document.body.append(field);
  let copied = false;
  try {
    field.select();
    field.setSelectionRange(0, field.value.length);
    copied = document.execCommand("copy");
  } catch { /* El navegador puede bloquear también execCommand. */ }
  field.remove();
  if (typeof previousFocus?.focus === "function") previousFocus.focus({ preventScroll: true });
  return copied;
}

function optionsMarkup(selected = "", availableItems = items) {
  const prompt = availableItems.length ? "Selecciona un artículo" : "No hay artículos activos";
  return `<option value="">${prompt}</option>${availableItems.map((item) =>
    `<option value="${item.id}" ${String(item.id) === String(selected) ? "selected" : ""}>${escapeHtml(item.sku)} · ${escapeHtml(item.name)}${item.location ? ` · ${escapeHtml(item.location)}` : ""} · Eventos ${formatInteger(item.event_stock)} / CRUD ${formatInteger(item.crud_stock)} uds.${item.minimum_stock > 0 && item.event_stock < item.minimum_stock ? " · bajo mínimo" : ""}</option>`
  ).join("")}`;
}

function setStockPreview(element, message, isError = false, canSubmit = !isError, isWarning = false) {
  element.textContent = message;
  element.classList.toggle("preview-error", isError);
  element.classList.toggle("preview-warning", isWarning);
  element.hidden = false;
  const form = element.closest("form");
  form.dataset.previewInvalid = String(!canSubmit);
  form.querySelector('button[type="submit"]').disabled = Boolean(form.dataset.saving) || !canSubmit;
}

function hideStockPreview(element) {
  element.hidden = true;
  const form = element.closest("form");
  form.dataset.previewInvalid = "false";
  form.querySelector('button[type="submit"]').disabled = Boolean(form.dataset.saving);
}

function updateMovementPreview() {
  const form = $("#movement-form");
  const preview = $("#movement-preview");
  const item = items.find((row) => row.id === Number(form.elements.item_id.value));
  const rawQuantity = form.elements.quantity.value;
  if (!item) {
    hideStockPreview(preview);
    return;
  }
  if (!rawQuantity) {
    const minimum = item.minimum_stock > 0 ? ` · mínimo: ${item.minimum_stock} uds` : "";
    setStockPreview(preview, `Stock actual de eventos: ${formatInteger(item.event_stock)} uds. · CRUD: ${formatInteger(item.crud_stock)} uds.${minimum} · ${formatStockDifference(item, item.event_stock)}`);
    return;
  }
  const quantity = Number(rawQuantity);
  if (!Number.isSafeInteger(quantity) || quantity < 1) {
    setStockPreview(preview, "Introduce una cantidad entera positiva.", true);
    return;
  }
  const isConsumption = form.elements.type.value === "CONSUMPTION";
  const delta = isConsumption ? -quantity : quantity;
  const resultingStock = item.event_stock + delta;
  if (resultingStock < 0) {
    setStockPreview(preview, `Stock insuficiente: hay ${formatInteger(item.event_stock)} uds. y el consumo dejaría un saldo negativo.`, true);
  } else if (resultingStock > Number.MAX_SAFE_INTEGER) {
    setStockPreview(preview, `El saldo superaría el máximo de ${formatInteger(Number.MAX_SAFE_INTEGER)} uds.`, true);
  } else if (item.minimum_stock > 0 && resultingStock < item.minimum_stock) {
    const operation = isConsumption ? "consumo" : "entrada";
    setStockPreview(
      preview,
      `Atención: la ${operation} dejará ${formatInteger(item.minimum_stock - resultingStock)} uds. por debajo del mínimo (${formatInteger(item.minimum_stock)}). Saldo resultante: ${formatInteger(resultingStock)} uds. · ${formatStockDifference(item, resultingStock)}`,
      false,
      true,
      true,
    );
  } else {
    const operation = isConsumption ? "consumo" : "entrada";
    setStockPreview(preview, `Saldo tras la ${operation}: ${formatInteger(resultingStock)} uds. (${delta > 0 ? "+" : ""}${formatInteger(delta)}) · ${formatStockDifference(item, resultingStock)}`);
  }
}

function updateCorrectionPreview() {
  const form = $("#correction-form");
  const preview = $("#correction-preview");
  const item = items.find((row) => row.id === Number(form.elements.item_id.value));
  const rawTarget = form.elements.target_stock.value;
  if (!item) {
    hideStockPreview(preview);
    return;
  }
  if (!rawTarget) {
    const minimum = item.minimum_stock > 0 ? ` · mínimo: ${item.minimum_stock} uds` : "";
    setStockPreview(preview, `Stock actual de eventos: ${formatInteger(item.event_stock)} uds. · CRUD: ${formatInteger(item.crud_stock)} uds.${minimum}. ${formatStockDifference(item, item.event_stock)} Introduce el recuento físico para calcular el ajuste.`);
    return;
  }
  const target = Number(rawTarget);
  if (!Number.isSafeInteger(target) || target < 0) {
    setStockPreview(preview, "Indica un stock real entero y no negativo.", true);
    return;
  }
  const delta = target - item.event_stock;
  if (delta === 0) {
    setStockPreview(preview, `El stock ya coincide: ${formatInteger(target)} uds. No se creará ningún evento. ${formatStockDifference(item, target)}`, false, false);
  } else if (item.minimum_stock > 0 && target < item.minimum_stock) {
    setStockPreview(
      preview,
      `Atención: el ajuste dejará ${formatInteger(item.minimum_stock - target)} uds. por debajo del mínimo (${formatInteger(item.minimum_stock)}). Saldo resultante: ${formatInteger(target)} uds. · ${formatStockDifference(item, target)}`,
      false,
      true,
      true,
    );
  } else {
    setStockPreview(preview, `Se registrará un ajuste de ${delta > 0 ? "+" : ""}${formatInteger(delta)} uds.; saldo resultante: ${formatInteger(target)} uds. · ${formatStockDifference(item, target)}`);
  }
}

const inventorySortHeaders = {
  name: ["inventory-sort-item", "ascending"],
  sku: ["inventory-sort-sku", "ascending"],
  location: ["inventory-sort-location", "ascending"],
  "low-stock": ["inventory-sort-events", "other"],
  "stock-asc": ["inventory-sort-events", "ascending"],
  "stock-desc": ["inventory-sort-events", "descending"],
  "crud-asc": ["inventory-sort-crud", "ascending"],
  "crud-desc": ["inventory-sort-crud", "descending"],
  "minimum-asc": ["inventory-sort-minimum", "ascending"],
  "minimum-desc": ["inventory-sort-minimum", "descending"],
  "crud-excess": ["inventory-sort-difference", "descending"],
  "events-excess": ["inventory-sort-difference", "ascending"],
  difference: ["inventory-sort-difference", "other"],
  activity: ["inventory-sort-events", "descending"],
  archived: ["inventory-sort-item", "descending"],
};

function updateInventorySortHeader(sortMode) {
  document.querySelectorAll(".inventory-table thead th[aria-sort]").forEach((header) => header.removeAttribute("aria-sort"));
  const [headerId, direction] = inventorySortHeaders[sortMode] || [];
  if (headerId) document.getElementById(headerId).setAttribute("aria-sort", direction);
}

function renderItems() {
  const sortMode = $("#inventory-sort").value;
  updateInventorySortHeader(sortMode);
  const activeItems = items.filter((item) => !item.archived_at);
  const archivedItems = items.filter((item) => item.archived_at);
  const showArchived = $("#show-archived-items").checked;
  const catalogItems = showArchived ? archivedItems : activeItems;
  const selectedLocation = $("#inventory-location-filter").value || pendingInventoryLocationFilter;
  const locations = new Map();
  let unassignedLocationCount = 0;
  let unassignedLocationStock = 0n;
  let catalogLocationStock = 0n;
  catalogItems.forEach((item) => {
    const label = (item.location || "").trim();
    const key = normalizeText(label);
    const stock = BigInt(item.event_stock);
    catalogLocationStock += stock;
    if (!key) {
      unassignedLocationCount += 1;
      unassignedLocationStock += stock;
      return;
    }
    const location = locations.get(key);
    if (location) {
      location.count += 1;
      location.stock += stock;
    } else locations.set(key, { label, count: 1, stock });
  });
  $("#inventory-location-filter").innerHTML = `<option value="">Todas · ${formatInteger(catalogItems.length)} art. · ${catalogLocationStock.toLocaleString("es-ES")} uds.</option>${unassignedLocationCount ? `<option value="missing">Sin ubicación · ${formatInteger(unassignedLocationCount)} art. · ${unassignedLocationStock.toLocaleString("es-ES")} uds.</option>` : ""}${[...locations]
    .sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0)
    .map(([key, location]) => `<option value="loc:${escapeHtml(key)}">${escapeHtml(location.label)} · ${formatInteger(location.count)} art. · ${location.stock.toLocaleString("es-ES")} uds.</option>`)
    .join("")}`;
  const selectedLocationKey = selectedLocation.startsWith("loc:") ? selectedLocation.slice(4) : "";
  $("#inventory-location-filter").value = selectedLocation === "missing" && unassignedLocationCount > 0
    ? "missing"
    : locations.has(selectedLocationKey) ? `loc:${selectedLocationKey}` : "";
  if (itemsLoaded) pendingInventoryLocationFilter = "";
  saveInventoryView();
  const itemsWithoutMovements = catalogItems.filter((item) => !item.last_event_at).length;
  $("#inventory-no-movements-count").textContent = `(${itemsWithoutMovements})`;
  $("#inventory-no-movements-label").hidden = catalogItems.length === 0;
  const zeroStockItems = catalogItems.filter((item) => item.event_stock === 0).length;
  $("#inventory-zero-stock-count").textContent = `(${zeroStockItems})`;
  $("#inventory-zero-stock-label").hidden = catalogItems.length === 0;
  const crudZeroItems = catalogItems.filter((item) => item.crud_stock === 0).length;
  $("#inventory-crud-zero-count").textContent = `(${crudZeroItems})`;
  $("#inventory-crud-zero-label").hidden = catalogItems.length === 0;
  const zeroStockExport = $("#zero-stock-export-csv");
  const activeZeroStockItems = activeItems.filter((item) => item.event_stock === 0).length;
  zeroStockExport.hidden = showArchived || activeZeroStockItems === 0;
  zeroStockExport.textContent = `Lista de stock cero CSV · ${activeZeroStockItems}`;
  zeroStockExport.title = `${activeZeroStockItems} artículos activos con stock de eventos cero`;
  const crudZeroExport = $("#crud-zero-export-csv");
  const activeCrudZeroItems = activeItems.filter((item) => item.crud_stock === 0).length;
  crudZeroExport.hidden = showArchived || activeCrudZeroItems === 0;
  crudZeroExport.textContent = `Lista de stock CRUD cero CSV · ${activeCrudZeroItems}`;
  crudZeroExport.title = `${activeCrudZeroItems} artículos activos con stock CRUD cero`;
  const itemsWithoutMinimum = catalogItems.filter((item) => item.minimum_stock === 0).length;
  $("#inventory-no-minimum-count").textContent = `(${itemsWithoutMinimum})`;
  $("#inventory-no-minimum-label").hidden = catalogItems.length === 0;
  const activeItemsWithoutMinimum = activeItems.filter((item) => item.minimum_stock === 0).length;
  const noMinimumExport = $("#no-minimum-export-csv");
  noMinimumExport.hidden = showArchived || activeItemsWithoutMinimum === 0;
  noMinimumExport.textContent = `Lista sin mínimo CSV · ${activeItemsWithoutMinimum}`;
  noMinimumExport.title = `${activeItemsWithoutMinimum} artículos activos sin stock mínimo configurado`;
  const minimumSheetExport = $("#minimum-stock-sheet-export-csv");
  const minimumSheetLimitNote = $("#minimum-stock-sheet-limit-note");
  const minimumSheetSearch = $("#inventory-search").value.trim();
  const minimumSheetLocation = $("#inventory-location-filter").value;
  const differenceDirection = $("#inventory-difference-direction").value;
  const minimumSheetFilters = [
    ["differences_only", $("#inventory-differences-only").checked],
    ["low_stock", $("#inventory-low-stock-only").checked],
    ["no_minimum", $("#inventory-no-minimum-only").checked],
    ["zero_stock", $("#inventory-zero-stock-only").checked],
    ["crud_zero", $("#inventory-crud-zero-only").checked],
    ["no_movements", $("#inventory-no-movements-only").checked],
  ];
  const minimumSheetLocationItem = minimumSheetLocation.startsWith("loc:")
    ? activeItems.find((item) => normalizeText(item.location || "") === minimumSheetLocation.slice(4))
    : null;
  const minimumSheetLocationName = minimumSheetLocationItem?.location || "";
  const minimumSheetItems = activeItems.filter((item) => {
    if (minimumSheetSearch && !normalizeText(`${item.name} ${item.sku} ${item.location || ""}`).includes(normalizeText(minimumSheetSearch))) return false;
    if (minimumSheetLocation === "missing" && (item.location || "").trim()) return false;
    if (minimumSheetLocationName && normalizeText(item.location || "") !== normalizeText(minimumSheetLocationName)) return false;
    if (differenceDirection === "crud-more" && item.crud_stock <= item.event_stock) return false;
    if (differenceDirection === "events-more" && item.event_stock <= item.crud_stock) return false;
    if ($("#inventory-differences-only").checked && item.crud_stock === item.event_stock) return false;
    if ($("#inventory-low-stock-only").checked && !(item.minimum_stock > 0 && item.event_stock < item.minimum_stock)) return false;
    if ($("#inventory-no-minimum-only").checked && item.minimum_stock !== 0) return false;
    if ($("#inventory-zero-stock-only").checked && item.event_stock !== 0) return false;
    if ($("#inventory-crud-zero-only").checked && item.crud_stock !== 0) return false;
    if ($("#inventory-no-movements-only").checked && item.last_event_at) return false;
    return true;
  });
  const minimumSheetParams = new URLSearchParams();
  if (minimumSheetSearch) minimumSheetParams.set("q", minimumSheetSearch);
  if (minimumSheetLocation === "missing") minimumSheetParams.set("location_missing", "true");
  else if (minimumSheetLocationName) minimumSheetParams.set("location", minimumSheetLocationName);
  if (differenceDirection) minimumSheetParams.set("difference_direction", differenceDirection);
  minimumSheetFilters.forEach(([name, enabled]) => { if (enabled) minimumSheetParams.set(name, "true"); });
  minimumSheetExport.href = `/api/items/minimum-stock-sheet.csv${minimumSheetParams.size ? `?${minimumSheetParams}` : ""}`;
  minimumSheetExport.hidden = showArchived || minimumSheetItems.length === 0 || minimumSheetItems.length > 10_000;
  minimumSheetExport.textContent = `Hoja de mínimos CSV · ${minimumSheetItems.length}`;
  minimumSheetExport.title = `${minimumSheetItems.length} artículos activos incluidos`;
  $("#minimum-stock-import-label").hidden = showArchived || activeItems.length === 0;
  minimumSheetLimitNote.hidden = showArchived || minimumSheetItems.length <= 10_000;
  minimumSheetLimitNote.textContent = minimumSheetItems.length > 10_000 ? "Filtra por búsqueda, ubicación o estado para preparar una hoja de hasta 10.000 artículos." : "";
  const locationSheetExport = $("#location-sheet-export-csv");
  const locationSheetLimitNote = $("#location-sheet-limit-note");
  const locationSheetFilters = [
    ["differences_only", $("#inventory-differences-only").checked],
    ["low_stock", $("#inventory-low-stock-only").checked],
    ["no_minimum", $("#inventory-no-minimum-only").checked],
    ["zero_stock", $("#inventory-zero-stock-only").checked],
    ["crud_zero", $("#inventory-crud-zero-only").checked],
    ["no_movements", $("#inventory-no-movements-only").checked],
  ];
  const locationSheetItems = activeItems.filter((item) => {
    if (minimumSheetSearch && !normalizeText(`${item.name} ${item.sku} ${item.location || ""}`).includes(normalizeText(minimumSheetSearch))) return false;
    if (minimumSheetLocation === "missing" && (item.location || "").trim()) return false;
    if (minimumSheetLocationName && normalizeText(item.location || "") !== normalizeText(minimumSheetLocationName)) return false;
    if (differenceDirection === "crud-more" && item.crud_stock <= item.event_stock) return false;
    if (differenceDirection === "events-more" && item.event_stock <= item.crud_stock) return false;
    if ($("#inventory-differences-only").checked && item.crud_stock === item.event_stock) return false;
    if ($("#inventory-low-stock-only").checked && !(item.minimum_stock > 0 && item.event_stock < item.minimum_stock)) return false;
    if ($("#inventory-no-minimum-only").checked && item.minimum_stock !== 0) return false;
    if ($("#inventory-zero-stock-only").checked && item.event_stock !== 0) return false;
    if ($("#inventory-crud-zero-only").checked && item.crud_stock !== 0) return false;
    if ($("#inventory-no-movements-only").checked && item.last_event_at) return false;
    return true;
  });
  const locationSheetParams = new URLSearchParams();
  if (minimumSheetSearch) locationSheetParams.set("q", minimumSheetSearch);
  if (minimumSheetLocation === "missing") locationSheetParams.set("location_missing", "true");
  else if (minimumSheetLocationName) locationSheetParams.set("location", minimumSheetLocationName);
  if (differenceDirection) locationSheetParams.set("difference_direction", differenceDirection);
  locationSheetFilters.forEach(([name, enabled]) => { if (enabled) locationSheetParams.set(name, "true"); });
  locationSheetExport.href = `/api/items/location-sheet.csv${locationSheetParams.size ? `?${locationSheetParams}` : ""}`;
  locationSheetExport.hidden = showArchived || locationSheetItems.length === 0 || locationSheetItems.length > 10_000;
  locationSheetExport.textContent = `Hoja de ubicaciones CSV · ${locationSheetItems.length}`;
  locationSheetExport.title = `${locationSheetItems.length} artículos activos incluidos`;
  $("#location-sheet-import-label").hidden = showArchived || activeItems.length === 0;
  locationSheetLimitNote.hidden = showArchived || locationSheetItems.length <= 10_000;
  locationSheetLimitNote.textContent = locationSheetItems.length > 10_000 ? "Filtra por búsqueda, ubicación o estado para preparar una hoja de hasta 10.000 artículos." : "";
  const crudStockSheetExport = $("#crud-stock-sheet-export-csv");
  const crudStockSheetLimitNote = $("#crud-stock-sheet-limit-note");
  const crudStockSheetFilters = [
    ["differences_only", $("#inventory-differences-only").checked],
    ["low_stock", $("#inventory-low-stock-only").checked],
    ["no_minimum", $("#inventory-no-minimum-only").checked],
    ["zero_stock", $("#inventory-zero-stock-only").checked],
    ["crud_zero", $("#inventory-crud-zero-only").checked],
    ["no_movements", $("#inventory-no-movements-only").checked],
  ];
  const crudStockSheetItems = activeItems.filter((item) => {
    if (minimumSheetSearch && !normalizeText(`${item.name} ${item.sku} ${item.location || ""}`).includes(normalizeText(minimumSheetSearch))) return false;
    if (minimumSheetLocation === "missing" && (item.location || "").trim()) return false;
    if (minimumSheetLocationName && normalizeText(item.location || "") !== normalizeText(minimumSheetLocationName)) return false;
    if (differenceDirection === "crud-more" && item.crud_stock <= item.event_stock) return false;
    if (differenceDirection === "events-more" && item.event_stock <= item.crud_stock) return false;
    if ($("#inventory-differences-only").checked && item.crud_stock === item.event_stock) return false;
    if ($("#inventory-low-stock-only").checked && !(item.minimum_stock > 0 && item.event_stock < item.minimum_stock)) return false;
    if ($("#inventory-no-minimum-only").checked && item.minimum_stock !== 0) return false;
    if ($("#inventory-zero-stock-only").checked && item.event_stock !== 0) return false;
    if ($("#inventory-crud-zero-only").checked && item.crud_stock !== 0) return false;
    if ($("#inventory-no-movements-only").checked && item.last_event_at) return false;
    return true;
  });
  const crudStockSheetParams = new URLSearchParams();
  if (minimumSheetSearch) crudStockSheetParams.set("q", minimumSheetSearch);
  if (minimumSheetLocation === "missing") crudStockSheetParams.set("location_missing", "true");
  else if (minimumSheetLocationName) crudStockSheetParams.set("location", minimumSheetLocationName);
  if (differenceDirection) crudStockSheetParams.set("difference_direction", differenceDirection);
  crudStockSheetFilters.forEach(([name, enabled]) => { if (enabled) crudStockSheetParams.set(name, "true"); });
  crudStockSheetExport.href = `/api/items/crud-stock-sheet.csv${crudStockSheetParams.size ? `?${crudStockSheetParams}` : ""}`;
  crudStockSheetExport.hidden = showArchived || crudStockSheetItems.length === 0 || crudStockSheetItems.length > 10_000;
  crudStockSheetExport.textContent = `Hoja stock CRUD CSV · ${crudStockSheetItems.length}`;
  crudStockSheetExport.title = `${crudStockSheetItems.length} artículos activos incluidos`;
  $("#crud-stock-sheet-import-label").hidden = showArchived || activeItems.length === 0;
  crudStockSheetLimitNote.hidden = showArchived || crudStockSheetItems.length <= 10_000;
  crudStockSheetLimitNote.textContent = crudStockSheetItems.length > 10_000 ? "Filtra por búsqueda, ubicación o estado para preparar una hoja de hasta 10.000 artículos." : "";
  $("#archived-item-count").textContent = `(${archivedItems.length})`;
  $("#archived-items-filter-label").hidden = archivedItems.length === 0;
  const hasInventoryFilters = $("#inventory-search").value.trim() || $("#inventory-location-filter").value || $("#inventory-differences-only").checked || $("#inventory-difference-direction").value || $("#inventory-low-stock-only").checked || $("#inventory-no-minimum-only").checked || $("#inventory-zero-stock-only").checked || $("#inventory-crud-zero-only").checked || $("#inventory-no-movements-only").checked;
  $("#item-count").textContent = activeItems.length;
  $("#all-items-card").setAttribute("aria-pressed", String(!showArchived && !hasInventoryFilters));
  $("#clear-inventory-filters").hidden = !showArchived && !hasInventoryFilters;
  const totalEventStock = activeItems.reduce((total, item) => total + BigInt(item.event_stock), 0n);
  const totalCrudStock = activeItems.reduce((total, item) => total + BigInt(item.crud_stock), 0n);
  const totalEventStockExact = totalEventStock.toLocaleString("es-ES");
  const totalCrudStockExact = totalCrudStock.toLocaleString("es-ES");
  const stockTotal = $("#event-stock-total");
  stockTotal.textContent = totalEventStock.toLocaleString("es-ES", { notation: "compact", maximumFractionDigits: 1 });
  stockTotal.setAttribute("aria-label", `${totalEventStockExact} unidades según eventos; ${totalCrudStockExact} unidades según CRUD`);
  stockTotal.title = `${totalEventStockExact} unidades`;
  const crudStockTotal = $("#crud-stock-total");
  crudStockTotal.textContent = `CRUD ${totalCrudStock.toLocaleString("es-ES", { notation: "compact", maximumFractionDigits: 1 })} uds.`;
  crudStockTotal.title = `${totalCrudStockExact} unidades según CRUD`;
  $("#demo-seed").hidden = items.length > 0;
  const locationCount = new Set(activeItems.map((item) => normalizeText((item.location || "").trim()))).size;
  $("#location-summary-button").hidden = activeItems.length === 0;
  $("#location-summary-button").textContent = `Ver resumen por ubicación · ${locationCount}`;
  const locationSummaryExport = $("#location-summary-export-csv");
  locationSummaryExport.hidden = activeItems.length === 0;
  locationSummaryExport.textContent = `Resumen de ubicaciones CSV · ${locationCount}`;
  locationSummaryExport.title = `${locationCount} ubicaciones, incluida la ubicación vacía si existe`;
  updateLocationSummaryExportLinks();
  updateCountSheetExportLink();
  $("#count-sheet-import-label").hidden = activeItems.length === 0;
  const differenceItems = activeItems.filter((item) => item.crud_stock !== item.event_stock);
  const differenceCount = differenceItems.length;
  const differenceUnits = differenceItems.reduce((total, item) => {
    const gap = BigInt(item.crud_stock) - BigInt(item.event_stock);
    return total + (gap < 0n ? -gap : gap);
  }, 0n);
  const lowStockItems = activeItems.filter((item) => item.minimum_stock > 0 && item.event_stock < item.minimum_stock);
  const lowStockCount = lowStockItems.length;
  const restockUnits = lowStockItems.reduce(
    (total, item) => total + BigInt(item.minimum_stock - item.event_stock),
    0n,
  );
  $("#difference-count").textContent = differenceCount;
  const differenceUnitsExact = differenceUnits.toLocaleString("es-ES");
  const differenceUnitsCompact = differenceUnits.toLocaleString("es-ES", { notation: "compact", maximumFractionDigits: 1 });
  const differenceExport = $("#difference-export-csv");
  differenceExport.hidden = differenceCount === 0;
  differenceExport.textContent = `Lista de conciliación CSV · ${differenceCount}`;
  differenceExport.title = `${differenceCount} artículos activos; ${differenceUnitsExact} unidades por conciliar en total`;
  const crudMoreItems = differenceItems.filter((item) => item.crud_stock > item.event_stock).length;
  const eventsMoreItems = differenceItems.filter((item) => item.event_stock > item.crud_stock).length;
  const crudMoreExport = $("#crud-more-export-csv");
  crudMoreExport.hidden = crudMoreItems === 0;
  crudMoreExport.textContent = `CRUD mayor que eventos CSV · ${crudMoreItems}`;
  const eventsMoreExport = $("#events-more-export-csv");
  eventsMoreExport.hidden = eventsMoreItems === 0;
  eventsMoreExport.textContent = `Eventos mayores que CRUD CSV · ${eventsMoreItems}`;
  $("#difference-note").textContent = `${differenceUnitsCompact} uds. por conciliar`;
  $("#difference-note").title = `Suma de las diferencias absolutas entre CRUD y eventos: ${differenceUnitsExact} unidades`;
  $("#difference-card").setAttribute(
    "aria-label",
    `Filtrar ${differenceCount} artículos con diferencias; suma de diferencias absolutas: ${differenceUnitsExact} unidades`,
  );
  $("#difference-card").classList.toggle("difference-alert", differenceCount > 0);
  $("#difference-card").setAttribute("aria-pressed", String($("#inventory-differences-only").checked));
  $("#low-stock-count").textContent = lowStockCount;
  const restockUnitsExact = restockUnits.toLocaleString("es-ES");
  const restockExport = $("#restock-export-csv");
  restockExport.hidden = lowStockCount === 0;
  restockExport.textContent = `Lista de reposición CSV · ${lowStockCount}`;
  restockExport.title = `${lowStockCount} artículos activos; ${restockUnitsExact} unidades por reponer en total`;
  const restockUnitsCompact = restockUnits.toLocaleString("es-ES", { notation: "compact", maximumFractionDigits: 1 });
  $("#low-stock-note").textContent = `${restockUnitsCompact} uds. por reponer`;
  $("#low-stock-note").title = `Unidades necesarias para alcanzar el mínimo de cada artículo con stock bajo: ${restockUnitsExact}`;
  $("#low-stock-card").setAttribute(
    "aria-label",
    `Filtrar ${lowStockCount} artículos por debajo del stock mínimo; faltan ${restockUnitsExact} unidades para alcanzar sus mínimos`,
  );
  $("#low-stock-card").classList.toggle("low-stock-alert", lowStockCount > 0);
  $("#low-stock-card").setAttribute("aria-pressed", String($("#inventory-low-stock-only").checked));
  const selects = [...document.querySelectorAll(".item-select"), $("#movement-item")];
  const selected = selects.map((select) => select.value);
  selects.forEach((select, index) => { select.innerHTML = optionsMarkup(selected[index], activeItems); });
  const filter = $("#history-filter");
  const previous = filter.value;
  filter.innerHTML = `<option value="">Todos los artículos</option>${items.map((item) =>
    `<option value="${item.id}">${escapeHtml(item.name)} · ${escapeHtml(item.sku)}${item.location ? ` · ${escapeHtml(item.location)}` : ""}${item.archived_at ? " · archivado" : ""}</option>`
  ).join("")}`;
  filter.value = previous;
  updateExportLink();
  updateInventoryExportLink();
  $("#archive-note").hidden = !showArchived;

  if (!items.length) {
    $("#inventory-result-count").textContent = "";
    inventoryBody.innerHTML = '<tr><td colspan="9" class="empty">Aún no hay artículos. <button class="text-button" data-create-item type="button">Crear artículo</button></td></tr>';
    return;
  }
  if (!catalogItems.length) {
    $("#inventory-result-count").textContent = "0 artículos";
    inventoryBody.innerHTML = showArchived
      ? '<tr><td colspan="9" class="empty">No hay artículos archivados.</td></tr>'
      : '<tr><td colspan="9" class="empty">No hay artículos activos. <button class="text-button" data-show-archived type="button">Ver archivados</button></td></tr>';
    return;
  }
  const search = normalizeText($("#inventory-search").value.trim());
  const selectedLocationFilter = $("#inventory-location-filter").value;
  const missingLocationOnly = selectedLocationFilter === "missing";
  const locationFilter = selectedLocationFilter.startsWith("loc:") ? selectedLocationFilter.slice(4) : "";
  const differencesOnly = $("#inventory-differences-only").checked;
  const lowStockOnly = $("#inventory-low-stock-only").checked;
  const noMinimumOnly = $("#inventory-no-minimum-only").checked;
  const zeroStockOnly = $("#inventory-zero-stock-only").checked;
  const crudZeroOnly = $("#inventory-crud-zero-only").checked;
  const noMovementsOnly = $("#inventory-no-movements-only").checked;
  const visibleItems = catalogItems.filter((item) => {
    const matchesSearch = !search || normalizeText(`${item.name} ${item.sku} ${item.location || ""}`).includes(search);
    const hasDifference = item.crud_stock !== item.event_stock;
    const isLowStock = item.minimum_stock > 0 && item.event_stock < item.minimum_stock;
    const hasNoMinimum = item.minimum_stock === 0;
    const hasZeroStock = item.event_stock === 0;
    const hasCrudZero = item.crud_stock === 0;
    const hasNoMovements = !item.last_event_at;
    const hasMissingLocation = !normalizeText(item.location || "").trim();
    const matchesDifferenceDirection = !differenceDirection || (differenceDirection === "crud-more" ? item.crud_stock > item.event_stock : item.event_stock > item.crud_stock);
    return matchesSearch && (!missingLocationOnly || hasMissingLocation) && (!locationFilter || normalizeText(item.location || "").trim() === locationFilter) && (!differencesOnly || hasDifference) && matchesDifferenceDirection && (!lowStockOnly || isLowStock) && (!noMinimumOnly || hasNoMinimum) && (!zeroStockOnly || hasZeroStock) && (!crudZeroOnly || hasCrudZero) && (!noMovementsOnly || hasNoMovements);
  }).sort((a, b) => {
    const aName = normalizeText(a.name);
    const bName = normalizeText(b.name);
    const byName = aName < bName ? -1 : aName > bName ? 1 : a.id - b.id;
    if (sortMode === "sku") {
      const aSku = a.sku.replace(/[A-Z]/g, (char) => char.toLowerCase());
      const bSku = b.sku.replace(/[A-Z]/g, (char) => char.toLowerCase());
      return aSku < bSku ? -1 : aSku > bSku ? 1 : 0;
    }
    if (sortMode === "location") {
      const aLocation = normalizeText(a.location || "");
      const bLocation = normalizeText(b.location || "");
      const byLocation = aLocation < bLocation ? -1 : aLocation > bLocation ? 1 : 0;
      return Number(!aLocation) - Number(!bLocation) || byLocation || byName;
    }
    if (sortMode === "low-stock") {
      const aLow = a.minimum_stock > 0 && a.event_stock < a.minimum_stock;
      const bLow = b.minimum_stock > 0 && b.event_stock < b.minimum_stock;
      const aShortage = aLow ? a.minimum_stock - a.event_stock : 0;
      const bShortage = bLow ? b.minimum_stock - b.event_stock : 0;
      return Number(bLow) - Number(aLow) || bShortage - aShortage || a.event_stock - b.event_stock || byName;
    }
    if (sortMode === "stock-asc") return a.event_stock - b.event_stock || byName;
    if (sortMode === "stock-desc") return b.event_stock - a.event_stock || byName;
    if (sortMode === "crud-asc") return a.crud_stock - b.crud_stock || byName;
    if (sortMode === "crud-desc") return b.crud_stock - a.crud_stock || byName;
    if (sortMode === "minimum-asc") return a.minimum_stock - b.minimum_stock || byName;
    if (sortMode === "minimum-desc") return b.minimum_stock - a.minimum_stock || byName;
    if (sortMode === "crud-excess") return (b.crud_stock - b.event_stock) - (a.crud_stock - a.event_stock) || byName;
    if (sortMode === "events-excess") return (a.crud_stock - a.event_stock) - (b.crud_stock - b.event_stock) || byName;
    if (sortMode === "archived") return (b.archived_at || "").localeCompare(a.archived_at || "") || byName;
    if (sortMode === "activity") return (b.last_event_at || "").localeCompare(a.last_event_at || "") || byName;
    if (sortMode === "difference") {
      return Math.abs(b.crud_stock - b.event_stock) - Math.abs(a.crud_stock - a.event_stock) || byName;
    }
    return byName;
  });
  $("#inventory-result-count").textContent = `${visibleItems.length} de ${catalogItems.length} artículo${catalogItems.length === 1 ? "" : "s"}`;
  if (!visibleItems.length) {
    inventoryBody.innerHTML = '<tr><td colspan="9" class="empty">No hay artículos que coincidan con los filtros. <button class="text-button" data-clear-inventory-filters type="button">Limpiar filtros</button></td></tr>';
    return;
  }
  inventoryBody.innerHTML = visibleItems.map((item) => {
    const archived = Boolean(item.archived_at);
    const archivedDate = archived ? new Date(item.archived_at) : null;
    const archivedDateLabel = archivedDate?.toLocaleDateString("es-ES", {
      day: "numeric",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
    const archivedDateTime = archivedDate?.toLocaleString("es-ES", {
      dateStyle: "medium",
      timeStyle: "medium",
      timeZone: "UTC",
    });
    const lowStock = item.minimum_stock > 0 && item.event_stock < item.minimum_stock;
    const stockShortage = lowStock ? item.minimum_stock - item.event_stock : 0;
    const stockThreshold = lowStock
      ? `Faltan ${formatInteger(stockShortage)} uds. para el mínimo de ${formatInteger(item.minimum_stock)}`
      : item.minimum_stock > 0 ? `Mínimo ${formatInteger(item.minimum_stock)} uds.` : "Sin mínimo configurado";
    const lastMovement = item.last_event_at
      ? `Último movimiento: ${new Date(item.last_event_at).toLocaleString("es-ES", { dateStyle: "medium", timeStyle: "medium", timeZone: "UTC" })} UTC`
      : "Sin movimientos registrados";
    const lastMovementDateLabel = item.last_event_at
      ? new Date(item.last_event_at).toLocaleDateString("es-ES", { dateStyle: "medium", timeZone: "UTC" })
      : "Sin mov.";
    const stockTitle = `${stockThreshold} · ${lastMovement}`;
    const locationCell = archived
      ? escapeHtml(item.location || "Sin ubicación")
      : `<div class="crud-control"><input id="item-location-${item.id}" data-item-location="${item.id}" type="text" maxlength="80" value="${escapeHtml(item.location || "")}" aria-label="Ubicación de ${escapeHtml(item.name)}" aria-keyshortcuts="Escape" placeholder="Sin ubicación"></div>`;
    const crudCell = archived
      ? formatInteger(item.crud_stock)
      : `<div class="crud-control"><input id="item-crud-stock-${item.id}" data-crud-stock="${item.id}" type="number" min="0" max="9007199254740991" step="1" value="${item.crud_stock}" aria-label="Stock CRUD de ${escapeHtml(item.name)}" aria-keyshortcuts="Escape"></div>`;
    const minimumCell = archived
      ? formatInteger(item.minimum_stock)
      : `<div class="crud-control"><input id="item-minimum-stock-${item.id}" data-minimum-stock="${item.id}" type="number" min="0" max="9007199254740991" step="1" value="${item.minimum_stock}" aria-label="Stock mínimo de ${escapeHtml(item.name)}" aria-keyshortcuts="Escape"></div>`;
    const stockDescriptionId = `stock-description-${item.id}`;
    const historyAction = `<button class="history-action" data-history-item="${item.id}" type="button" aria-label="Ver historial de ${escapeHtml(item.name)}">Historial</button>`;
    const actions = archived
      ? `${historyAction}<button class="archive-action" data-toggle-archive="${item.id}" data-archived="false" aria-label="Restaurar artículo ${escapeHtml(item.name)}" type="button">Restaurar</button>`
      : `${historyAction}${lowStock ? `<button class="restock-action" data-replenish="${item.id}" title="Preparar entrada de ${formatInteger(stockShortage)} unidades" aria-label="Reponer ${formatInteger(stockShortage)} unidades de ${escapeHtml(item.name)}" type="button">＋ Reponer ${formatInteger(stockShortage)}</button>` : ""}<button class="row-action" data-move-item="${item.id}" title="Registrar movimiento" aria-label="Registrar movimiento para ${escapeHtml(item.name)}" type="button">±</button><button class="edit-item-action" data-edit-item="${item.id}" aria-label="Editar ${escapeHtml(item.name)}" type="button">Editar</button><button class="row-action" data-correct="${item.id}" title="Ajustar stock" aria-label="Ajustar stock de ${escapeHtml(item.name)}">↗</button><button class="archive-action" data-toggle-archive="${item.id}" data-archived="true" aria-label="Archivar artículo ${escapeHtml(item.name)}" type="button">Archivar</button>`;
    return `<tr class="${archived ? "archived-item-row" : ""}">
      <td class="name-cell"><span class="item-avatar">${escapeHtml(item.name.trim().charAt(0).toUpperCase())}</span><strong>${escapeHtml(item.name)}</strong>${archived ? `<small class="archived-label" title="Archivado el ${escapeHtml(archivedDateTime)} UTC">Archivado · ${escapeHtml(archivedDateLabel)}</small>` : ""}</td>
      <td><button class="sku-copy-button" type="button" data-copy-sku="${escapeHtml(item.sku)}" aria-label="Copiar código SKU ${escapeHtml(item.sku)}">${escapeHtml(item.sku)}</button></td>
      <td>${locationCell}</td>
      <td>${crudCell}</td>
      <td><span class="stock-pill ${lowStock ? "stock-low" : ""}" title="${escapeHtml(stockTitle)}">${formatInteger(item.event_stock)}<small> uds.</small></span><small class="last-event-date" aria-hidden="true">${escapeHtml(lastMovementDateLabel)}</small><span class="visually-hidden" id="${stockDescriptionId}">${escapeHtml(stockTitle)}</span></td>
      <td>${minimumCell}</td>
      <td><span class="difference-pill ${item.crud_stock === item.event_stock ? "same" : item.crud_stock > item.event_stock ? "positive" : "negative"}" title="CRUD menos eventos">${item.crud_stock > item.event_stock ? "+" : ""}${formatInteger(item.crud_stock - item.event_stock)}</span></td>
      <td><span class="version">v${item.version}</span></td>
      <td class="inventory-row-actions">${actions}</td>
    </tr>`;
  }).join("");
}

function updateExportLink() {
  const itemId = $("#history-filter").value;
  const eventType = $("#event-type-filter").value;
  const direction = $("#event-direction-filter").value;
  const searchTerm = $("#history-search").value.trim();
  const fromDate = $("#history-from").value;
  const toDate = $("#history-to").value;
  const params = new URLSearchParams();
  if (itemId) params.set("item_id", itemId);
  if (eventType) params.set("type", eventType);
  if (direction) params.set("direction", direction);
  if (searchTerm) params.set("q", searchTerm);
  if (fromDate) params.set("from", fromDate);
  if (toDate) params.set("to", toDate);
  const query = params.toString();
  $("#export-csv").href = `/api/events/export.csv${query ? `?${query}` : ""}`;
  $("#clear-history-filters").hidden = !(itemId || eventType || direction || searchTerm || fromDate || toDate);
}

function updateInventoryExportLink() {
  const searchTerm = $("#inventory-search").value.trim();
  const selectedLocation = $("#inventory-location-filter").value;
  const differenceDirection = $("#inventory-difference-direction").value;
  const differencesOnly = $("#inventory-differences-only").checked;
  const lowStockOnly = $("#inventory-low-stock-only").checked;
  const noMinimumOnly = $("#inventory-no-minimum-only").checked;
  const zeroStockOnly = $("#inventory-zero-stock-only").checked;
  const crudZeroOnly = $("#inventory-crud-zero-only").checked;
  const noMovementsOnly = $("#inventory-no-movements-only").checked;
  const archivedOnly = $("#show-archived-items").checked;
  const sortOrder = $("#inventory-sort").value;
  const params = new URLSearchParams();
  params.set("sort", sortOrder);
  if (searchTerm) params.set("q", searchTerm);
  if (selectedLocation === "missing") params.set("location_missing", "true");
  else if (selectedLocation.startsWith("loc:")) params.set("location", selectedLocation.slice(4));
  if (differenceDirection) params.set("difference_direction", differenceDirection);
  if (differencesOnly) params.set("differences_only", "true");
  if (lowStockOnly) params.set("low_stock", "true");
  if (noMinimumOnly) params.set("no_minimum", "true");
  if (zeroStockOnly) params.set("zero_stock", "true");
  if (crudZeroOnly) params.set("crud_zero", "true");
  if (noMovementsOnly) params.set("no_movements", "true");
  if (archivedOnly) params.set("archived_only", "true");
  const query = params.toString();
  $("#inventory-export-csv").href = `/api/items/export.csv${query ? `?${query}` : ""}`;
}

function updateCountSheetExportLink() {
  const activeItems = items.filter((item) => !item.archived_at);
  const search = normalizeText($("#inventory-search").value.trim());
  const selectedLocation = $("#inventory-location-filter").value;
  const missingLocationOnly = selectedLocation === "missing";
  const locationFilter = selectedLocation.startsWith("loc:") ? selectedLocation.slice(4) : "";
  const differencesOnly = $("#inventory-differences-only").checked;
  const lowStockOnly = $("#inventory-low-stock-only").checked;
  const noMinimumOnly = $("#inventory-no-minimum-only").checked;
  const zeroStockOnly = $("#inventory-zero-stock-only").checked;
  const crudZeroOnly = $("#inventory-crud-zero-only").checked;
  const differenceDirection = $("#inventory-difference-direction").value;
  const noMovementsOnly = $("#inventory-no-movements-only").checked;
  const matches = activeItems.filter((item) => {
    const matchesSearch = !search || normalizeText(`${item.name} ${item.sku} ${item.location || ""}`).includes(search);
    const normalizedLocation = normalizeText(item.location || "").trim();
    const hasDifference = item.crud_stock !== item.event_stock;
    const isLowStock = item.minimum_stock > 0 && item.event_stock < item.minimum_stock;
    const hasNoMinimum = item.minimum_stock === 0;
    const hasZeroStock = item.event_stock === 0;
    const hasCrudZero = item.crud_stock === 0;
    const hasNoMovements = !item.last_event_at;
    return matchesSearch
      && (!missingLocationOnly || !normalizedLocation)
      && (!locationFilter || normalizedLocation === locationFilter)
      && (!differencesOnly || hasDifference)
      && (!differenceDirection || (differenceDirection === "crud-more" ? item.crud_stock > item.event_stock : item.event_stock > item.crud_stock))
      && (!lowStockOnly || isLowStock)
      && (!noMinimumOnly || hasNoMinimum)
      && (!zeroStockOnly || hasZeroStock)
      && (!crudZeroOnly || hasCrudZero)
      && (!noMovementsOnly || hasNoMovements);
  });
  const params = new URLSearchParams();
  const searchTerm = $("#inventory-search").value.trim();
  if (searchTerm) params.set("q", searchTerm);
  if (missingLocationOnly) params.set("location_missing", "true");
  else if (locationFilter) params.set("location", locationFilter);
  if (differenceDirection) params.set("difference_direction", differenceDirection);
  if (differencesOnly) params.set("differences_only", "true");
  if (lowStockOnly) params.set("low_stock", "true");
  if (noMinimumOnly) params.set("no_minimum", "true");
  if (zeroStockOnly) params.set("zero_stock", "true");
  if (crudZeroOnly) params.set("crud_zero", "true");
  if (noMovementsOnly) params.set("no_movements", "true");
  const query = params.toString();
  const link = $("#count-sheet-export-csv");
  const archivedView = $("#show-archived-items").checked;
  const overLimit = matches.length > 10_000;
  link.href = `/api/items/count-sheet.csv${query ? `?${query}` : ""}`;
  link.hidden = archivedView || matches.length === 0 || overLimit;
  link.textContent = `Hoja de recuento CSV · ${formatInteger(matches.length)}`;
  link.title = `${matches.length} artículos activos que coinciden con los filtros seleccionados; máximo 10.000 por hoja`;
  const limitNote = $("#count-sheet-limit-note");
  limitNote.hidden = archivedView || !overLimit;
  limitNote.textContent = overLimit ? "La hoja supera 10.000 artículos. Ajusta la búsqueda, ubicación o filtros para dividir el recuento." : "";
}

function eventLabel(event) {
  if (event.event_type === "RECEIPT") return { label: "Entrada", sign: "+", kind: "receipt" };
  if (event.event_type === "CONSUMPTION") return { label: "Consumo", sign: "−", kind: "consumption" };
  return { label: "Ajuste", sign: event.quantity > 0 ? "+" : "−", kind: "adjustment" };
}

function eventDetailUrl(eventId) {
  const url = new URL(window.location.href);
  for (const key of [...url.searchParams.keys()]) {
    if (key.startsWith("inv_") || key.startsWith("hist_") || key === "event_detail") url.searchParams.delete(key);
  }
  url.searchParams.set("event_detail", eventId);
  url.hash = "history-heading-title";
  return url.href;
}

let eventDetailNeighbors = { newer: null, older: null };
function updateEventDetailNavigation(eventId) {
  const eventIds = [...historyList.querySelectorAll("[data-event-details]")]
    .map((button) => button.dataset.eventDetails);
  const index = eventIds.indexOf(eventId);
  const newer = $("#event-detail-newer");
  const older = $("#event-detail-older");
  if (index < 0) {
    newer.hidden = !eventDetailNeighbors.newer;
    older.hidden = !eventDetailNeighbors.older;
    newer.disabled = !eventDetailNeighbors.newer;
    older.disabled = !eventDetailNeighbors.older;
    newer.textContent = "↑ Más reciente";
    older.textContent = "↓ Más antiguo";
    return;
  }
  const canLoadOlderPage = !$("#history-more").hidden;
  newer.hidden = false;
  older.hidden = false;
  newer.disabled = index === 0;
  const atOldestLoadedEvent = index === eventIds.length - 1;
  older.disabled = index < 0 || (atOldestLoadedEvent && !canLoadOlderPage);
  older.textContent = atOldestLoadedEvent && canLoadOlderPage ? "↓ Cargar anteriores" : "↓ Más antiguo";
}

async function navigateEventDetail(offset) {
  const eventId = $("#event-detail-id").textContent;
  const eventIds = [...historyList.querySelectorAll("[data-event-details]")]
    .map((button) => button.dataset.eventDetails);
  const index = eventIds.indexOf(eventId);
  if (index < 0) {
    const neighborEventId = offset < 0 ? eventDetailNeighbors.newer : eventDetailNeighbors.older;
    if (neighborEventId) await openEventDetails(neighborEventId, { pushHistory: true });
    return;
  }
  const nextEventId = eventIds[index + offset];
  if (nextEventId) {
    await openEventDetails(nextEventId, { pushHistory: true });
    return;
  }
  if (offset !== 1 || $("#history-more").hidden) return;
  const olderButton = $("#event-detail-older");
  olderButton.disabled = true;
  olderButton.setAttribute("aria-busy", "true");
  try {
    const loadedCount = await loadHistory({ append: true });
    if (loadedCount) {
      const updatedIds = [...historyList.querySelectorAll("[data-event-details]")]
        .map((button) => button.dataset.eventDetails);
      const updatedIndex = updatedIds.indexOf(eventId);
      const olderEventId = updatedIds[updatedIndex + 1];
      if (olderEventId) await openEventDetails(olderEventId, { pushHistory: true });
    }
  } catch (error) {
    showToast(`No se pudieron cargar movimientos anteriores: ${error.message}`, true);
  } finally {
    olderButton.disabled = false;
    olderButton.removeAttribute("aria-busy");
    if (!$("#event-detail-content").hidden) {
      updateEventDetailNavigation($("#event-detail-id").textContent);
    }
  }
}

function renderEvent(event) {
  const meta = eventLabel(event);
  const date = new Date(event.occurred_at).toLocaleString("es-ES", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" });
  const eventContext = `${meta.label} de ${event.item_name} del ${date} UTC`;
  return `<article class="event-row">
    <span class="event-symbol ${meta.kind}">${meta.sign}</span>
    <div class="event-main"><strong>${meta.label} <span>${escapeHtml(event.item_name)}</span> <span class="event-version" title="Versión del artículo / formato del evento">v${event.version} · f${event.schema_version}</span></strong><small>${escapeHtml(event.sku)}${event.location ? ` · ${escapeHtml(event.location)}` : ""} · ${escapeHtml(event.reason)}</small><small class="event-balance">Saldo: ${event.stock_before} → ${event.stock_after} uds.</small><small class="event-id-row">UUID ${escapeHtml(event.event_id.slice(0, 8))}… <button class="event-id-copy" type="button" data-copy-event-id="${escapeHtml(event.event_id)}" aria-label="Copiar UUID del movimiento ${escapeHtml(eventContext)}">Copiar</button><button class="event-id-copy" type="button" data-copy-event-link="${escapeHtml(event.event_id)}" aria-label="Copiar enlace del movimiento ${escapeHtml(eventContext)}">Enlace</button><button class="event-details-link" type="button" data-event-details="${escapeHtml(event.event_id)}" aria-label="Ver detalle del movimiento ${escapeHtml(eventContext)}">Ver detalle</button></small></div>
    <time datetime="${escapeHtml(event.occurred_at)}" title="Fecha y hora en UTC">${date} UTC</time><strong class="event-quantity ${meta.kind}">${meta.sign}${Math.abs(event.quantity)} <small>uds.</small></strong>
  </article>`;
}

let eventDetailRequestId = 0;
async function openEventDetails(eventId, { pushHistory = false, updateUrl = true } = {}) {
  const dialog = $("#event-dialog");
  const restoreFocusAfterLoad = document.activeElement === $("#event-detail-newer")
    || document.activeElement === $("#event-detail-older");
  const requestId = ++eventDetailRequestId;
  $("#event-detail-loading").hidden = false;
  $("#event-detail-content").hidden = true;
  $("#event-detail-error").hidden = true;
  $("#event-detail-newer").hidden = true;
  $("#event-detail-older").hidden = true;
  if (!dialog.open) dialog.showModal();
  if (restoreFocusAfterLoad) $("#event-detail-loading").focus({ preventScroll: true });
  try {
    const { event } = await api(`/api/events/${encodeURIComponent(eventId)}`);
    if (requestId !== eventDetailRequestId) return;
    const meta = eventLabel(event);
    const date = new Date(event.occurred_at);
    $("#event-detail-title").textContent = `${meta.label} · ${event.item_name}`;
    $("#event-detail-sku").textContent = event.sku;
    $("#event-detail-location").textContent = event.location || "Sin ubicación";
    $("#event-detail-quantity").textContent = `${meta.sign}${Math.abs(event.quantity)} uds.`;
    $("#event-detail-balance").textContent = `${event.stock_before} → ${event.stock_after} uds.`;
    $("#event-detail-version").textContent = `v${event.version} · formato ${event.schema_version}`;
    $("#event-detail-date").textContent = `${date.toLocaleString("es-ES", { dateStyle: "medium", timeStyle: "medium", timeZone: "UTC" })} UTC`;
    $("#event-detail-reason").textContent = event.reason;
    $("#event-detail-target-row").hidden = event.target_stock === null;
    $("#event-detail-target").textContent = event.target_stock === null ? "" : `${event.target_stock} uds.`;
    $("#event-detail-id").textContent = event.event_id;
    $("#event-detail-loading").hidden = true;
    $("#event-detail-content").hidden = false;
    eventDetailNeighbors = { newer: event.newer_event_id, older: event.older_event_id };
    if (restoreFocusAfterLoad) $("#event-detail-title").focus({ preventScroll: true });
    if (updateUrl) {
      const currentUrl = new URL(window.location.href);
      currentUrl.searchParams.set("event_detail", event.event_id);
      if (pushHistory) {
        const currentState = window.history.state && typeof window.history.state === "object"
          ? window.history.state
          : {};
        const continuingEventStack = currentState.eventDetailStack === true
          && Number.isInteger(currentState.eventDetailDepth)
          && currentState.eventDetailDepth > 0;
        const depth = continuingEventStack ? currentState.eventDetailDepth + 1 : 1;
        window.history.pushState({
          ...currentState,
          eventDetailStack: true,
          eventDetailDepth: depth,
        }, "", currentUrl);
      } else {
        window.history.replaceState(window.history.state, "", currentUrl);
      }
    }
    updateEventDetailNavigation(event.event_id);
  } catch (error) {
    if (requestId !== eventDetailRequestId) return;
    $("#event-detail-loading").hidden = true;
    $("#event-detail-error").textContent = error.message;
    $("#event-detail-error").hidden = false;
    eventDetailNeighbors = { newer: null, older: null };
    $("#event-detail-newer").hidden = true;
    $("#event-detail-older").hidden = true;
    if (restoreFocusAfterLoad) $("#event-detail-error").focus({ preventScroll: true });
  }
}

function openEventDetailFromUrl() {
  const eventId = new URLSearchParams(window.location.search).get("event_detail");
  if (eventId && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(eventId)) {
    void openEventDetails(eventId);
  }
}

window.addEventListener("popstate", () => {
  const eventId = new URLSearchParams(window.location.search).get("event_detail");
  if (eventId && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(eventId)) {
    void openEventDetails(eventId, { updateUrl: false });
  } else if ($("#event-dialog").open) {
    $("#event-dialog").close();
  }
});

async function loadHistory({ append = false } = {}) {
  const itemId = $("#history-filter").value;
  const eventType = $("#event-type-filter").value;
  const direction = $("#event-direction-filter").value;
  const searchTerm = $("#history-search").value.trim();
  const fromDate = $("#history-from").value;
  const toDate = $("#history-to").value;
  const params = new URLSearchParams({ limit: $("#history-page-size").value });
  if (itemId) params.set("item_id", itemId);
  if (eventType) params.set("type", eventType);
  if (direction) params.set("direction", direction);
  if (searchTerm) params.set("q", searchTerm);
  if (fromDate) params.set("from", fromDate);
  if (toDate) params.set("to", toDate);
  if (append && historyCursor) params.set("before_id", historyCursor);
  const requestId = ++historyRequestId;
  historyList.setAttribute("aria-busy", "true");
  let result;
  try { result = await api(`/api/events?${params}`); }
  catch (error) {
    if (requestId !== historyRequestId) return null;
    historyList.removeAttribute("aria-busy");
    throw error;
  }
  if (requestId !== historyRequestId) return null;
  const { events, total_count: totalCount, matching_count: matchingCount, has_more: hasMore, next_before_id: nextBeforeId } = result;
  $("#event-count").textContent = totalCount;
  const hasFilters = itemId || eventType || direction || searchTerm || fromDate || toDate;
  const alreadyLoaded = append ? historyList.querySelectorAll(".event-row").length : 0;
  if (!events.length) {
    if (!append) {
      const hasActiveItems = items.some((item) => !item.archived_at);
      const emptyMessage = hasFilters
        ? "No hay movimientos que coincidan con los filtros."
        : hasActiveItems
          ? 'Todavía no hay movimientos. <button class="text-button" data-start-movement type="button">Registrar movimiento</button>'
          : items.length
            ? "No hay artículos activos para registrar movimientos. Restaura uno desde el inventario."
            : "Crea un artículo antes de registrar movimientos.";
      historyList.innerHTML = `<div class="empty">${emptyMessage}</div>`;
      $("#history-result-count").textContent = hasFilters ? "0 coincidencias" : "0 movimientos";
      $("#history-latest").hidden = true;
    }
    $("#history-more").hidden = true;
    historyList.removeAttribute("aria-busy");
    if ($("#event-dialog").open && !$("#event-detail-content").hidden) {
      updateEventDetailNavigation($("#event-detail-id").textContent);
    }
    return 0;
  }
  const markup = events.map(renderEvent).join("");
  if (append) historyList.insertAdjacentHTML("beforeend", markup);
  else historyList.innerHTML = markup;
  const loadedCount = alreadyLoaded + events.length;
  const resultLabel = hasFilters
    ? `coincidencia${matchingCount === 1 ? "" : "s"}`
    : `movimiento${matchingCount === 1 ? "" : "s"}`;
  $("#history-result-count").textContent = `Mostrando ${loadedCount} de ${matchingCount} ${resultLabel}`;
  historyCursor = nextBeforeId;
  $("#history-latest").hidden = !append;
  $("#history-more").hidden = !hasMore;
  historyList.removeAttribute("aria-busy");
  if ($("#event-dialog").open && !$("#event-detail-content").hidden) {
    updateEventDetailNavigation($("#event-detail-id").textContent);
  }
  return events.length;
}

function setDataRefreshStatus(error = null) {
  const status = $("#data-refresh-status");
  status.classList.toggle("refresh-error", Boolean(error));
  if (error) {
    status.textContent = "Error al actualizar";
    status.title = error.message || String(error);
    return;
  }
  const updatedAt = new Date();
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone || "hora local";
  status.textContent = `Actualizado ${updatedAt.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}`;
  status.title = `Última actualización: ${updatedAt.toLocaleString("es-ES")} (${timeZone})`;
}

async function refresh() {
  const requestId = ++dataRefreshRequestId;
  pendingDataRefreshes += 1;
  updateInventoryBusyState();
  $("#data-refresh-status").textContent = "Actualizando…";
  $("#data-refresh-status").classList.remove("refresh-error");
  try {
    await refreshData(requestId);
    if (requestId === dataRefreshRequestId) {
      lastSuccessfulDataRefreshAt = Date.now();
      setDataRefreshStatus();
    }
  } catch (error) {
    if (requestId === dataRefreshRequestId) setDataRefreshStatus(error);
    throw error;
  } finally {
    pendingDataRefreshes = Math.max(0, pendingDataRefreshes - 1);
    updateInventoryBusyState();
  }
}

function hasPendingOperationDraft() {
  const movementForm = $("#movement-form");
  const correctionForm = $("#correction-form");
  return Boolean(
    movementForm.elements.item_id.value || movementForm.elements.quantity.value || movementForm.elements.reason.value.trim()
    || correctionForm.elements.item_id.value || correctionForm.elements.target_stock.value || correctionForm.elements.reason.value.trim(),
  );
}

async function refreshData(requestId) {
  const [{ items: result }, projection] = await Promise.all([
    api("/api/items?include_archived=true"),
    api("/api/projection/status"),
  ]);
  if (requestId !== dataRefreshRequestId) return;
  items = result;
  itemsLoaded = true;
  const projectionCard = $("#projection-card");
  const hasInvalidSequence = projection.mismatches.some((item) => !item.version_sequence_valid);
  const hasNegativeBalance = projection.mismatches.some((item) => !item.balance_sequence_valid);
  const hasInvalidEventSemantics = projection.mismatches.some((item) => !item.event_semantics_valid);
  projectionCard.classList.toggle("projection-alert", !projection.consistent);
  $("#projection-status").textContent = projection.consistent
    ? "Al día"
    : `${projection.mismatch_count} incidencia${projection.mismatch_count === 1 ? "" : "s"}`;
  let projectionNote = `${projection.items_checked} artículo${projection.items_checked === 1 ? "" : "s"} comparado${projection.items_checked === 1 ? "" : "s"} con los eventos`;
  if (!projection.consistent) {
    projectionNote = hasInvalidSequence
      ? "el registro contiene versiones no consecutivas"
      : hasNegativeBalance
        ? "el historial produce un saldo negativo"
        : hasInvalidEventSemantics
          ? "el historial contiene movimientos incoherentes"
          : "el stock proyectado no coincide con el registro";
  }
  $("#projection-note").textContent = projectionNote;
  const warning = $("#projection-warning");
  warning.hidden = projection.consistent;
  const projectionExport = $("#projection-export-csv");
  projectionExport.hidden = projection.consistent;
  projectionExport.textContent = `Informe de auditoría CSV · ${projection.mismatch_count}`;
  projectionExport.title = `${projection.mismatch_count} incidencias de proyección con los datos completos para revisar`;
  const problemEventButton = $("#projection-problem-event");
  const firstNegativeEvent = projection.mismatches.find((item) => item.negative_balance_event)?.negative_balance_event?.event_id;
  const firstInvalidVersionEvent = projection.mismatches.find((item) => item.invalid_version_event)?.invalid_version_event?.event_id;
  const firstInvalidSemanticsEvent = projection.mismatches.find((item) => item.invalid_event_semantics)?.invalid_event_semantics?.event_id;
  const firstProblemEvent = firstNegativeEvent || firstInvalidVersionEvent || firstInvalidSemanticsEvent;
  problemEventButton.hidden = !firstProblemEvent;
  problemEventButton.dataset.eventDetails = firstProblemEvent || "";
  problemEventButton.textContent = firstNegativeEvent
    ? "Abrir movimiento con saldo negativo"
    : firstInvalidVersionEvent
      ? "Abrir movimiento con versión incorrecta"
      : "Abrir movimiento con datos incoherentes";
  problemEventButton.title = firstProblemEvent ? `UUID ${firstProblemEvent}` : "";
  $("#projection-repair").hidden = !projection.repairable;
  if (!projection.consistent) {
    const details = projection.mismatches.slice(0, 3).map((item) => {
      const sequence = item.version_sequence_valid
        ? "secuencia continua"
        : `secuencia inválida (${item.first_event_version}–${item.last_event_version}, ${item.replayed_event_count} eventos)`;
      const negativeEvent = item.negative_balance_event
        ? `, primer saldo negativo en ${item.negative_balance_event.event_id} (${item.negative_balance_event.stock_after} uds., versión ${item.negative_balance_event.version})`
        : "";
      const invalidVersionEvent = item.invalid_version_event
        ? `, versión incorrecta en ${item.invalid_version_event.event_id} (esperada ${item.invalid_version_event.expected_version}, observada ${item.invalid_version_event.actual_version})`
        : "";
      const eventIssue = {
        tipo_desconocido: "tipo desconocido",
        cantidad_no_entera: "cantidad no entera",
        cantidad_fuera_de_rango: "cantidad fuera del rango seguro",
        cantidad_no_positiva: "cantidad no positiva",
        saldo_fuera_de_rango: "saldo fuera del rango seguro",
        objetivo_no_entero: "objetivo no entero",
        objetivo_fuera_de_rango: "objetivo fuera del rango seguro",
        objetivo_no_coincide: "saldo distinto del objetivo",
      }[item.invalid_event_semantics?.reason] || "datos inválidos";
      const invalidEvent = item.invalid_event_semantics
        ? `, movimiento incoherente ${item.invalid_event_semantics.event_id} (${eventIssue})`
        : "";
      return `${item.name}: stock ${item.projected_stock ?? "sin proyección"}/${item.replayed_stock}, versión ${item.projected_version ?? "—"}/${item.replayed_version}, ${sequence}${negativeEvent}${invalidVersionEvent}${invalidEvent}`;
    });
    const remaining = projection.mismatch_count - details.length;
    const limitation = [
      hasInvalidSequence ? "El registro tiene versiones fuera de secuencia; reconstruir la proyección no corrige esos eventos." : "",
      hasNegativeBalance ? "El historial produce stock negativo en algún movimiento y no se puede reconstruir sin reparar los eventos." : "",
      hasInvalidEventSemantics ? "El historial contiene movimientos que no respetan el tipo o el stock objetivo; reconstruir la proyección no corrige esos eventos." : "",
    ].filter(Boolean).join(" ");
    const heading = projection.repairable ? "Divergencias de proyección" : "Problemas de integridad del registro";
    $("#projection-warning-text").textContent = `${heading}: ${details.join(" · ")}${remaining > 0 ? ` · y ${remaining} más` : ""}.${limitation ? ` ${limitation}` : ""}`;
  }
  renderItems();
  updateMovementPreview();
  updateCorrectionPreview();
  if (!historyViewRestored) {
    restoreHistoryView();
    restoreSharedHistoryView();
    historyViewRestored = true;
    updateExportLink();
  }
  await loadHistory();
}

async function submitForm(form, pathFor, bodyFor, successMessage) {
  const button = form.querySelector('button[type="submit"]');
  const formData = new FormData(form);
  const lockedControls = [...form.querySelectorAll("input, select, textarea, button:not([type='submit'])")];
  const previousDisabledState = lockedControls.map((control) => control.disabled);
  form.dataset.saving = "true";
  form.setAttribute("aria-busy", "true");
  button.disabled = true;
  lockedControls.forEach((control) => { control.disabled = true; });
  let focusMovementQuantityAfterUnlock = false;
  try {
    const body = bodyFor(formData);
    if (form === $("#movement-form") || form === $("#correction-form")) {
      if (!form.dataset.eventId) form.dataset.eventId = crypto.randomUUID();
      body.event_id = form.dataset.eventId;
    }
    if (form === $("#movement-form")) {
      const item = items.find((row) => row.id === Number(formData.get("item_id")));
      body.expected_version = item.version;
    }
    const editingItem = form === $("#item-form") && Boolean(form.dataset.itemId);
    if (editingItem) {
      body.expected_sku = form.dataset.expectedSku;
      body.expected_name = form.dataset.expectedName;
    }
    await api(pathFor(formData), { method: editingItem ? "PATCH" : "POST", body: JSON.stringify(body) });
    if (form === $("#item-form") && !editingItem) prepareActiveCatalogView();
    form.reset();
    delete form.dataset.eventId;
    delete form.dataset.itemId;
    delete form.dataset.expectedSku;
    delete form.dataset.expectedName;
    updateCharacterCounts();
    if (form === $("#movement-form")) updateMovementPreview();
    if (form === $("#correction-form")) updateCorrectionPreview();
    if (form === $("#item-form")) $("#item-dialog").close();
    try {
      await refresh();
      showToast(typeof successMessage === "function" ? successMessage(editingItem) : successMessage);
    } catch {
      showToast("Se guardó, pero no se pudo actualizar la vista. Recarga la página.", true);
    }
  } catch (error) {
    if (form === $("#movement-form") && error.message.includes("stock cambió")) {
      try {
        await refresh();
        focusMovementQuantityAfterUnlock = true;
        showToast("Stock actualizado. Revisa el saldo previsto y vuelve a guardar.");
      } catch {
        showToast(error.message, true);
      }
    } else if (form === $("#item-form") && form.dataset.itemId && error.status === 409 && error.message.includes("otra sesión")) {
      let latestItem = null;
      try {
        await refresh();
        latestItem = items.find((item) => item.id === Number(form.dataset.itemId) && !item.archived_at);
      } catch {
        // Keep the draft available even if refreshing the catalog also fails.
      }
      $("#item-conflict-note").textContent = latestItem
        ? "El artículo cambió desde que abriste el editor. Tu borrador se conserva; puedes cargar la versión actual y volver a revisar."
        : "El artículo cambió o dejó de estar activo. Tu borrador se conserva, pero no se pudo cargar su versión actual.";
      $("#item-conflict-note").hidden = false;
      $("#reload-item-latest").hidden = !latestItem;
      showToast(error.message, true);
    } else {
      showToast(error.message, true);
    }
  } finally {
    delete form.dataset.saving;
    form.removeAttribute("aria-busy");
    lockedControls.forEach((control, index) => { control.disabled = previousDisabledState[index]; });
    button.disabled = form.dataset.previewInvalid === "true";
    if (focusMovementQuantityAfterUnlock) form.elements.quantity.focus();
  }
}

$("#movement-form").addEventListener("submit", (event) => {
  event.preventDefault();
  submitForm(event.currentTarget,
    (form) => `/api/items/${form.get("item_id")}/movements`,
    (form) => ({ type: form.get("type"), quantity: Number(form.get("quantity")), reason: form.get("reason") }),
    "Movimiento guardado en el historial");
});

$("#correction-form").addEventListener("submit", (event) => {
  event.preventDefault();
  submitForm(event.currentTarget,
    (form) => `/api/items/${form.get("item_id")}/corrections`,
    (form) => ({ target_stock: Number(form.get("target_stock")), reason: form.get("reason") }),
    "Ajuste registrado; el historial se conserva");
});

for (const form of [$("#movement-form"), $("#correction-form")]) {
  form.addEventListener("input", () => {
    delete form.dataset.eventId;
    if (form.elements.reason) updateCharacterCounts();
    if (form === $("#movement-form")) updateMovementPreview();
    else updateCorrectionPreview();
  });
  form.addEventListener("change", () => {
    delete form.dataset.eventId;
    if (form.elements.reason) updateCharacterCounts();
    if (form === $("#movement-form")) updateMovementPreview();
    else updateCorrectionPreview();
  });
}
$("#item-form").addEventListener("input", updateCharacterCounts);

document.querySelectorAll("[data-clear-form]").forEach((button) => {
  button.addEventListener("click", () => {
    const form = button.closest("form");
    if (!form || form.dataset.saving) return;
    form.reset();
    delete form.dataset.eventId;
    updateCharacterCounts();
    if (form === $("#movement-form")) updateMovementPreview();
    else updateCorrectionPreview();
    form.elements.item_id.focus();
    showToast("Formulario vaciado");
  });
});

function itemFormHasDraft() {
  if (!$("#item-dialog").open) return false;
  const form = $("#item-form");
  const item = items.find((row) => row.id === Number(form.dataset.itemId));
  return form.dataset.itemId
    ? Boolean(item && (form.elements.sku.value !== item.sku || form.elements.name.value !== item.name))
    : Boolean(form.elements.sku.value.trim() || form.elements.name.value.trim() || form.elements.location.value.trim() || form.elements.minimum_stock.value !== "0");
}

function requestItemDialogClose() {
  if ($("#item-form").dataset.saving) {
    showToast("El artículo se está guardando; espera a que termine.", true);
    return;
  }
  if (itemFormHasDraft() && !window.confirm("¿Descartar los cambios sin guardar de este artículo?")) return;
  $("#item-dialog").close();
}

$("#item-dialog").addEventListener("cancel", (event) => {
  if (!itemFormHasDraft()) return;
  event.preventDefault();
  requestItemDialogClose();
});

window.addEventListener("beforeunload", (event) => {
  const hasChangedNumber = (value, original) =>
    value.trim() === "" || !Number.isSafeInteger(Number(value)) || Number(value) !== original;
  const hasInventoryDraft = [...inventoryBody.querySelectorAll("input[data-item-location], input[data-crud-stock], input[data-minimum-stock]")].some((input) => {
    const itemId = Number(input.dataset.itemLocation ?? input.dataset.crudStock ?? input.dataset.minimumStock);
    const item = items.find((row) => row.id === itemId);
    if (!item) return false;
    if (input.dataset.itemLocation !== undefined) return input.value.trim() !== (item.location || "");
    if (input.dataset.crudStock !== undefined) return hasChangedNumber(input.value, item.crud_stock);
    return hasChangedNumber(input.value, item.minimum_stock);
  });
  const hasItemDraft = itemFormHasDraft();
  if (!hasPendingOperationDraft() && !hasInventoryDraft && !hasItemDraft && !countSheetImportActive) return;
  event.preventDefault();
  event.returnValue = "";
});

$("#item-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const formElement = event.currentTarget;
  const editingItem = Boolean(formElement.dataset.itemId);
  submitForm(formElement,
    () => editingItem ? `/api/items/${formElement.dataset.itemId}/details` : "/api/items",
    (form) => editingItem
      ? ({ sku: form.get("sku"), name: form.get("name") })
      : ({ sku: form.get("sku"), name: form.get("name"), location: form.get("location"), minimum_stock: Number(form.get("minimum_stock")) }),
    (wasEditing) => wasEditing ? "Artículo actualizado; el historial conserva sus etiquetas" : "Artículo creado");
});

function openImportPreview(preview, fileName) {
  const crudStockTotal = BigInt(preview.crud_stock_total).toLocaleString("es-ES");
  const eventStockTotal = BigInt(preview.event_stock_total).toLocaleString("es-ES");
  const previewIgnored = Array.isArray(preview.ignored_columns) ? preview.ignored_columns : [];
  const rows = Array.isArray(preview.sample) ? preview.sample : [];
  $("#import-preview-summary").textContent =
    `${fileName}: ${preview.items_previewed} artículos · ${preview.opening_stock_items} eventos iniciales · ` +
    `CRUD ${crudStockTotal} uds. · Eventos ${eventStockTotal} uds.`;
  const ignored = $("#import-preview-ignored");
  ignored.hidden = previewIgnored.length === 0;
  ignored.textContent = previewIgnored.length
    ? `Se ignorarán estas columnas: ${previewIgnored.join(", ")}.`
    : "";
  const sampleHint = rows.length < preview.items_previewed
    ? `Muestra de ${rows.length} de ${preview.items_previewed} filas. Todas las filas se validarán al importar.`
    : `Muestra de las ${rows.length} filas. Todas se validarán al importar.`;
  $("#import-preview-hint").textContent = `${sampleHint} Cada stock_eventos positivo se registrará como una entrada de apertura en el historial; los ceros no generan eventos.`;
  $("#import-preview-rows").innerHTML = rows.map((row) =>
    `<tr><td>${escapeHtml(row.sku)}</td><td>${escapeHtml(row.name)}</td><td>${escapeHtml(row.location || "")}</td><td>${row.stock_crud}</td><td>${row.stock_eventos}</td><td>${row.stock_minimo}</td></tr>`
  ).join("");
  return new Promise((resolve) => {
    resolveImportPreview = resolve;
    $("#import-preview-dialog").showModal();
    $("#cancel-import-preview").focus();
  });
}

function finishImportPreview(confirmed) {
  const resolve = resolveImportPreview;
  resolveImportPreview = null;
  if ($("#import-preview-dialog").open) $("#import-preview-dialog").close();
  resolve?.(confirmed);
}

function openCountSheetPreview(preview, fileName) {
  const absoluteUnits = BigInt(preview.absolute_adjustment_units).toLocaleString("es-ES");
  const restockUnits = BigInt(preview.units_to_restock_after).toLocaleString("es-ES");
  const rows = Array.isArray(preview.sample) ? preview.sample : [];
  $("#count-sheet-preview-summary").textContent =
    `${fileName}: ${preview.counts_submitted} recuentos · ${preview.adjustments_to_create} ajustes nuevos · ` +
    `${preview.no_change} sin diferencia · ${preview.already_applied} ya registrados · ${preview.skipped_blank_counts} sin rellenar · ` +
    `${absoluteUnits} uds. de ajuste · ${preview.low_stock_after_count} bajo mínimo tras recuentos nuevos · ${restockUnits} uds. por reponer`;
  $("#count-sheet-preview-hint").textContent = rows.length < preview.counts_submitted
    ? `Muestra de ${rows.length} recuentos. ${preview.adjustments_to_create ? "Los ajustes se registrarán en una sola transacción; si cambió el stock desde la descarga, se cancelará el lote completo." : "No hay ajustes nuevos para registrar."}`
    : preview.adjustments_to_create
      ? "Los ajustes se registrarán en una sola transacción; si cambió el stock desde la descarga, se cancelará el lote completo."
      : "No hay ajustes nuevos para registrar.";
  $("#count-sheet-preview-rows").innerHTML = rows.map((row) => {
    const difference = Number(row.difference);
    const minimumStatus = row.minimum_stock === 0
      ? "Sin mínimo"
      : row.low_stock_after
        ? `<span class="stock-pill stock-low">Bajo mínimo · faltan ${formatInteger(row.units_to_restock)}</span>`
        : '<span class="difference-pill same">Mínimo cubierto</span>';
    return `<tr><td>${escapeHtml(row.location || "Sin ubicación")}</td><td>${escapeHtml(row.sku)}</td><td>${escapeHtml(row.name)}</td><td>${formatInteger(row.current_stock)}</td><td>${formatInteger(row.minimum_stock)}</td><td>${formatInteger(row.target_stock)}</td><td>${difference > 0 ? "+" : ""}${formatInteger(difference)}</td><td>${minimumStatus}</td><td>${escapeHtml(row.reason)}</td></tr>`;
  }).join("");
  $("#confirm-count-sheet-import").disabled = preview.adjustments_to_create === 0;
  $("#confirm-count-sheet-import").textContent = preview.adjustments_to_create ? "Registrar ajustes" : "Sin ajustes nuevos";
  return new Promise((resolve) => {
    resolveCountSheetPreview = resolve;
    $("#count-sheet-preview-dialog").showModal();
    $("#cancel-count-sheet-preview").focus();
  });
}

function finishCountSheetPreview(confirmed) {
  const resolve = resolveCountSheetPreview;
  resolveCountSheetPreview = null;
  if ($("#count-sheet-preview-dialog").open) $("#count-sheet-preview-dialog").close();
  resolve?.(confirmed);
}

function openMinimumStockPreview(preview, fileName) {
  const rows = Array.isArray(preview.sample) ? preview.sample : [];
  $("#minimum-stock-preview-summary").textContent =
    `${fileName}: ${preview.items_submitted} filas · ${preview.changes_to_apply} mínimos por actualizar · ${preview.no_change} sin cambios · ${preview.skipped_blank_minimums} filas vacías omitidas`;
  $("#minimum-stock-preview-hint").textContent = rows.length < preview.items_submitted
    ? `Muestra de ${rows.length} filas. La actualización será atómica; si cambió el artículo, el código, la ubicación o el mínimo desde la descarga, se rechazará el lote completo.`
    : "La actualización será atómica; si cambió el artículo, el código, la ubicación o el mínimo desde la descarga, se rechazará el lote completo.";
  $("#minimum-stock-preview-rows").innerHTML = rows.map((row) =>
    `<tr><td>${escapeHtml(row.location || "Sin ubicación")}</td><td>${escapeHtml(row.sku)}</td><td>${escapeHtml(row.name)}</td><td>${formatInteger(row.current_minimum)}</td><td>${formatInteger(row.target_minimum)}</td><td>${row.changed ? "Actualizar" : "Sin cambios"}</td></tr>`
  ).join("");
  $("#confirm-minimum-stock-import").disabled = preview.changes_to_apply === 0;
  $("#confirm-minimum-stock-import").textContent = preview.changes_to_apply ? "Actualizar mínimos" : "Sin cambios";
  return new Promise((resolve) => {
    resolveMinimumStockPreview = resolve;
    $("#minimum-stock-preview-dialog").showModal();
    $("#cancel-minimum-stock-preview").focus();
  });
}

function finishMinimumStockPreview(confirmed) {
  const resolve = resolveMinimumStockPreview;
  resolveMinimumStockPreview = null;
  if ($("#minimum-stock-preview-dialog").open) $("#minimum-stock-preview-dialog").close();
  resolve?.(confirmed);
}

function openLocationSheetPreview(preview, fileName) {
  const rows = Array.isArray(preview.sample) ? preview.sample : [];
  $("#location-sheet-preview-summary").textContent =
    `${fileName}: ${preview.items_submitted} filas · ${preview.changes_to_apply} ubicaciones por actualizar · ${preview.no_change} sin cambios · ${preview.skipped_blank_locations} filas vacías omitidas`;
  $("#location-sheet-preview-hint").textContent = rows.length < preview.items_submitted
    ? `Muestra de ${rows.length} filas. La actualización será atómica; si cambió el artículo, el código o la ubicación desde la descarga, se rechazará el lote completo.`
    : "La actualización será atómica; si cambió el artículo, el código o la ubicación desde la descarga, se rechazará el lote completo.";
  $("#location-sheet-preview-rows").innerHTML = rows.map((row) =>
    `<tr><td>${escapeHtml(row.sku)}</td><td>${escapeHtml(row.name)}</td><td>${escapeHtml(row.current_location || "Sin ubicación")}</td><td>${escapeHtml(row.target_location || "Sin ubicación")}</td><td>${row.changed ? "Actualizar" : "Sin cambios"}</td></tr>`
  ).join("");
  $("#confirm-location-sheet-import").disabled = preview.changes_to_apply === 0;
  $("#confirm-location-sheet-import").textContent = preview.changes_to_apply ? "Actualizar ubicaciones" : "Sin cambios";
  return new Promise((resolve) => {
    resolveLocationSheetPreview = resolve;
    $("#location-sheet-preview-dialog").showModal();
    $("#cancel-location-sheet-preview").focus();
  });
}

function finishLocationSheetPreview(confirmed) {
  const resolve = resolveLocationSheetPreview;
  resolveLocationSheetPreview = null;
  if ($("#location-sheet-preview-dialog").open) $("#location-sheet-preview-dialog").close();
  resolve?.(confirmed);
}

function openCrudStockSheetPreview(preview, fileName) {
  const rows = Array.isArray(preview.sample) ? preview.sample : [];
  $("#crud-stock-sheet-preview-summary").textContent =
    `${fileName}: ${preview.items_submitted} filas · ${preview.changes_to_apply} stocks CRUD por actualizar · ${preview.no_change} sin cambios · ${preview.skipped_blank_stocks} filas vacías omitidas`;
  $("#crud-stock-sheet-preview-hint").textContent = rows.length < preview.items_submitted
    ? `Muestra de ${rows.length} filas. La actualización será atómica; no crea ni modifica movimientos del historial. Si cambió el stock CRUD, código o ubicación desde la descarga, se rechazará el lote completo.`
    : "La actualización será atómica y no crea ni modifica movimientos del historial; se rechazará si cambió el stock CRUD, código o ubicación desde la descarga.";
  $("#crud-stock-sheet-preview-rows").innerHTML = rows.map((row) =>
    `<tr><td>${escapeHtml(row.location || "Sin ubicación")}</td><td>${escapeHtml(row.sku)}</td><td>${escapeHtml(row.name)}</td><td>${formatInteger(row.current_stock)}</td><td>${formatInteger(row.target_stock)}</td><td>${row.changed ? "Actualizar" : "Sin cambios"}</td></tr>`
  ).join("");
  $("#confirm-crud-stock-sheet-import").disabled = preview.changes_to_apply === 0;
  $("#confirm-crud-stock-sheet-import").textContent = preview.changes_to_apply ? "Actualizar stock CRUD" : "Sin cambios";
  return new Promise((resolve) => {
    resolveCrudStockSheetPreview = resolve;
    $("#crud-stock-sheet-preview-dialog").showModal();
    $("#cancel-crud-stock-sheet-preview").focus();
  });
}

function finishCrudStockSheetPreview(confirmed) {
  const resolve = resolveCrudStockSheetPreview;
  resolveCrudStockSheetPreview = null;
  if ($("#crud-stock-sheet-preview-dialog").open) $("#crud-stock-sheet-preview-dialog").close();
  resolve?.(confirmed);
}

$("#import-preview-dialog").addEventListener("close", () => {
  const resolve = resolveImportPreview;
  resolveImportPreview = null;
  resolve?.(false);
});
$("#close-import-preview").addEventListener("click", () => finishImportPreview(false));
$("#cancel-import-preview").addEventListener("click", () => finishImportPreview(false));
$("#confirm-import-preview").addEventListener("click", () => finishImportPreview(true));
$("#count-sheet-preview-dialog").addEventListener("close", () => {
  const resolve = resolveCountSheetPreview;
  resolveCountSheetPreview = null;
  resolve?.(false);
});
$("#close-count-sheet-preview").addEventListener("click", () => finishCountSheetPreview(false));
$("#cancel-count-sheet-preview").addEventListener("click", () => finishCountSheetPreview(false));
$("#confirm-count-sheet-import").addEventListener("click", () => finishCountSheetPreview(true));
$("#minimum-stock-preview-dialog").addEventListener("close", () => {
  const resolve = resolveMinimumStockPreview;
  resolveMinimumStockPreview = null;
  resolve?.(false);
});
$("#close-minimum-stock-preview").addEventListener("click", () => finishMinimumStockPreview(false));
$("#cancel-minimum-stock-preview").addEventListener("click", () => finishMinimumStockPreview(false));
$("#confirm-minimum-stock-import").addEventListener("click", () => finishMinimumStockPreview(true));
$("#location-sheet-preview-dialog").addEventListener("close", () => {
  const resolve = resolveLocationSheetPreview;
  resolveLocationSheetPreview = null;
  resolve?.(false);
});
$("#close-location-sheet-preview").addEventListener("click", () => finishLocationSheetPreview(false));
$("#cancel-location-sheet-preview").addEventListener("click", () => finishLocationSheetPreview(false));
$("#confirm-location-sheet-import").addEventListener("click", () => finishLocationSheetPreview(true));
$("#crud-stock-sheet-preview-dialog").addEventListener("close", () => {
  const resolve = resolveCrudStockSheetPreview;
  resolveCrudStockSheetPreview = null;
  resolve?.(false);
});
$("#close-crud-stock-sheet-preview").addEventListener("click", () => finishCrudStockSheetPreview(false));
$("#cancel-crud-stock-sheet-preview").addEventListener("click", () => finishCrudStockSheetPreview(false));
$("#confirm-crud-stock-sheet-import").addEventListener("click", () => finishCrudStockSheetPreview(true));

$("#import-items-csv").addEventListener("change", async (event) => {
  const input = event.currentTarget;
  const status = $("#import-status");
  const file = input.files?.[0];
  if (!file) return;
  if (file.size > 1_000_000) {
    status.textContent = "No se pudo importar: el CSV supera 1 MB.";
    showToast("El CSV no puede superar 1 MB", true);
    input.value = "";
    return;
  }
  input.disabled = true;
  status.textContent = "Leyendo y validando CSV…";
  try {
    const csvContent = await readCsvUtf8(file);
    const preview = await api("/api/items/import.csv/preview", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: csvContent,
    });
    status.textContent = "CSV validado. Revisa la vista previa.";
    const confirmed = await openImportPreview(preview, file.name);
    if (!confirmed) {
      status.textContent = "Importación cancelada.";
      return;
    }
    status.textContent = "Importando artículos…";
    const result = await api("/api/items/import.csv", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: csvContent,
    });
    const ignored = result.ignored_columns || [];
    const ignoredMessage = ignored.length
      ? ` · Columnas ignoradas: ${ignored.slice(0, 3).map((name) => name.slice(0, 32)).join(", ")}${ignored.length > 3 ? ` y ${ignored.length - 3} más` : ""}`
      : "";
    prepareActiveCatalogView();
    try {
      await refresh();
      const message = `${result.items_created} artículos importados; ${result.events_created} stocks iniciales registrados${ignoredMessage}`;
      status.textContent = message;
      showToast(message);
    } catch {
      const message = `${result.items_created} artículos importados, pero no se pudo actualizar la vista. Recarga la página.${ignoredMessage}`;
      status.textContent = message;
      showToast(message, true);
    }
  } catch (error) {
    status.textContent = `No se pudo importar el CSV: ${error.message}`;
    showToast(error.message, true);
  } finally {
    input.disabled = false;
    input.value = "";
    input.focus({ preventScroll: true });
  }
});

$("#count-sheet-import").addEventListener("change", async (event) => {
  const input = event.currentTarget;
  const status = $("#count-sheet-status");
  const file = input.files?.[0];
  if (!file) return;
  if (file.size > 10_000_000) {
    status.textContent = "No se pudo importar: la hoja supera 10 MB.";
    showToast("La hoja de recuento no puede superar 10 MB", true);
    input.value = "";
    return;
  }
  input.disabled = true;
  status.textContent = "Validando recuentos físicos…";
  let importRequestStarted = false;
  try {
    const csvContent = await readCsvUtf8(file);
    const preview = await api("/api/items/count-sheet/preview", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: csvContent,
    });
    const confirmed = await openCountSheetPreview(preview, file.name);
    if (!confirmed) {
      status.textContent = "Registro de recuento cancelado.";
      return;
    }
    status.textContent = "Registrando ajustes físicos…";
    importRequestStarted = true;
    countSheetImportActive = true;
    let result;
    try {
      result = await api("/api/items/count-sheet/import", {
        method: "POST",
        headers: { "Content-Type": "text/csv; charset=utf-8" },
        body: csvContent,
      });
    } finally {
      countSheetImportActive = false;
    }
    const adjustmentUnits = BigInt(result.absolute_adjustment_units).toLocaleString("es-ES");
    const restockUnits = BigInt(result.units_to_restock_after).toLocaleString("es-ES");
    const message = `${result.adjustments_created} ajustes registrados · ${adjustmentUnits} uds. ajustadas · ${result.low_stock_after_count} bajo mínimo tras recuentos nuevos · ${restockUnits} uds. por reponer; ${result.no_change} sin diferencia; ${result.already_applied} ya registrados; ${result.skipped_blank_counts} sin rellenar`;
    try {
      await refresh();
      status.textContent = message;
      showToast(message);
    } catch {
      const refreshError = `${message}, pero no se pudo actualizar la vista. Recarga la página.`;
      status.textContent = refreshError;
      showToast(refreshError, true);
    }
  } catch (error) {
    let message;
    if (importRequestStarted && (!Number.isInteger(error.status) || error.status < 400)) {
      message = "No se pudo confirmar la respuesta del servidor. Puedes volver a importar la misma hoja: los ajustes ya guardados se reconocerán y no se duplicarán.";
    } else if (error instanceof TypeError) {
      message = "No se pudo comunicar con el servidor para validar la hoja. Comprueba la conexión e inténtalo de nuevo.";
    } else {
      message = `No se pudo registrar el recuento: ${error.message}`;
    }
    status.textContent = message;
    showToast(message, true);
  } finally {
    input.disabled = false;
    input.value = "";
    input.focus({ preventScroll: true });
  }
});

$("#minimum-stock-import").addEventListener("change", async (event) => {
  const input = event.currentTarget;
  const status = $("#minimum-stock-sheet-status");
  const file = input.files?.[0];
  if (!file) return;
  if (file.size > 10_000_000) {
    status.textContent = "No se pudo importar: la hoja supera 10 MB.";
    showToast("La hoja de mínimos no puede superar 10 MB", true);
    input.value = "";
    return;
  }
  input.disabled = true;
  status.textContent = "Validando mínimos…";
  try {
    const csvContent = await readCsvUtf8(file);
    const preview = await api("/api/items/minimum-stock/preview", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: csvContent,
    });
    const confirmed = await openMinimumStockPreview(preview, file.name);
    if (!confirmed) {
      status.textContent = "Actualización de mínimos cancelada.";
      return;
    }
    status.textContent = "Actualizando mínimos…";
    const result = await api("/api/items/minimum-stock/import", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: csvContent,
    });
    const message = `${result.minimums_updated} mínimos actualizados · ${result.no_change} sin cambios · ${result.skipped_blank_minimums} filas vacías omitidas`;
    try {
      await refresh();
      status.textContent = message;
      showToast(message);
    } catch {
      const refreshError = `${message}, pero no se pudo actualizar la vista. Recarga la página.`;
      status.textContent = refreshError;
      showToast(refreshError, true);
    }
  } catch (error) {
    const message = error instanceof TypeError
      ? "No se pudo comunicar con el servidor para validar la hoja. Comprueba la conexión e inténtalo de nuevo."
      : `No se pudieron actualizar los mínimos: ${error.message}`;
    status.textContent = message;
    showToast(message, true);
  } finally {
    input.disabled = false;
    input.value = "";
    input.focus({ preventScroll: true });
  }
});

$("#location-sheet-import").addEventListener("change", async (event) => {
  const input = event.currentTarget;
  const status = $("#location-sheet-status");
  const file = input.files?.[0];
  if (!file) return;
  if (file.size > 10_000_000) {
    status.textContent = "No se pudo importar: la hoja supera 10 MB.";
    showToast("La hoja de ubicaciones no puede superar 10 MB", true);
    input.value = "";
    return;
  }
  input.disabled = true;
  status.textContent = "Validando ubicaciones…";
  try {
    const csvContent = await readCsvUtf8(file);
    const preview = await api("/api/items/location-sheet/preview", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: csvContent,
    });
    const confirmed = await openLocationSheetPreview(preview, file.name);
    if (!confirmed) {
      status.textContent = "Actualización de ubicaciones cancelada.";
      return;
    }
    status.textContent = "Actualizando ubicaciones…";
    const result = await api("/api/items/location-sheet/import", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: csvContent,
    });
    const message = `${result.locations_updated} ubicaciones actualizadas · ${result.no_change} sin cambios · ${result.skipped_blank_locations} filas vacías omitidas`;
    try {
      await refresh();
      status.textContent = message;
      showToast(message);
    } catch {
      const refreshError = `${message}, pero no se pudo actualizar la vista. Recarga la página.`;
      status.textContent = refreshError;
      showToast(refreshError, true);
    }
  } catch (error) {
    const message = error instanceof TypeError
      ? "No se pudo comunicar con el servidor para validar la hoja. Comprueba la conexión e inténtalo de nuevo."
      : `No se pudieron actualizar las ubicaciones: ${error.message}`;
    status.textContent = message;
    showToast(message, true);
  } finally {
    input.disabled = false;
    input.value = "";
    input.focus({ preventScroll: true });
  }
});

$("#crud-stock-sheet-import").addEventListener("change", async (event) => {
  const input = event.currentTarget;
  const status = $("#crud-stock-sheet-status");
  const file = input.files?.[0];
  if (!file) return;
  if (file.size > 10_000_000) {
    status.textContent = "No se pudo importar: la hoja supera 10 MB.";
    showToast("La hoja de stock CRUD no puede superar 10 MB", true);
    input.value = "";
    return;
  }
  input.disabled = true;
  status.textContent = "Validando stocks CRUD…";
  try {
    const csvContent = await readCsvUtf8(file);
    const preview = await api("/api/items/crud-stock/preview", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: csvContent,
    });
    const confirmed = await openCrudStockSheetPreview(preview, file.name);
    if (!confirmed) {
      status.textContent = "Actualización de stock CRUD cancelada.";
      return;
    }
    status.textContent = "Actualizando stock CRUD…";
    const result = await api("/api/items/crud-stock/import", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: csvContent,
    });
    const message = `${result.stocks_updated} stocks CRUD actualizados · ${result.no_change} sin cambios · ${result.skipped_blank_stocks} filas vacías omitidas`;
    try {
      await refresh();
      status.textContent = message;
      showToast(message);
    } catch {
      const refreshError = `${message}, pero no se pudo actualizar la vista. Recarga la página.`;
      status.textContent = refreshError;
      showToast(refreshError, true);
    }
  } catch (error) {
    const message = error instanceof TypeError
      ? "No se pudo comunicar con el servidor para validar la hoja. Comprueba la conexión e inténtalo de nuevo."
      : `No se pudo actualizar el stock CRUD: ${error.message}`;
    status.textContent = message;
    showToast(message, true);
  } finally {
    input.disabled = false;
    input.value = "";
    input.focus({ preventScroll: true });
  }
});

inventoryBody.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const input = event.target.closest("[data-item-location], [data-crud-stock], [data-minimum-stock]");
  if (!input) return;
  const itemId = Number(input.dataset.itemLocation ?? input.dataset.crudStock ?? input.dataset.minimumStock);
  const item = items.find((row) => row.id === itemId);
  if (!item) return;
  const savedValue = input.dataset.itemLocation !== undefined
    ? item.location || ""
    : input.dataset.crudStock !== undefined
      ? item.crud_stock
      : item.minimum_stock;
  if (input.value === String(savedValue)) return;
  event.preventDefault();
  input.value = String(savedValue);
  input.blur();
  showToast("Cambios descartados");
});

inventoryBody.addEventListener("change", async (event) => {
  const locationInput = event.target.closest("[data-item-location]");
  if (locationInput) {
    const item = items.find((row) => row.id === Number(locationInput.dataset.itemLocation));
    const location = locationInput.value.trim();
    if (location.length > 80) {
      locationInput.value = item.location || "";
      showToast("La ubicación debe tener 80 caracteres como máximo", true);
      return;
    }
    if (location === (item.location || "")) return;
    locationInput.disabled = true;
    trackInventoryUpdate(true);
    try {
      await api(`/api/items/${item.id}/location`, {
        method: "PATCH",
        body: JSON.stringify({ location, expected_location: item.location || "" }),
      });
      await refresh();
      showToast("Ubicación actualizada");
    } catch (error) {
      if (!await showInlineInventoryConflict(error, item.id, "location", location)) {
        showToast(error.message, true);
        await refresh().catch(() => {});
      }
    } finally {
      if (locationInput.isConnected) locationInput.disabled = false;
      trackInventoryUpdate(false);
    }
    return;
  }
  const minimumInput = event.target.closest("[data-minimum-stock]");
  if (minimumInput) {
    const item = items.find((row) => row.id === Number(minimumInput.dataset.minimumStock));
    const minimumStock = Number(minimumInput.value);
    if (minimumInput.value.trim() === "" || !Number.isSafeInteger(minimumStock) || minimumStock < 0) {
      minimumInput.value = item.minimum_stock;
      showToast(`El stock mínimo debe ser un entero entre 0 y ${Number.MAX_SAFE_INTEGER}`, true);
      return;
    }
    if (minimumStock === item.minimum_stock) return;
    minimumInput.disabled = true;
    trackInventoryUpdate(true);
    try {
      await api(`/api/items/${item.id}/minimum-stock`, {
        method: "PATCH",
        body: JSON.stringify({ minimum_stock: minimumStock, expected_minimum_stock: item.minimum_stock }),
      });
      await refresh();
      showToast("Stock mínimo actualizado");
    } catch (error) {
      if (!await showInlineInventoryConflict(error, item.id, "minimum_stock", minimumStock)) {
        showToast(error.message, true);
        await refresh().catch(() => {});
      }
    } finally {
      if (minimumInput.isConnected) minimumInput.disabled = false;
      trackInventoryUpdate(false);
    }
    return;
  }
  const input = event.target.closest("[data-crud-stock]");
  if (!input) return;
  const item = items.find((row) => row.id === Number(input.dataset.crudStock));
  const stock = Number(input.value);
  if (input.value.trim() === "" || !Number.isSafeInteger(stock) || stock < 0) {
    input.value = item.crud_stock;
    showToast(`El stock CRUD debe ser un entero entre 0 y ${Number.MAX_SAFE_INTEGER}`, true);
    return;
  }
  if (stock === item.crud_stock) return;
  input.disabled = true;
  trackInventoryUpdate(true);
  try {
    await api(`/api/crud/items/${item.id}/stock`, {
      method: "PATCH",
      body: JSON.stringify({ stock, expected_stock: item.crud_stock }),
    });
    try {
      await refresh();
      showToast("Stock CRUD sobrescrito");
    } catch {
      showToast("Se guardó el stock, pero no se pudo actualizar la vista. Recarga la página.", true);
    }
  } catch (error) {
    if (!await showInlineInventoryConflict(error, item.id, "crud_stock", stock)) {
      showToast(error.message, true);
      await refresh().catch(() => {});
    }
  } finally {
    if (input.isConnected) input.disabled = false;
    trackInventoryUpdate(false);
  }
});

$("#inventory-conflict-reapply").addEventListener("click", async (event) => {
  const pending = pendingInlineConflict;
  if (!pending) return;
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await refresh();
  } catch (error) {
    $("#inventory-conflict-message").textContent = "No se pudo actualizar el catálogo. Vuelve a intentarlo para revisar el valor vigente.";
    showToast(error.message, true);
    button.disabled = false;
    return;
  }
  button.disabled = false;
  if (pendingInlineConflict !== pending) return;
  const item = items.find((row) => row.id === pending.itemId && !row.archived_at);
  if (!item) {
    $("#inventory-conflict-reapply").hidden = true;
    $("#inventory-conflict-message").textContent = "El artículo ya no está activo. Actualiza la vista antes de continuar.";
    return;
  }
  const currentValue = item[pending.field];
  const labels = { location: "ubicación", minimum_stock: "stock mínimo", crud_stock: "stock CRUD" };
  const display = (value) => pending.field === "location" ? value || "sin ubicación" : formatInteger(value);
  $("#inventory-conflict-message").textContent = `${item.name}: ${labels[pending.field]} ahora es ${display(currentValue)}; tu cambio era ${display(pending.value)}.`;
  $("#inventory-conflict-reapply").textContent = "Revisar y reaplicar";
  if (currentValue === pending.value) {
    pendingInlineConflict = null;
    $("#inventory-conflict-panel").hidden = true;
    showToast("El artículo ya tiene ese valor");
    return;
  }
  if (!window.confirm(`El valor actual de ${labels[pending.field]} es ${display(currentValue)}. ¿Reaplicar ${display(pending.value)}?`)) return;

  button.disabled = true;
  trackInventoryUpdate(true);
  let path;
  let body;
  if (pending.field === "location") {
    path = `/api/items/${item.id}/location`;
    body = { location: pending.value, expected_location: currentValue };
  } else if (pending.field === "minimum_stock") {
    path = `/api/items/${item.id}/minimum-stock`;
    body = { minimum_stock: pending.value, expected_minimum_stock: currentValue };
  } else {
    path = `/api/crud/items/${item.id}/stock`;
    body = { stock: pending.value, expected_stock: currentValue };
  }
  try {
    await api(path, { method: "PATCH", body: JSON.stringify(body) });
    if (pendingInlineConflict === pending) {
      pendingInlineConflict = null;
      $("#inventory-conflict-panel").hidden = true;
    }
    try {
      await refresh();
      showToast(`${labels[pending.field]} actualizado`);
    } catch {
      showToast("Se guardó el cambio, pero no se pudo actualizar la vista. Recarga la página.", true);
    }
  } catch (error) {
    if (!await showInlineInventoryConflict(error, item.id, pending.field, pending.value)) {
      showToast(error.message, true);
      await refresh().catch(() => {});
    }
  } finally {
    button.disabled = false;
    trackInventoryUpdate(false);
  }
});

inventoryBody.addEventListener("click", async (event) => {
  if (event.target.closest("[data-create-item]")) {
    $("#new-item-button").click();
    return;
  }
  if (event.target.closest("[data-show-archived]")) {
    $("#show-archived-items").checked = true;
    renderItems();
    return;
  }
  if (event.target.closest("[data-clear-inventory-filters]")) {
    clearInventoryFilters();
    return;
  }
  const copySkuButton = event.target.closest("[data-copy-sku]");
  if (copySkuButton) {
    copyToClipboard(copySkuButton.dataset.copySku)
      .then((copied) => showToast(copied ? "Código SKU copiado" : "No se pudo copiar el código SKU", !copied));
    return;
  }
  const historyButton = event.target.closest("[data-history-item]");
  if (historyButton) {
    $("#history-filter").value = historyButton.dataset.historyItem;
    updateHistoryFilters();
    $("#history-filter").focus({ preventScroll: true });
    scrollToElement(document.querySelector(".history-heading"));
    return;
  }
  const editButton = event.target.closest("[data-edit-item]");
  if (editButton) {
    const item = items.find((row) => row.id === Number(editButton.dataset.editItem));
    if (!item || item.archived_at) return;
    const form = $("#item-form");
    form.dataset.itemId = String(item.id);
    form.dataset.expectedSku = item.sku;
    form.dataset.expectedName = item.name;
    $("#item-conflict-note").hidden = true;
    $("#reload-item-latest").hidden = true;
    form.elements.sku.value = item.sku;
    form.elements.name.value = item.name;
    updateCharacterCounts();
    form.elements.location.disabled = true;
    form.elements.minimum_stock.disabled = true;
    $("#item-location-field").hidden = true;
    $("#item-minimum-field").hidden = true;
    $("#item-dialog-eyebrow").textContent = "ACTUALIZAR CATÁLOGO";
    $("#item-dialog-title").textContent = "Editar artículo";
    $("#save-item").textContent = "Guardar cambios";
    $("#item-dialog").showModal();
    form.elements.name.focus();
    return;
  }
  const archiveButton = event.target.closest("[data-toggle-archive]");
  if (archiveButton) {
    const archived = archiveButton.dataset.archived === "true";
    const item = items.find((row) => row.id === Number(archiveButton.dataset.toggleArchive));
    if (!item) return;
    if (archived && !window.confirm(
      `¿Archivar «${item.name}»?\n\nStock de eventos: ${item.event_stock} uds. · stock CRUD: ${item.crud_stock} uds.\n\nDejará de aceptar movimientos, pero conservará su historial y podrás restaurarlo después.`,
    )) return;
    archiveButton.disabled = true;
    archiveButton.setAttribute("aria-busy", "true");
    try {
      await api(`/api/items/${archiveButton.dataset.toggleArchive}/archive`, {
        method: "PATCH",
        body: JSON.stringify({ archived, expected_archived: !archived }),
      });
      if (!archived) prepareActiveCatalogView();
      await refresh();
      showToast(archived ? "Artículo archivado; su historial se conserva" : "Artículo restaurado");
    } catch (error) {
      showToast(error.message, true);
      await refresh().catch(() => {});
    } finally {
      if (archiveButton.isConnected) {
        archiveButton.disabled = false;
        archiveButton.removeAttribute("aria-busy");
      }
    }
    return;
  }
  const movementButton = event.target.closest("[data-move-item]");
  if (movementButton) {
    const item = items.find((row) => row.id === Number(movementButton.dataset.moveItem));
    if (!item || item.archived_at) return;
    const form = $("#movement-form");
    if (form.elements.item_id.value || form.elements.quantity.value || form.elements.reason.value.trim()) {
      showToast("Hay un movimiento sin guardar; vacía el formulario antes de cambiar de artículo", true);
      return;
    }
    delete form.dataset.eventId;
    form.elements.item_id.value = String(item.id);
    updateMovementPreview();
    scrollToElement(form, "center");
    form.elements.quantity.focus();
    return;
  }
  const replenishButton = event.target.closest("[data-replenish]");
  if (replenishButton) {
    const item = items.find((row) => row.id === Number(replenishButton.dataset.replenish));
    if (!item || item.minimum_stock <= item.event_stock) return;
    const form = $("#movement-form");
    if (form.elements.item_id.value || form.elements.quantity.value || form.elements.reason.value.trim()) {
      showToast("Hay un movimiento sin guardar; vacía el formulario antes de preparar la reposición", true);
      return;
    }
    delete form.dataset.eventId;
    form.elements.item_id.value = String(item.id);
    form.elements.type.value = "RECEIPT";
    form.elements.quantity.value = String(item.minimum_stock - item.event_stock);
    form.elements.reason.value = "Reposición hasta el stock mínimo";
    updateCharacterCounts();
    updateMovementPreview();
    scrollToElement(form, "center");
    form.elements.quantity.focus();
    return;
  }
  const correctButton = event.target.closest("[data-correct]");
  if (!correctButton) return;
  try {
    const form = $("#correction-form");
    if (form.elements.item_id.value || form.elements.target_stock.value || form.elements.reason.value.trim()) {
      showToast("Hay un ajuste sin guardar; vacía el formulario antes de cambiar de artículo", true);
      return;
    }
    delete form.dataset.eventId;
    form.elements.item_id.value = correctButton.dataset.correct;
    updateCorrectionPreview();
    scrollToElement(form, "center");
    form.elements.target_stock.focus();
  } catch (error) { showToast(error.message, true); }
});

$("#inventory-search").addEventListener("input", renderItems);
$("#inventory-location-filter").addEventListener("change", renderItems);
$("#share-inventory-view").addEventListener("click", async () => {
  const copied = await copyToClipboard(shareInventoryView());
  showToast(copied ? "Enlace de la vista copiado" : "No se pudo copiar el enlace", !copied);
});
$("#location-summary-button").addEventListener("click", renderLocationSummary);
$("#location-summary-sort").addEventListener("change", () => {
  saveInventoryView();
  renderLocationSummary();
});
$("#location-summary-rows").addEventListener("click", (event) => {
  const button = event.target.closest("[data-location-summary-filter]");
  if (!button) return;
  const condition = button.dataset.summaryCondition;
  const locationFilter = button.dataset.locationSummaryFilter;
  $("#show-archived-items").checked = false;
  if (condition) {
    $("#inventory-search").value = "";
    $("#inventory-differences-only").checked = condition === "differences";
    $("#inventory-difference-direction").value = "";
    $("#inventory-low-stock-only").checked = condition === "low-stock";
    $("#inventory-no-minimum-only").checked = condition === "no-minimum";
    $("#inventory-zero-stock-only").checked = condition === "zero-stock";
    $("#inventory-crud-zero-only").checked = condition === "crud-zero";
    $("#inventory-no-movements-only").checked = false;
  }
  $("#location-summary-dialog").close();
  renderItems();
  $("#inventory-location-filter").value = locationFilter;
  renderItems();
  $("#inventory-location-filter").focus({ preventScroll: true });
  scrollToElement(document.querySelector(".workspace"));
});
document.querySelectorAll("[data-close-location-summary]").forEach((button) => {
  button.addEventListener("click", () => $("#location-summary-dialog").close());
});
$("#inventory-search").addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !event.currentTarget.value) return;
  event.preventDefault();
  event.currentTarget.value = "";
  renderItems();
});
$("#inventory-sort").addEventListener("change", renderItems);
$("#inventory-differences-only").addEventListener("change", renderItems);
$("#inventory-difference-direction").addEventListener("change", renderItems);
$("#inventory-low-stock-only").addEventListener("change", renderItems);
$("#inventory-no-minimum-only").addEventListener("change", renderItems);
$("#inventory-zero-stock-only").addEventListener("change", renderItems);
$("#inventory-crud-zero-only").addEventListener("change", renderItems);
$("#inventory-no-movements-only").addEventListener("change", renderItems);
const inventoryToolsMenu = $(".inventory-tools-menu");
document.addEventListener("click", (event) => {
  if (inventoryToolsMenu.open && !inventoryToolsMenu.contains(event.target)) inventoryToolsMenu.open = false;
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && inventoryToolsMenu.open) {
    inventoryToolsMenu.open = false;
    $(".inventory-tools-toggle").focus();
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
  const target = event.target;
  if (target.isContentEditable || target.matches("input, textarea, select") || document.querySelector("dialog[open]")) return;
  event.preventDefault();
  const historySection = $("#history-heading-title").closest(".history-heading");
  const historyRect = historySection.getBoundingClientRect();
  const historyIsVisible = historyRect.top < window.innerHeight && historyRect.bottom > 0;
  if (historyIsVisible) {
    $("#history-search").focus({ preventScroll: true });
    scrollToElement(historySection);
    return;
  }
  $("#inventory-search").focus({ preventScroll: true });
  scrollToElement(document.querySelector(".workspace"));
});
$("#clear-inventory-filters").addEventListener("click", clearInventoryFilters);
function navigateToInventory() {
  $("#inventory-search").focus({ preventScroll: true });
  scrollToElement(document.querySelector(".workspace"));
}

$("#all-items-card").addEventListener("click", () => {
  prepareActiveCatalogView();
  renderItems();
  navigateToInventory();
});
$("#difference-card").addEventListener("click", () => {
  $("#show-archived-items").checked = false;
  const filter = $("#inventory-differences-only");
  filter.checked = !filter.checked;
  renderItems();
  navigateToInventory();
});
$("#low-stock-card").addEventListener("click", () => {
  $("#show-archived-items").checked = false;
  const filter = $("#inventory-low-stock-only");
  filter.checked = !filter.checked;
  renderItems();
  navigateToInventory();
});
$("#show-archived-items").addEventListener("change", renderItems);

function updateHistoryFilters() {
  historyCursor = null;
  $("#history-more").hidden = true;
  $("#history-latest").hidden = true;
  saveHistoryView();
  updateExportLink();
  loadHistory().catch((error) => showToast(error.message, true));
}
$("#history-filter").addEventListener("change", updateHistoryFilters);
$("#event-type-filter").addEventListener("change", updateHistoryFilters);
$("#event-direction-filter").addEventListener("change", updateHistoryFilters);
$("#history-page-size").addEventListener("change", updateHistoryFilters);
$("#history-range").addEventListener("change", () => {
  const days = Number($("#history-range").value);
  if (!days) {
    saveHistoryView();
    return;
  }
  const { from, to } = datesForHistoryRange(days);
  $("#history-from").value = from;
  $("#history-to").value = to;
  syncHistoryDateBounds();
  updateHistoryFilters();
});
for (const selector of ["#history-from", "#history-to"]) {
  $(selector).addEventListener("change", () => {
    $("#history-range").value = "";
    syncHistoryDateBounds(selector);
    updateHistoryFilters();
  });
}
$("#history-search").addEventListener("input", () => {
  historyRequestId += 1;
  historyCursor = null;
  $("#history-more").hidden = true;
  $("#history-latest").hidden = true;
  saveHistoryView();
  updateExportLink();
  clearTimeout(historySearchTimer);
  historySearchTimer = setTimeout(updateHistoryFilters, 250);
});
$("#history-search").addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !event.currentTarget.value) return;
  event.preventDefault();
  event.currentTarget.value = "";
  clearTimeout(historySearchTimer);
  updateHistoryFilters();
});
historyList.addEventListener("click", (event) => {
  if (event.target.closest("[data-start-movement]")) {
    const form = $("#movement-form");
    scrollToElement(form, "center");
    form.elements.item_id.focus();
    return;
  }
  const detailsButton = event.target.closest("[data-event-details]");
  if (detailsButton) {
    void openEventDetails(detailsButton.dataset.eventDetails, { pushHistory: true });
    return;
  }
  const copyButton = event.target.closest("[data-copy-event-id]");
  if (copyButton) {
    copyToClipboard(copyButton.dataset.copyEventId)
      .then((copied) => showToast(copied ? "UUID copiado" : "No se pudo copiar el UUID", !copied));
    return;
  }
  const copyLinkButton = event.target.closest("[data-copy-event-link]");
  if (copyLinkButton) {
    copyToClipboard(eventDetailUrl(copyLinkButton.dataset.copyEventLink))
      .then((copied) => showToast(copied ? "Enlace directo al movimiento copiado" : "No se pudo copiar el enlace", !copied));
    return;
  }
});
$("#clear-history-filters").addEventListener("click", () => {
  clearTimeout(historySearchTimer);
  $("#history-filter").value = "";
  $("#event-type-filter").value = "";
  $("#event-direction-filter").value = "";
  $("#history-search").value = "";
  $("#history-from").value = "";
  $("#history-to").value = "";
  $("#history-range").value = "";
  syncHistoryDateBounds();
  updateHistoryFilters();
});
$("#share-history-view").addEventListener("click", async () => {
  const copied = await copyToClipboard(shareHistoryView());
  showToast(copied ? "Enlace del historial copiado" : "No se pudo copiar el enlace", !copied);
});
$("#history-more").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const status = $("#history-page-status");
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  status.textContent = "Cargando movimientos anteriores…";
  try {
    const loadedCount = await loadHistory({ append: true });
    if (loadedCount !== null) {
      status.textContent = loadedCount
        ? `Se cargaron ${loadedCount} movimientos anteriores.`
        : "No hay más movimientos anteriores.";
    } else status.textContent = "";
  } catch (error) {
    status.textContent = "No se pudieron cargar los movimientos anteriores.";
    showToast(error.message, true);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
});
$("#history-latest").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const heading = $("#history-heading-title");
  const status = $("#history-page-status");
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  status.textContent = "Cargando los movimientos más recientes…";
  try {
    const loadedCount = await loadHistory();
    if (loadedCount === null) {
      status.textContent = "";
      return;
    }
    status.textContent = loadedCount
      ? "Se muestran los movimientos más recientes."
      : "No hay movimientos para mostrar con estos filtros.";
    heading.focus({ preventScroll: true });
    scrollToElement(heading);
  } catch (error) {
    status.textContent = "No se pudieron cargar los movimientos más recientes.";
    showToast(error.message, true);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
});
$("#rebuild-button").addEventListener("click", async () => {
  const button = $("#rebuild-button");
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try {
    await api("/api/projection/rebuild", { method: "POST", body: "{}" });
    await refresh();
    showToast("Proyección reconstruida desde el historial");
  } catch (error) { showToast(error.message, true); }
  finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
});
$("#projection-repair").addEventListener("click", () => $("#rebuild-button").click());
$("#projection-problem-event").addEventListener("click", (event) => {
  void openEventDetails(event.currentTarget.dataset.eventDetails, { pushHistory: true });
});

$("#refresh-data-button").addEventListener("click", async (event) => {
  manualRefreshActive = true;
  updateRefreshButtonState();
  try {
    await refresh();
    showToast("Inventario, proyección e historial actualizados");
  } catch (error) {
    showToast(error.message, true);
  } finally {
    manualRefreshActive = false;
    updateRefreshButtonState();
  }
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" || !itemsLoaded) return;
  if (Date.now() - lastSuccessfulDataRefreshAt < DATA_REFRESH_VISIBILITY_INTERVAL_MS) return;
  if (pendingDataRefreshes || pendingInventoryUpdates || manualRefreshActive || countSheetImportActive || hasPendingOperationDraft()) return;
  if (document.querySelector("dialog[open]") || document.activeElement?.matches("input, textarea, select")) return;
  void refresh().catch(() => {});
});

$("#new-item-button").addEventListener("click", () => {
  const form = $("#item-form");
  form.reset();
  updateCharacterCounts();
  delete form.dataset.itemId;
  delete form.dataset.expectedSku;
  delete form.dataset.expectedName;
  $("#item-conflict-note").hidden = true;
  $("#reload-item-latest").hidden = true;
  form.elements.location.disabled = false;
  form.elements.minimum_stock.disabled = false;
  $("#item-location-field").hidden = false;
  $("#item-minimum-field").hidden = false;
  $("#item-dialog-eyebrow").textContent = "NUEVO REGISTRO";
  $("#item-dialog-title").textContent = "Añadir artículo";
  $("#save-item").textContent = "Crear artículo";
  $("#item-dialog").showModal();
  form.elements.sku.focus();
});
$("#reload-item-latest").addEventListener("click", () => {
  const form = $("#item-form");
  const item = items.find((row) => row.id === Number(form.dataset.itemId));
  if (!item || item.archived_at) {
    showToast("No se encontró el artículo activo para recargar", true);
    return;
  }
  if (!window.confirm("¿Descartar el borrador y cargar el código y nombre actuales del artículo?")) return;
  form.dataset.expectedSku = item.sku;
  form.dataset.expectedName = item.name;
  form.elements.sku.value = item.sku;
  form.elements.name.value = item.name;
  updateCharacterCounts();
  $("#item-conflict-note").hidden = true;
  $("#reload-item-latest").hidden = true;
  form.elements.name.focus();
  showToast("Se cargaron los valores actuales; puedes editarlos y guardar");
});
$("#demo-seed").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try {
    await api("/api/demo/seed", { method: "POST", body: "{}" });
    await refresh();
    showToast("Ejemplo cargado: compara el CRUD con el historial");
  } catch (error) {
    showToast(error.message, true);
    await refresh().catch(() => {});
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
});
$(".dialog-close").addEventListener("click", requestItemDialogClose);
$("#cancel-item").addEventListener("click", requestItemDialogClose);
document.querySelectorAll("[data-close-event-dialog]").forEach((button) => {
  button.addEventListener("click", () => $("#event-dialog").close());
});
$("#event-dialog").addEventListener("close", () => {
  eventDetailRequestId += 1;
  const state = window.history.state;
  if (state?.eventDetailStack === true && Number.isInteger(state.eventDetailDepth) && state.eventDetailDepth > 0) {
    window.history.go(-state.eventDetailDepth);
    return;
  }
  const currentUrl = new URL(window.location.href);
  if (currentUrl.searchParams.has("event_detail")) {
    currentUrl.searchParams.delete("event_detail");
    window.history.replaceState(window.history.state, "", currentUrl);
  }
});
$("#copy-event-detail-id").addEventListener("click", async () => {
  const eventId = $("#event-detail-id").textContent;
  if (!eventId) return;
  const copied = await copyToClipboard(eventId);
  showToast(copied ? "UUID del movimiento copiado" : "No se pudo copiar el UUID", !copied);
});
$("#copy-event-detail-link").addEventListener("click", async () => {
  const eventId = $("#event-detail-id").textContent;
  if (!eventId) return;
  const copied = await copyToClipboard(eventDetailUrl(eventId));
  showToast(copied ? "Enlace directo al movimiento copiado" : "No se pudo copiar el enlace", !copied);
});
$("#event-detail-newer").addEventListener("click", () => { void navigateEventDetail(-1); });
$("#event-detail-older").addEventListener("click", () => { void navigateEventDetail(1); });
$("#event-dialog").addEventListener("keydown", (event) => {
  if (event.altKey || event.ctrlKey || event.metaKey) return;
  if (event.key === "ArrowLeft" && !$("#event-detail-newer").hidden && !$("#event-detail-newer").disabled) {
    event.preventDefault();
    void navigateEventDetail(-1);
  } else if (event.key === "ArrowRight" && !$("#event-detail-older").hidden && !$("#event-detail-older").disabled) {
    event.preventDefault();
    void navigateEventDetail(1);
  }
});
restoreInventoryView();
restoreSharedInventoryView();
openEventDetailFromUrl();
updateCharacterCounts();
refresh().catch((error) => { inventoryBody.innerHTML = `<tr><td colspan="9" class="empty">${escapeHtml(error.message)}</td></tr>`; });
