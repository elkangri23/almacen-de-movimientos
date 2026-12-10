const $ = (selector) => document.querySelector(selector);
const inventoryBody = $("#inventory-body");
const historyList = $("#history-list");
let items = [];
let toastTimer;
let historyCursor = null;
let historySearchTimer;
let historyRequestId = 0;
const inventoryViewKey = "almacen.inventoryView";
const historyViewKey = "almacen.historyView";
let historyViewRestored = false;

function restoreInventoryView() {
  try {
    const saved = JSON.parse(localStorage.getItem(inventoryViewKey) || "null");
    if (!saved || typeof saved !== "object") return;
    if (typeof saved.search === "string") $("#inventory-search").value = saved.search.slice(0, 120);
    if (["name", "sku", "low-stock", "difference"].includes(saved.sort)) $("#inventory-sort").value = saved.sort;
    if (typeof saved.differencesOnly === "boolean") $("#inventory-differences-only").checked = saved.differencesOnly;
    if (typeof saved.lowStockOnly === "boolean") $("#inventory-low-stock-only").checked = saved.lowStockOnly;
    if (typeof saved.showArchived === "boolean") $("#show-archived-items").checked = saved.showArchived;
  } catch { /* La vista funciona también si el almacenamiento local está bloqueado. */ }
}

function saveInventoryView() {
  try {
    localStorage.setItem(inventoryViewKey, JSON.stringify({
      search: $("#inventory-search").value,
      sort: $("#inventory-sort").value,
      differencesOnly: $("#inventory-differences-only").checked,
      lowStockOnly: $("#inventory-low-stock-only").checked,
      showArchived: $("#show-archived-items").checked,
    }));
  } catch { /* La vista funciona también si el almacenamiento local está bloqueado. */ }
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
    if (["25", "50", "100"].includes(saved.pageSize)) $("#history-page-size").value = saved.pageSize;
    if (typeof saved.search === "string") $("#history-search").value = saved.search.slice(0, 120);
    if (typeof saved.fromDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(saved.fromDate)) {
      $("#history-from").value = saved.fromDate;
    }
    if (typeof saved.toDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(saved.toDate)) {
      $("#history-to").value = saved.toDate;
    }
    if ($("#history-from").value && $("#history-to").value && $("#history-from").value > $("#history-to").value) {
      $("#history-from").value = "";
      $("#history-to").value = "";
    }
  } catch { /* El historial funciona también si el almacenamiento local está bloqueado. */ }
}

function saveHistoryView() {
  try {
    localStorage.setItem(historyViewKey, JSON.stringify({
      itemId: $("#history-filter").value,
      eventType: $("#event-type-filter").value,
      pageSize: $("#history-page-size").value,
      search: $("#history-search").value,
      fromDate: $("#history-from").value,
      toDate: $("#history-to").value,
    }));
  } catch { /* El historial funciona también si el almacenamiento local está bloqueado. */ }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "No se pudo completar la operación");
  return data;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function normalizeText(value) {
  return String(value).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase("es");
}

function showToast(message, isError = false) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("toast-error", isError);
  toast.classList.add("toast-visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("toast-visible"), 3200);
}

function optionsMarkup(selected = "", availableItems = items) {
  return `<option value="">Selecciona un artículo</option>${availableItems.map((item) =>
    `<option value="${item.id}" ${String(item.id) === String(selected) ? "selected" : ""}>${escapeHtml(item.name)} · ${escapeHtml(item.sku)}</option>`
  ).join("")}`;
}

