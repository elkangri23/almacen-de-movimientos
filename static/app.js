const $ = (selector) => document.querySelector(selector);
const inventoryBody = $("#inventory-body");
const historyList = $("#history-list");
let items = [];
let toastTimer;
let historyCursor = null;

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
    inventoryBody.innerHTML = '<tr><td colspan="6" class="empty">Aún no hay artículos. Crea uno para empezar.</td></tr>';
    return;
  }
  inventoryBody.innerHTML = items.map((item) => `
    <tr>
      <td class="name-cell"><span class="item-avatar">${escapeHtml(item.name.trim().charAt(0).toUpperCase())}</span><strong>${escapeHtml(item.name)}</strong></td>
      <td><span class="sku">${escapeHtml(item.sku)}</span></td>
      <td><div class="crud-control"><button data-crud="${item.id}" data-step="-1" aria-label="Reducir stock CRUD">−</button><strong>${item.crud_stock}</strong><button data-crud="${item.id}" data-step="1" aria-label="Aumentar stock CRUD">+</button></div></td>
      <td><span class="stock-pill">${item.event_stock}<small> uds.</small></span></td>
      <td><span class="version">v${item.version}</span></td>
      <td><button class="row-action" data-correct="${item.id}" title="Ajustar stock">↗</button></td>
    </tr>`).join("");
}

function updateExportLink() {
  const itemId = $("#history-filter").value;
  $("#export-csv").href = itemId
    ? `/api/events/export.csv?item_id=${encodeURIComponent(itemId)}`
    : "/api/events/export.csv";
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
    <div class="event-main"><strong>${meta.label} <span>${escapeHtml(event.item_name)}</span></strong><small>${escapeHtml(event.sku)} · ${escapeHtml(event.reason)}</small><small class="event-balance">Saldo después: ${event.stock_after} uds.</small></div>
    <time>${date}</time><strong class="event-quantity ${meta.kind}">${meta.sign}${Math.abs(event.quantity)} <small>uds.</small></strong>
  </article>`;
}

async function loadHistory({ append = false } = {}) {
  const itemId = $("#history-filter").value;
  const params = new URLSearchParams({ limit: "50" });
  if (itemId) params.set("item_id", itemId);
  if (append && historyCursor) params.set("before_id", historyCursor);
  const { events, total_count: totalCount, has_more: hasMore, next_before_id: nextBeforeId } = await api(`/api/events?${params}`);
  $("#event-count").textContent = totalCount;
  if (!events.length) {
    if (!append) historyList.innerHTML = '<div class="empty">Todavía no hay movimientos. Registra una entrada o un consumo.</div>';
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

inventoryBody.addEventListener("click", async (event) => {
  const crudButton = event.target.closest("[data-crud]");
  const correctButton = event.target.closest("[data-correct]");
  try {
    if (crudButton) {
      const item = items.find((row) => row.id === Number(crudButton.dataset.crud));
      const stock = item.crud_stock + Number(crudButton.dataset.step);
      if (stock < 0) return showToast("El stock CRUD no puede ser negativo", true);
      await api(`/api/crud/items/${item.id}/stock`, { method: "PATCH", body: JSON.stringify({ stock }) });
      await refresh();
    }
    if (correctButton) {
      $("#correction-form").elements.item_id.value = correctButton.dataset.correct;
      $("#correction-form").elements.target_stock.focus();
      $("#correction-form").scrollIntoView({ behavior: "smooth", block: "center" });
    }
  } catch (error) { showToast(error.message, true); }
});

$("#history-filter").addEventListener("change", () => {
  updateExportLink();
  loadHistory().catch((error) => showToast(error.message, true));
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

$("#new-item-button").addEventListener("click", () => $("#item-dialog").showModal());
$(".dialog-close").addEventListener("click", () => $("#item-dialog").close());
$("#cancel-item").addEventListener("click", () => $("#item-dialog").close());
refresh().catch((error) => { inventoryBody.innerHTML = `<tr><td colspan="6" class="empty">${escapeHtml(error.message)}</td></tr>`; });
