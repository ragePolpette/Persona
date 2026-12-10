"use strict";

const $ = id => document.getElementById(id);
const api = document.querySelector('meta[name="demo-api"]').content;
const state = {examples: [], review: null, request: null, masked: null, restored: null, objectUrl: null};

function element(tag, value) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  return node;
}

async function call(action, body) {
  const options = {credentials: "omit", signal: AbortSignal.timeout(12000)};
  if (body !== undefined) {
    Object.assign(options, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  }
  const response = await fetch(`${api}/api/${action}`, options);
  if (!response.ok) {
    if (response.status < 500 && response.headers.get("content-type")?.includes("application/json")) {
      const error = new Error((await response.json()).error);
      error.status = response.status;
      throw error;
    }
    throw new Error("La demo è temporaneamente indisponibile.");
  }
  return response.json();
}

function show(panel) {
  for (const id of ["review", "masked", "restored"]) $(id).hidden = id !== panel;
  const restoring = panel === "restored";
  $("mask-tab").setAttribute("aria-pressed", String(!restoring));
  $("restore-tab").setAttribute("aria-pressed", String(restoring));
  $("heading").textContent = restoring ? "Ripristina la risposta" : "Maschera un documento";
  $("subtitle").textContent = restoring
    ? "Controlla come Persona riconosce i segnaposto nella risposta."
    : "Rivedi i dati rilevati e scegli quali mascherare.";
  $(panel === "review" ? "heading" : `${panel}-heading`).focus({preventScroll: true});
}

async function run(message, operation) {
  $("waiting-text").textContent = message;
  $("waiting").hidden = false;
  $("error").hidden = $("retry").hidden = true;
  setDisabled(true);
  try {
    await operation();
  } catch (error) {
    $("error").textContent = error instanceof TypeError || error.name === "TimeoutError"
      ? "Il server demo non risponde. Riprova tra poco."
      : error.message;
    $("error").hidden = $("retry").hidden = false;
    $("retry").onclick = error.status === 409
      ? () => run("Analisi dell’esempio…", reviewExample)
      : () => run(message, operation);
  } finally {
    $("waiting").hidden = true;
    setDisabled(false);
  }
}

function setDisabled(waiting) {
  $("example").disabled = waiting || !state.examples.length;
  $("mask-tab").disabled = waiting || !state.review;
  $("restore-tab").disabled = waiting || !state.masked;
  for (const id of ["apply", "next", "edit", "back", "detections"]) $(id).disabled = waiting;
}

function renderPreview(id, data) {
  const container = $(id);
  if (data.text !== undefined) {
    container.replaceChildren(element("pre", data.text));
    return;
  }
  const table = element("table");
  const head = table.createTHead().insertRow();
  const body = table.createTBody();
  for (const label of data.rows[0]) {
    const cell = element("th", label);
    cell.scope = "col";
    head.append(cell);
  }
  for (const row of data.rows.slice(1)) {
    const tableRow = body.insertRow();
    for (const cell of row) tableRow.insertCell().textContent = cell ?? "";
  }
  const frame = element("div");
  frame.className = "demo-table";
  frame.tabIndex = 0;
  frame.append(table);
  container.replaceChildren(frame);
}

function showWarnings(id, warnings) {
  $(id).replaceChildren(...warnings.map(value => element("li", value)));
  $(id).hidden = !warnings.length;
}

function showDiagnostics(groups) {
  const articles = groups.filter(([, items]) => items.length).map(([title, items]) => {
    const section = element("section");
    const list = element("ul");
    section.className = "notice warning";
    list.append(...items.map(item => element("li", item)));
    section.append(element("strong", title), list);
    return section;
  });
  $("diagnostics").replaceChildren(...articles);
}

function clearResult() {
  state.request = state.masked = state.restored = null;
  if (state.objectUrl) URL.revokeObjectURL(state.objectUrl);
  $("download").removeAttribute("href");
  state.objectUrl = null;
}

async function reviewExample() {
  clearResult();
  state.review = null;
  for (const id of ["review", "masked", "restored"]) $(id).hidden = true;
  const example = $("example").value;
  const review = await call("review", {example});
  state.review = review;
  $("format").textContent = state.examples.find(item => item.id === example).format;
  renderPreview("source", review.source);
  showWarnings("review-warnings", review.warnings);
  $("detections").replaceChildren(...review.groups.map((group, index) => {
    const label = element("label");
    label.className = "detection";
    const checkbox = element("input");
    checkbox.type = "checkbox";
    checkbox.checked = true;
    checkbox.value = String(index);
    const description = element("div");
    description.append(element("strong", group.text), element("span", `${group.kind} · ${group.count}`));
    for (const context of group.contexts) description.append(element("small", context));
    label.append(checkbox, description);
    return label;
  }));
  show("review");
}

async function applyMask() {
  clearResult();
  const exclude = Array.from($("detections").querySelectorAll('input:not(:checked)'), input => Number(input.value));
  const request = {example: $("example").value, revision: state.review.revision, exclude};
  const masked = await call("mask", request);
  state.request = request;
  state.masked = masked;
  $("mask-summary").textContent = `${masked.count} sostituzioni. ${masked.excluded} valori lasciati visibili nella revisione.`;
  renderPreview("masked-preview", masked.preview);
  showWarnings("mask-warnings", masked.warnings);
  const bytes = Uint8Array.from(atob(masked.download.data), character => character.charCodeAt(0));
  const type = masked.download.name.endsWith(".xlsx")
    ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    : "text/plain;charset=utf-8";
  state.objectUrl = URL.createObjectURL(new Blob([bytes], {type}));
  $("download").href = state.objectUrl;
  $("download").download = masked.download.name;
  show("masked");
}

async function restore() {
  const result = state.restored ?? await call("restore", state.request);
  state.restored = result;
  $("answer").textContent = result.answer;
  $("restore-summary").textContent = `${result.count} segnaposto ripristinati.`;
  $("restored-preview").textContent = result.text;
  showDiagnostics([
    ["Segnaposto alterati e recuperati", result.altered.map(pair => pair.join(" → "))],
    ["Segnaposto mancanti nella risposta", result.missing],
    ["Segnaposto sconosciuti", result.unknown],
  ]);
  show("restored");
}

$("example").addEventListener("change", () => run("Analisi dell’esempio…", reviewExample));
$("apply").addEventListener("click", () => run("Mascheramento e verifica…", applyMask));
for (const id of ["next", "restore-tab"]) {
  $(id).addEventListener("click", () => run("Ripristino della risposta…", restore));
}
for (const id of ["back", "mask-tab"]) $(id).addEventListener("click", () => show(state.masked ? "masked" : "review"));
$("edit").addEventListener("click", () => {
  clearResult();
  setDisabled(false);
  show("review");
});

run("Caricamento della demo…", async () => {
  const catalog = await call("examples");
  state.examples = catalog.examples;
  $("example").replaceChildren(...state.examples.map(item => new Option(item.title, item.id)));
  await reviewExample();
});
