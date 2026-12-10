const $ = (selector) => document.querySelector(selector);
const inventoryBody = $("#inventory-body");
const historyList = $("#history-list");
let items = [];
let toastTimer;
let historyCursor = null;
let historySearchTimer;
let historyRequestId = 0;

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

function showToast(message, isError = false) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("toast-error", isError);
  toast.classList.add("toast-visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("toast-visible"), 3200);
}

function optionsMarkup(selected = "") {
  return `<option value="">Selecciona un artículo</option>${items.map((item) =>
    `<option value="${item.id}" ${String(item.id) === String(selected) ? "selected" : ""}>${escapeHtml(item.name)} · ${escapeHtml(item.sku)}</option>`
  ).join("")}`;
}

function renderItems() {
  $("#item-count").textContent = items.length;
  $("#demo-seed").hidden = items.length > 0;
  const differenceCount = items.filter((item) => item.crud_stock !== item.event_stock).length;
  $("#difference-count").textContent = differenceCount;
  $("#difference-note").textContent = `de ${items.length} artículo${items.length === 1 ? "" : "s"}`;
  $("#difference-card").classList.toggle("difference-alert", differenceCount > 0);
  const selects = [...document.querySelectorAll(".item-select"), $("#movement-item")];
  const selected = selects.map((select) => select.value);
  selects.forEach((select, index) => { select.innerHTML = optionsMarkup(selected[index]); });
  const filter = $("#history-filter");
  const previous = filter.value;
  filter.innerHTML = `<option value="">Todos los artículos</option>${items.map((item) =>
    `<option value="${item.id}">${escapeHtml(item.name)} · ${escapeHtml(item.sku)}</option>`
  ).join("")}`;
  filter.value = previous;
  updateExportLink();

  if (!items.length) {
    inventoryBody.innerHTML = '<tr><td colspan="7" class="empty">Aún no hay artículos. Crea uno para empezar.</td></tr>';
    return;
  }
  inventoryBody.innerHTML = items.map((item) => `
    <tr>
      <td class="name-cell"><span class="item-avatar">${escapeHtml(item.name.trim().charAt(0).toUpperCase())}</span><strong>${escapeHtml(item.name)}</strong></td>
      <td><span class="sku">${escapeHtml(item.sku)}</span></td>
      <td><div class="crud-control"><input data-crud-stock="${item.id}" type="number" min="0" step="1" value="${item.crud_stock}" aria-label="Stock CRUD de ${escapeHtml(item.name)}"></div></td>
      <td><span class="stock-pill">${item.event_stock}<small> uds.</small></span></td>
      <td><span class="difference-pill ${item.crud_stock === item.event_stock ? "same" : item.crud_stock > item.event_stock ? "positive" : "negative"}" title="CRUD menos eventos">${item.crud_stock > item.event_stock ? "+" : ""}${item.crud_stock - item.event_stock}</span></td>
      <td><span class="version">v${item.version}</span></td>
      <td><button class="row-action" data-correct="${item.id}" title="Ajustar stock">↗</button></td>
    </tr>`).join("");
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

function eventLabel(event) {
  if (event.event_type === "RECEIPT") return { label: "Entrada", sign: "+", kind: "receipt" };
  if (event.event_type === "CONSUMPTION") return { label: "Consumo", sign: "−", kind: "consumption" };
  return { label: "Ajuste", sign: event.quantity > 0 ? "+" : "−", kind: "adjustment" };
}

function renderEvent(event) {
  const meta = eventLabel(event);
  const date = new Date(event.occurred_at).toLocaleString("es-ES", { dateStyle: "medium", timeStyle: "short" });
  return `<article class="event-row">
    <span class="event-symbol ${meta.kind}">${meta.sign}</span>
    <div class="event-main"><strong>${meta.label} <span>${escapeHtml(event.item_name)}</span> <span class="event-version" title="Versión del artículo / formato del evento">v${event.version} · f${event.schema_version}</span></strong><small>${escapeHtml(event.sku)} · ${escapeHtml(event.reason)}</small><small class="event-balance">Saldo: ${event.stock_before} → ${event.stock_after} uds.</small><small class="event-id-row">UUID ${escapeHtml(event.event_id.slice(0, 8))}… <button class="event-id-copy" type="button" data-copy-event-id="${escapeHtml(event.event_id)}" aria-label="Copiar UUID del evento">Copiar</button></small></div>
    <time>${date}</time><strong class="event-quantity ${meta.kind}">${meta.sign}${Math.abs(event.quantity)} <small>uds.</small></strong>
  </article>`;
}

async function loadHistory({ append = false } = {}) {
  const itemId = $("#history-filter").value;
  const eventType = $("#event-type-filter").value;
  const searchTerm = $("#history-search").value.trim();
  const fromDate = $("#history-from").value;
  const toDate = $("#history-to").value;
  const params = new URLSearchParams({ limit: "50" });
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
  $("#history-result-count").textContent = hasFilters
    ? `${matchingCount} coincidencia${matchingCount === 1 ? "" : "s"}`
    : `${matchingCount} movimiento${matchingCount === 1 ? "" : "s"}`;
  if (!events.length) {
    if (!append) {
      const emptyMessage = hasFilters
        ? "No hay movimientos que coincidan con los filtros."
        : "Todavía no hay movimientos. Registra una entrada o un consumo.";
      historyList.innerHTML = `<div class="empty">${emptyMessage}</div>`;
    }
    $("#history-more").hidden = true;
    return;
  }
  const markup = events.map(renderEvent).join("");
  if (append) historyList.insertAdjacentHTML("beforeend", markup);
  else historyList.innerHTML = markup;
  historyCursor = nextBeforeId;
  $("#history-more").hidden = !hasMore;
}

async function refresh() {
  const [{ items: result }, projection] = await Promise.all([
    api("/api/items"),
    api("/api/projection/status"),
  ]);
  items = result;
  const projectionCard = $("#projection-card");
  projectionCard.classList.toggle("projection-alert", !projection.consistent);
  $("#projection-status").textContent = projection.consistent
    ? "Al día"
    : `${projection.mismatch_count} divergencia${projection.mismatch_count === 1 ? "" : "s"}`;
  $("#projection-note").textContent = projection.consistent
    ? `${projection.items_checked} artículo${projection.items_checked === 1 ? "" : "s"} comparado${projection.items_checked === 1 ? "" : "s"} con los eventos`
    : "el stock proyectado no coincide con el registro";
  const warning = $("#projection-warning");
  warning.hidden = projection.consistent;
  if (!projection.consistent) {
    const details = projection.mismatches.slice(0, 3).map((item) =>
      `${item.name}: stock ${item.projected_stock ?? "sin proyección"}/${item.replayed_stock}, versión ${item.projected_version ?? "—"}/${item.replayed_version}`
    );
    const remaining = projection.mismatch_count - details.length;
    $("#projection-warning-text").textContent = `Divergencias de proyección: ${details.join(" · ")}${remaining > 0 ? ` · y ${remaining} más` : ""}.`;
  }
  renderItems();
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
    await api(pathFor(formData), { method: "POST", body: JSON.stringify(body) });
    form.reset();
    delete form.dataset.eventId;
    if (form === $("#item-form")) $("#item-dialog").close();
    try {
      await refresh();
      showToast(successMessage);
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
  submitForm(event.currentTarget, () => "/api/items",
    (form) => ({ sku: form.get("sku"), name: form.get("name") }), "Artículo creado");
});

inventoryBody.addEventListener("change", async (event) => {
  const input = event.target.closest("[data-crud-stock]");
  if (!input) return;
  const item = items.find((row) => row.id === Number(input.dataset.crudStock));
  const stock = Number(input.value);
  if (input.value.trim() === "" || !Number.isSafeInteger(stock) || stock < 0) {
    input.value = item.crud_stock;
    showToast("El stock CRUD debe ser un entero igual o mayor que cero", true);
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
  const correctButton = event.target.closest("[data-correct]");
  if (!correctButton) return;
  try {
    $("#correction-form").elements.item_id.value = correctButton.dataset.correct;
    $("#correction-form").elements.target_stock.focus();
    $("#correction-form").scrollIntoView({ behavior: "smooth", block: "center" });
  } catch (error) { showToast(error.message, true); }
});

function updateHistoryFilters() {
  historyCursor = null;
  $("#history-more").hidden = true;
  updateExportLink();
  loadHistory().catch((error) => showToast(error.message, true));
}
$("#history-filter").addEventListener("change", updateHistoryFilters);
$("#event-type-filter").addEventListener("change", updateHistoryFilters);
$("#history-from").addEventListener("change", updateHistoryFilters);
$("#history-to").addEventListener("change", updateHistoryFilters);
$("#history-search").addEventListener("input", () => {
  historyRequestId += 1;
  historyCursor = null;
  $("#history-more").hidden = true;
  updateExportLink();
  clearTimeout(historySearchTimer);
  historySearchTimer = setTimeout(updateHistoryFilters, 250);
});
historyList.addEventListener("click", (event) => {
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

$("#new-item-button").addEventListener("click", () => $("#item-dialog").showModal());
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
refresh().catch((error) => { inventoryBody.innerHTML = `<tr><td colspan="7" class="empty">${escapeHtml(error.message)}</td></tr>`; });