function renderItems() {
  saveInventoryView();
  const activeItems = items.filter((item) => !item.archived_at);
  const archivedItems = items.filter((item) => item.archived_at);
  const showArchived = $("#show-archived-items").checked;
  const catalogItems = showArchived ? archivedItems : activeItems;
  $("#item-count").textContent = activeItems.length;
  $("#demo-seed").hidden = items.length > 0;
  const differenceCount = activeItems.filter((item) => item.crud_stock !== item.event_stock).length;
  const lowStockCount = activeItems.filter((item) => item.minimum_stock > 0 && item.event_stock < item.minimum_stock).length;
  $("#difference-count").textContent = differenceCount;
  $("#difference-note").textContent = `de ${activeItems.length} artículo${activeItems.length === 1 ? "" : "s"}`;
  $("#difference-card").classList.toggle("difference-alert", differenceCount > 0);
  $("#low-stock-count").textContent = lowStockCount;
  $("#low-stock-note").textContent = `de ${activeItems.length} artículo${activeItems.length === 1 ? "" : "s"}`;
  $("#low-stock-card").classList.toggle("low-stock-alert", lowStockCount > 0);
  const selects = [...document.querySelectorAll(".item-select"), $("#movement-item")];
  const selected = selects.map((select) => select.value);
  selects.forEach((select, index) => { select.innerHTML = optionsMarkup(selected[index], activeItems); });
  const filter = $("#history-filter");
  const previous = filter.value;
  filter.innerHTML = `<option value="">Todos los artículos</option>${items.map((item) =>
    `<option value="${item.id}">${escapeHtml(item.name)} · ${escapeHtml(item.sku)}${item.archived_at ? " · archivado" : ""}</option>`
  ).join("")}`;
  filter.value = previous;
  updateExportLink();
  updateInventoryExportLink();
  $("#archive-note").hidden = !showArchived;

  if (!items.length) {
    $("#inventory-result-count").textContent = "";
    inventoryBody.innerHTML = '<tr><td colspan="9" class="empty">Aún no hay artículos. Crea uno para empezar.</td></tr>';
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
  const differencesOnly = $("#inventory-differences-only").checked;
  const lowStockOnly = $("#inventory-low-stock-only").checked;
  const sortMode = $("#inventory-sort").value;
  const visibleItems = catalogItems.filter((item) => {
    const matchesSearch = !search || normalizeText(`${item.name} ${item.sku} ${item.location || ""}`).includes(search);
    const hasDifference = item.crud_stock !== item.event_stock;
    const isLowStock = item.minimum_stock > 0 && item.event_stock < item.minimum_stock;
    return matchesSearch && (!differencesOnly || hasDifference) && (!lowStockOnly || isLowStock);
  }).sort((a, b) => {
    const aName = normalizeText(a.name);
    const bName = normalizeText(b.name);
    const byName = aName < bName ? -1 : aName > bName ? 1 : a.id - b.id;
    if (sortMode === "sku") {
      const aSku = a.sku.replace(/[A-Z]/g, (char) => char.toLowerCase());
      const bSku = b.sku.replace(/[A-Z]/g, (char) => char.toLowerCase());
      return aSku < bSku ? -1 : aSku > bSku ? 1 : 0;
    }
    if (sortMode === "low-stock") {
      const aLow = a.minimum_stock > 0 && a.event_stock < a.minimum_stock;
      const bLow = b.minimum_stock > 0 && b.event_stock < b.minimum_stock;
      const aShortage = aLow ? a.minimum_stock - a.event_stock : 0;
      const bShortage = bLow ? b.minimum_stock - b.event_stock : 0;
      return Number(bLow) - Number(aLow) || bShortage - aShortage || a.event_stock - b.event_stock || byName;
    }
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
    const lowStock = item.minimum_stock > 0 && item.event_stock < item.minimum_stock;
    const stockShortage = lowStock ? item.minimum_stock - item.event_stock : 0;
    const stockTitle = lowStock
      ? `Faltan ${stockShortage} uds. para el mínimo de ${item.minimum_stock}`
      : item.minimum_stock > 0 ? `Mínimo ${item.minimum_stock} uds.` : "Sin mínimo configurado";
    const locationCell = archived
      ? escapeHtml(item.location || "Sin ubicación")
      : `<div class="crud-control"><input data-item-location="${item.id}" type="text" maxlength="80" value="${escapeHtml(item.location || "")}" aria-label="Ubicación de ${escapeHtml(item.name)}" placeholder="Sin ubicación"></div>`;
    const crudCell = archived
      ? item.crud_stock
      : `<div class="crud-control"><input data-crud-stock="${item.id}" type="number" min="0" max="9007199254740991" step="1" value="${item.crud_stock}" aria-label="Stock CRUD de ${escapeHtml(item.name)}"></div>`;
    const minimumCell = archived
      ? item.minimum_stock
      : `<div class="crud-control"><input data-minimum-stock="${item.id}" type="number" min="0" max="9007199254740991" step="1" value="${item.minimum_stock}" aria-label="Stock mínimo de ${escapeHtml(item.name)}"></div>`;
    const actions = archived
      ? `<button class="archive-action" data-toggle-archive="${item.id}" data-archived="false" type="button">Restaurar</button>`
      : `${lowStock ? `<button class="restock-action" data-replenish="${item.id}" title="Preparar entrada de ${stockShortage} unidades" aria-label="Reponer ${stockShortage} unidades de ${escapeHtml(item.name)}" type="button">＋ Reponer ${stockShortage}</button>` : ""}<button class="edit-item-action" data-edit-item="${item.id}" type="button">Editar</button><button class="row-action" data-correct="${item.id}" title="Ajustar stock" aria-label="Ajustar stock de ${escapeHtml(item.name)}">↗</button><button class="archive-action" data-toggle-archive="${item.id}" data-archived="true" type="button">Archivar</button>`;
    return `<tr class="${archived ? "archived-item-row" : ""}">
      <td class="name-cell"><span class="item-avatar">${escapeHtml(item.name.trim().charAt(0).toUpperCase())}</span><strong>${escapeHtml(item.name)}</strong>${archived ? '<small class="archived-label">Archivado</small>' : ""}</td>
      <td><span class="sku">${escapeHtml(item.sku)}</span></td>
      <td>${locationCell}</td>
      <td>${crudCell}</td>
      <td><span class="stock-pill ${lowStock ? "stock-low" : ""}" title="${stockTitle}">${item.event_stock}<small> uds.</small></span></td>
      <td>${minimumCell}</td>
      <td><span class="difference-pill ${item.crud_stock === item.event_stock ? "same" : item.crud_stock > item.event_stock ? "positive" : "negative"}" title="CRUD menos eventos">${item.crud_stock > item.event_stock ? "+" : ""}${item.crud_stock - item.event_stock}</span></td>
      <td><span class="version">v${item.version}</span></td>
      <td class="inventory-row-actions">${actions}</td>
    </tr>`;
  }).join("");
}

function updateExportLink() {
  const itemId = $("#history-filter").value;
  const eventType = $("#event-type-filter").value;
  const searchTerm = $("#history-search").value.trim();
  const fromDate = $("#history-from").value;
  const toDate = $("#history-to").value;
  const params = new URLSearchParams();
  if (itemId) params.set("item_id", itemId);
  if (eventType) params.set("type", eventType);
  if (searchTerm) params.set("q", searchTerm);
  if (fromDate) params.set("from", fromDate);
  if (toDate) params.set("to", toDate);
  const query = params.toString();
  $("#export-csv").href = `/api/events/export.csv${query ? `?${query}` : ""}`;
  $("#clear-history-filters").hidden = !(itemId || eventType || searchTerm || fromDate || toDate);
}

function updateInventoryExportLink() {
  const searchTerm = $("#inventory-search").value.trim();
  const differencesOnly = $("#inventory-differences-only").checked;
  const lowStockOnly = $("#inventory-low-stock-only").checked;
  const archivedOnly = $("#show-archived-items").checked;
  const sortOrder = $("#inventory-sort").value;
  const params = new URLSearchParams();
  params.set("sort", sortOrder);
  if (searchTerm) params.set("q", searchTerm);
  if (differencesOnly) params.set("differences_only", "true");
  if (lowStockOnly) params.set("low_stock", "true");
  if (archivedOnly) params.set("archived_only", "true");
  const query = params.toString();
  $("#inventory-export-csv").href = `/api/items/export.csv${query ? `?${query}` : ""}`;
}

function eventLabel(event) {
  if (event.event_type === "RECEIPT") return { label: "Entrada", sign: "+", kind: "receipt" };
  if (event.event_type === "CONSUMPTION") return { label: "Consumo", sign: "−", kind: "consumption" };
  return { label: "Ajuste", sign: event.quantity > 0 ? "+" : "−", kind: "adjustment" };
}

function renderEvent(event) {
  const meta = eventLabel(event);
  const date = new Date(event.occurred_at).toLocaleString("es-ES", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" });
  return `<article class="event-row">
    <span class="event-symbol ${meta.kind}">${meta.sign}</span>
    <div class="event-main"><strong>${meta.label} <span>${escapeHtml(event.item_name)}</span> <span class="event-version" title="Versión del artículo / formato del evento">v${event.version} · f${event.schema_version}</span></strong><small>${escapeHtml(event.sku)}${event.location ? ` · ${escapeHtml(event.location)}` : ""} · ${escapeHtml(event.reason)}</small><small class="event-balance">Saldo: ${event.stock_before} → ${event.stock_after} uds.</small><small class="event-id-row">UUID ${escapeHtml(event.event_id.slice(0, 8))}… <button class="event-id-copy" type="button" data-copy-event-id="${escapeHtml(event.event_id)}" aria-label="Copiar UUID del evento">Copiar</button><button class="event-details-link" type="button" data-event-details="${escapeHtml(event.event_id)}">Ver detalle</button></small></div>
    <time datetime="${escapeHtml(event.occurred_at)}" title="Fecha y hora en UTC">${date} UTC</time><strong class="event-quantity ${meta.kind}">${meta.sign}${Math.abs(event.quantity)} <small>uds.</small></strong>
  </article>`;
}

let eventDetailRequestId = 0;
async function openEventDetails(eventId) {
  const dialog = $("#event-dialog");
  const requestId = ++eventDetailRequestId;
  $("#event-detail-loading").hidden = false;
  $("#event-detail-content").hidden = true;
  $("#event-detail-error").hidden = true;
  if (!dialog.open) dialog.showModal();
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
  } catch (error) {
    if (requestId !== eventDetailRequestId) return;
    $("#event-detail-loading").hidden = true;
    $("#event-detail-error").textContent = error.message;
    $("#event-detail-error").hidden = false;
  }
}

async function loadHistory({ append = false } = {}) {
  const itemId = $("#history-filter").value;
  const eventType = $("#event-type-filter").value;
  const searchTerm = $("#history-search").value.trim();
  const fromDate = $("#history-from").value;
  const toDate = $("#history-to").value;
  const params = new URLSearchParams({ limit: $("#history-page-size").value });
  if (itemId) params.set("item_id", itemId);
  if (eventType) params.set("type", eventType);
  if (searchTerm) params.set("q", searchTerm);
  if (fromDate) params.set("from", fromDate);
  if (toDate) params.set("to", toDate);
  if (append && historyCursor) params.set("before_id", historyCursor);
  const requestId = ++historyRequestId;
  let result;
  try { result = await api(`/api/events?${params}`); }
  catch (error) {
    if (requestId !== historyRequestId) return;
    throw error;
  }
  if (requestId !== historyRequestId) return;
  const { events, total_count: totalCount, matching_count: matchingCount, has_more: hasMore, next_before_id: nextBeforeId } = result;
  $("#event-count").textContent = totalCount;
  const hasFilters = itemId || eventType || searchTerm || fromDate || toDate;
  const alreadyLoaded = append ? historyList.querySelectorAll(".event-row").length : 0;
  if (!events.length) {
    if (!append) {
      const emptyMessage = hasFilters
        ? "No hay movimientos que coincidan con los filtros."
        : "Todavía no hay movimientos. Registra una entrada o un consumo.";
      historyList.innerHTML = `<div class="empty">${emptyMessage}</div>`;
      $("#history-result-count").textContent = hasFilters ? "0 coincidencias" : "0 movimientos";
    }
    $("#history-more").hidden = true;
    return;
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
  $("#history-more").hidden = !hasMore;
}

async function refresh() {
  const [{ items: result }, projection] = await Promise.all([
    api("/api/items?include_archived=true"),
    api("/api/projection/status"),
  ]);
  items = result;
  const projectionCard = $("#projection-card");
  const hasInvalidSequence = projection.mismatches.some((item) => !item.version_sequence_valid);
  projectionCard.classList.toggle("projection-alert", !projection.consistent);
  $("#projection-status").textContent = projection.consistent
    ? "Al día"
    : `${projection.mismatch_count} incidencia${projection.mismatch_count === 1 ? "" : "s"}`;
  $("#projection-note").textContent = projection.consistent
    ? `${projection.items_checked} artículo${projection.items_checked === 1 ? "" : "s"} comparado${projection.items_checked === 1 ? "" : "s"} con los eventos`
    : hasInvalidSequence
      ? "el registro contiene versiones no consecutivas"
      : "el stock proyectado no coincide con el registro";
  const warning = $("#projection-warning");
  warning.hidden = projection.consistent;
  $("#projection-repair").hidden = !projection.repairable;
  if (!projection.consistent) {
    const details = projection.mismatches.slice(0, 3).map((item) => {
      const sequence = item.version_sequence_valid
        ? "secuencia continua"
        : `secuencia inválida (${item.first_event_version}–${item.last_event_version}, ${item.replayed_event_count} eventos)`;
      return `${item.name}: stock ${item.projected_stock ?? "sin proyección"}/${item.replayed_stock}, versión ${item.projected_version ?? "—"}/${item.replayed_version}, ${sequence}`;
    });
    const remaining = projection.mismatch_count - details.length;
    const limitation = hasInvalidSequence
      ? " El registro tiene versiones fuera de secuencia; reconstruir solo puede corregir la proyección, no modificar los eventos guardados."
      : "";
    const heading = projection.repairable ? "Divergencias de proyección" : "Problemas de integridad del registro";
    $("#projection-warning-text").textContent = `${heading}: ${details.join(" · ")}${remaining > 0 ? ` · y ${remaining} más` : ""}.${limitation}`;
  }
  renderItems();
  if (!historyViewRestored) {
    restoreHistoryView();
    historyViewRestored = true;
    updateExportLink();
  }
  await loadHistory();
}

async function submitForm(form, pathFor, bodyFor, successMessage) {
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const formData = new FormData(form);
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
    await api(pathFor(formData), { method: editingItem ? "PATCH" : "POST", body: JSON.stringify(body) });
    form.reset();
    delete form.dataset.eventId;
    delete form.dataset.itemId;
    if (form === $("#item-form")) $("#item-dialog").close();
    try {
      await refresh();
      showToast(typeof successMessage === "function" ? successMessage(editingItem) : successMessage);
    } catch {
      showToast("Se guardó, pero no se pudo actualizar la vista. Recarga la página.", true);
    }
  } catch (error) {
    showToast(error.message, true);
    if (error.message.includes("stock cambió")) await refresh().catch(() => {});
  } finally {
    button.disabled = false;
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
  form.addEventListener("input", () => { delete form.dataset.eventId; });
  form.addEventListener("change", () => { delete form.dataset.eventId; });
}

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

$("#import-items-csv").addEventListener("change", async (event) => {
  const input = event.currentTarget;
  const file = input.files?.[0];
  if (!file) return;
  if (file.size > 1_000_000) {
    showToast("El CSV no puede superar 1 MB", true);
    input.value = "";
    return;
  }
  input.disabled = true;
  try {
    const result = await api("/api/items/import.csv", {
      method: "POST",
      headers: { "Content-Type": "text/csv; charset=utf-8" },
      body: await file.text(),
    });
    const ignored = result.ignored_columns || [];
    const ignoredMessage = ignored.length
      ? ` · Columnas ignoradas: ${ignored.slice(0, 3).map((name) => name.slice(0, 32)).join(", ")}${ignored.length > 3 ? ` y ${ignored.length - 3} más` : ""}`
      : "";
    try {
      await refresh();
      showToast(`${result.items_created} artículos importados; ${result.events_created} stocks iniciales registrados${ignoredMessage}`);
    } catch {
      showToast(`${result.items_created} artículos importados, pero no se pudo actualizar la vista. Recarga la página.${ignoredMessage}`, true);
    }
  } catch (error) {
    showToast(error.message, true);
  } finally {
    input.disabled = false;
    input.value = "";
  }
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
    try {
      await api(`/api/items/${item.id}/location`, { method: "PATCH", body: JSON.stringify({ location }) });
      await refresh();
      showToast("Ubicación actualizada");
    } catch (error) {
      showToast(error.message, true);
      await refresh().catch(() => {});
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
    try {
      await api(`/api/items/${item.id}/minimum-stock`, { method: "PATCH", body: JSON.stringify({ minimum_stock: minimumStock }) });
      await refresh();
      showToast("Stock mínimo actualizado");
    } catch (error) {
      showToast(error.message, true);
      await refresh().catch(() => {});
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
  try {
    await api(`/api/crud/items/${item.id}/stock`, { method: "PATCH", body: JSON.stringify({ stock }) });
    try {
      await refresh();
      showToast("Stock CRUD sobrescrito");
    } catch {
      showToast("Se guardó el stock, pero no se pudo actualizar la vista. Recarga la página.", true);
    }
  } catch (error) {
    showToast(error.message, true);
    await refresh().catch(() => {});
  }
});

inventoryBody.addEventListener("click", async (event) => {
  if (event.target.closest("[data-show-archived]")) {
    $("#show-archived-items").checked = true;
    renderItems();
    return;
  }
  if (event.target.closest("[data-clear-inventory-filters]")) {
    $("#inventory-search").value = "";
    $("#inventory-differences-only").checked = false;
    $("#inventory-low-stock-only").checked = false;
    renderItems();
    return;
  }
  const editButton = event.target.closest("[data-edit-item]");
  if (editButton) {
    const item = items.find((row) => row.id === Number(editButton.dataset.editItem));
    if (!item || item.archived_at) return;
    const form = $("#item-form");
    form.dataset.itemId = String(item.id);
    form.elements.sku.value = item.sku;
    form.elements.name.value = item.name;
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
    archiveButton.disabled = true;
    try {
      await api(`/api/items/${archiveButton.dataset.toggleArchive}/archive`, {
        method: "PATCH",
        body: JSON.stringify({ archived }),
      });
      await refresh();
      showToast(archived ? "Artículo archivado; su historial se conserva" : "Artículo restaurado");
    } catch (error) {
      showToast(error.message, true);
      await refresh().catch(() => {});
    }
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
    form.scrollIntoView({ behavior: "smooth", block: "center" });
    form.elements.quantity.focus();
    return;
  }
  const correctButton = event.target.closest("[data-correct]");
  if (!correctButton) return;
  try {
    $("#correction-form").elements.item_id.value = correctButton.dataset.correct;
    $("#correction-form").elements.target_stock.focus();
    $("#correction-form").scrollIntoView({ behavior: "smooth", block: "center" });
  } catch (error) { showToast(error.message, true); }
});

$("#inventory-search").addEventListener("input", renderItems);
$("#inventory-sort").addEventListener("change", renderItems);
$("#inventory-differences-only").addEventListener("change", renderItems);
$("#inventory-low-stock-only").addEventListener("change", renderItems);
$("#show-archived-items").addEventListener("change", renderItems);

function updateHistoryFilters() {
  historyCursor = null;
  $("#history-more").hidden = true;
  saveHistoryView();
  updateExportLink();
  loadHistory().catch((error) => showToast(error.message, true));
}
$("#history-filter").addEventListener("change", updateHistoryFilters);
$("#event-type-filter").addEventListener("change", updateHistoryFilters);
$("#history-page-size").addEventListener("change", updateHistoryFilters);
$("#history-from").addEventListener("change", updateHistoryFilters);
$("#history-to").addEventListener("change", updateHistoryFilters);
$("#history-search").addEventListener("input", () => {
  historyRequestId += 1;
  historyCursor = null;
  $("#history-more").hidden = true;
  saveHistoryView();
  updateExportLink();
  clearTimeout(historySearchTimer);
  historySearchTimer = setTimeout(updateHistoryFilters, 250);
});
historyList.addEventListener("click", (event) => {
  const detailsButton = event.target.closest("[data-event-details]");
  if (detailsButton) {
    openEventDetails(detailsButton.dataset.eventDetails);
    return;
  }
  const copyButton = event.target.closest("[data-copy-event-id]");
  if (copyButton) {
    if (!navigator.clipboard?.writeText) return showToast("Portapapeles no disponible en este navegador", true);
    navigator.clipboard.writeText(copyButton.dataset.copyEventId)
      .then(() => showToast("UUID copiado"))
      .catch(() => showToast("No se pudo copiar el UUID", true));
    return;
  }
});
$("#clear-history-filters").addEventListener("click", () => {
  clearTimeout(historySearchTimer);
  $("#history-filter").value = "";
  $("#event-type-filter").value = "";
  $("#history-search").value = "";
  $("#history-from").value = "";
  $("#history-to").value = "";
  updateHistoryFilters();
});
$("#history-more").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try { await loadHistory({ append: true }); }
  catch (error) { showToast(error.message, true); }
  finally { button.disabled = false; }
});
$("#rebuild-button").addEventListener("click", async () => {
  const button = $("#rebuild-button");
  button.disabled = true;
  try {
    await api("/api/projection/rebuild", { method: "POST", body: "{}" });
    await refresh();
    showToast("Proyección reconstruida desde el historial");
  } catch (error) { showToast(error.message, true); }
  finally { button.disabled = false; }
});
$("#projection-repair").addEventListener("click", () => $("#rebuild-button").click());

$("#new-item-button").addEventListener("click", () => {
  const form = $("#item-form");
  form.reset();
  delete form.dataset.itemId;
  form.elements.location.disabled = false;
  form.elements.minimum_stock.disabled = false;
  $("#item-location-field").hidden = false;
  $("#item-minimum-field").hidden = false;
  $("#item-dialog-eyebrow").textContent = "NUEVO REGISTRO";
  $("#item-dialog-title").textContent = "Añadir artículo";
  $("#save-item").textContent = "Crear artículo";
  $("#item-dialog").showModal();
});
$("#demo-seed").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await api("/api/demo/seed", { method: "POST", body: "{}" });
    await refresh();
    showToast("Ejemplo cargado: compara el CRUD con el historial");
  } catch (error) {
    showToast(error.message, true);
    await refresh().catch(() => {});
  } finally { button.disabled = false; }
});
$(".dialog-close").addEventListener("click", () => $("#item-dialog").close());
$("#cancel-item").addEventListener("click", () => $("#item-dialog").close());
document.querySelectorAll("[data-close-event-dialog]").forEach((button) => {
  button.addEventListener("click", () => $("#event-dialog").close());
});
restoreInventoryView();
refresh().catch((error) => { inventoryBody.innerHTML = `<tr><td colspan="9" class="empty">${escapeHtml(error.message)}</td></tr>`; });
