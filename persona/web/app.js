"use strict";

const $ = id => document.getElementById(id);
const tabs = [...document.querySelectorAll("[data-mode]")];
const inputs = [...document.querySelectorAll("[data-input]")];
const desktopProject = document.querySelector(".aside");
const projectCard = $("project-card");
const mobile = matchMedia("(max-width: 720px)");
const demo = window.personaDemo;
const state = {
  mode: "mask", input: "text", file: null, review: null, extra: [],
  result: null, last: null, busy: false, closed: false, formats: [], pdfOutput: false, pdfSetup: "",
};
const limit = 20 * 1024 * 1024;
const types = {
  txt: "text/plain;charset=utf-8",
  md: "text/markdown;charset=utf-8",
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
};

function node(tag, value) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  return element;
}

function localTransport() {
  let token = location.hash.slice(1);
  if (token) history.replaceState(null, "", "/");
  sessionStorage.removeItem("persona-local-session"); // Clean a token left by older versions in this tab.
  let lockTimer;
  return async (operation, payload) => {
    clearTimeout(lockTimer);
    let response;
    try {
      response = await fetch("/api/" + operation, {
        method: "POST",
        headers: {"Content-Type": "application/json", Authorization: "Bearer " + token},
        body: JSON.stringify(payload),
        cache: "no-store",
      });
    } catch (error) {
      token = "";
      lockScreen();
      throw error;
    }
    const data = await response.json();
    if (operation === "close" || response.status === 403) {
      token = "";
      lockScreen();
    } else {
      lockTimer = setTimeout(() => {
        token = "";
        lockScreen();
      }, 300_000);
    }
    if (!response.ok) {
      const error = new Error(data.error);
      error.status = response.status;
      throw error;
    }
    return data;
  };
}

const request = demo ? demo.request : localTransport();

function positionProject() {
  if (mobile.matches) $("mobile-project").append(projectCard);
  else desktopProject.prepend(projectCard);
}

function showFeedback(message, kind = "error") {
  const box = $("feedback");
  box.className = "notice " + kind;
  box.textContent = message;
  box.hidden = !message;
}

function failure(error) {
  showFeedback(error instanceof TypeError ? "Persona non risponde. Riapri l’app e riprova." : error.message);
}

function show(panel) {
  for (const id of ["entry", "review", "result"]) $(id).hidden = id !== panel;
  if (panel === "review") $("review-heading").focus();
  if (panel === "result") $("result-heading").focus();
}

function resetReview() {
  state.review = null;
  state.result = null;
  state.extra = [];
  $("manual").value = "";
  $("manual-values").hidden = true;
  $("manual-details").open = false;
  $("preview").textContent = "";
  $("detections").replaceChildren();
  $("diagnostics").replaceChildren();
  $("review-warnings").replaceChildren();
  show("entry");
  showFeedback("");
}

function clearPasswords() {
  for (const id of ["password", "new-password", "repeat-password"]) $(id).value = "";
}

function lockScreen() {
  state.closed = true;
  state.last = null;
  state.file = null;
  clearPasswords();
  for (const id of ["input-text", "input-file", "reference-file"]) $(id).value = "";
  if ($("new-dialog").open) $("new-dialog").close();
  resetReview();
  waiting(false);
  showFeedback("Persona è bloccata. Riaprila dal launcher per continuare.", "success");
}

function useProjects(data, selected = $("project").value) {
  const choices = data.projects.map(name => new Option(name, name));
  $("project").replaceChildren(new Option(choices.length ? "Scegli un progetto" : "Crea il tuo primo progetto", ""), ...choices);
  $("project").value = data.projects.includes(selected) ? selected : "";
  $("vault-path").textContent = data.location;
  state.formats = data.formats;
  state.pdfOutput = data.pdfOutput === true;
  state.pdfSetup = data.pdfSetup ?? "";
  const accept = state.formats.map(format => "." + format.toLowerCase()).join(",");
  $("input-file").accept = $("reference-file").accept = accept;
  updateFormats();
}

function updateFormats() {
  const extension = file => file.name.split(".").at(-1).toLowerCase();
  const file = state.input === "file" && state.file;
  const isPdf = file && extension(file) === "pdf";
  const isMaskingPdf = isPdf && state.mode === "mask";
  $("pdf-format").hidden = !(state.pdfOutput && isMaskingPdf);
  $("pdf-setup").hidden = !(isPdf && !state.pdfOutput && state.pdfSetup);
  $("pdf-setup").textContent = $("pdf-setup").hidden ? "" : state.pdfSetup;
  const output = !file || (isMaskingPdf && !wantsPdfOutput()) ? "TXT" : extension(file).toUpperCase();
  const formats = state.formats.map(format => format === "PDF" ? "PDF con testo" : format).join(", ");
  $("formats").textContent = formats
    ? `File supportati · ${formats}. Risultato ${output}.`
    : `Risultato ${output}.`;
}

function wantsPdfOutput() {
  return !$("pdf-format").hidden && $("pdf-output").value === "pdf";
}

function setMode(mode) {
  state.mode = mode;
  for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.mode === mode));
  const mask = mode === "mask";
  $("heading").textContent = mask ? "Maschera un documento" : "Ripristina una risposta";
  $("subtitle").textContent = mask
    ? "Rivedi i dati rilevati prima di preparare il documento da condividere."
    : "Sostituisci i segnaposto della risposta con i valori del progetto.";
  $("source-label").textContent = mask ? "Documento da mascherare" : "Risposta dell’AI";
  $("input-text").placeholder = mask ? "Incolla qui il testo…" : "Incolla qui la risposta dell’AI…";
  $("start").replaceChildren(document.createTextNode(mask ? "Analizza documento " : "Ripristina risposta "), node("span", "→"));
  $("start").lastChild.setAttribute("aria-hidden", "true");
  $("input-text").value = "";
  $("reference-file").value = "";
  $("comparison").hidden = mask;
  $("comparison").open = false;
  clearSource();
  setInput("text");
  updateReference();
  resetReview();
}

function setInput(kind) {
  state.input = kind;
  for (const button of inputs) button.setAttribute("aria-pressed", String(button.dataset.input === kind));
  $("input-text").hidden = kind !== "text";
  $("drop").hidden = kind !== "file";
  $("source-label").htmlFor = kind === "text" ? "input-text" : "choose";
  updateFormats();
}

function clearSource() {
  state.file = null;
  $("input-file").value = "";
  $("pdf-output").value = "pdf";
  $("file-name").textContent = "Nessun file selezionato";
  $("remove").hidden = true;
}

function checkFile(file) {
  const suffix = file.name.includes(".") && file.name.split(".").at(-1).toUpperCase();
  if (!state.formats.includes(suffix)) {
    throw new Error(`Formato non supportato (${file.name}). Scegli un file ${state.formats.join(", ")}.`);
  }
  if (file.size > limit) throw new Error("Il limite per ogni documento è 20 MB.");
}

function selectFile(file) {
  if (!file) return;
  setInput("file");
  clearSource();
  showFeedback("");
  try {
    checkFile(file);
    state.file = file;
    $("file-name").textContent = file.name;
    $("remove").hidden = false;
  } catch (error) {
    showFeedback(error.message);
  }
  updateFormats();
}

function filePayload(file) {
  checkFile(file);
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve({name: file.name, data: String(reader.result).split(",")[1]});
    reader.onerror = () => reject(new Error("Impossibile leggere il file selezionato."));
    reader.readAsDataURL(file);
  });
}

function updateReference() {
  const last = state.last && state.last.project === $("project").value;
  $("last-reference").hidden = !last;
  $("last-reference").textContent = last
    ? "Il confronto usa l’ultimo risultato mascherato in questa sessione. Puoi sostituirlo con un altro file."
    : "";
}

async function operationPayload() {
  const project = $("project").value;
  const password = $("password").value;
  if (!demo) $("password").value = "";
  if (!project) throw new Error("Scegli un progetto o creane uno.");
  if (!password) throw new Error("Inserisci la password del vault.");
  if (state.input === "file" && !state.file) throw new Error("Scegli un file da elaborare.");
  const text = $("input-text").value;
  if (state.input === "text" && !text.trim()) throw new Error("Incolla il testo da elaborare.");
  const input = state.input === "file" ? await filePayload(state.file) : {text};
  return wantsPdfOutput() ? {project, password, input, pdfOutput: true} : {project, password, input};
}

function waiting(active, message = "") {
  state.busy = active;
  $("operation").disabled = active || state.closed;
  $("project").disabled = $("password").disabled = $("new").disabled = active || state.closed;
  $("scenario").disabled = active;
  $("close").disabled = active || state.closed;
  for (const tab of tabs) tab.disabled = active || state.closed;
  $("waiting").hidden = !active;
  $("waiting-text").textContent = message;
  if (active && !showing($("waiting"))) $("waiting").scrollIntoView({block: "nearest"});
}

function showing(element) {
  const {top, bottom} = element.getBoundingClientRect();
  return top >= 0 && bottom <= innerHeight;
}

async function work(message, fn) {
  if (state.busy || state.closed) return;
  waiting(true, message);
  showFeedback("");
  try {
    await fn();
  } catch (error) {
    failure(error);
    if (!showing($("feedback"))) $("feedback").scrollIntoView({block: "nearest"});
  } finally {
    waiting(false);
    if (!$("review").hidden) $("review-heading").focus({preventScroll: true});
    if (!$("result").hidden) $("result-heading").focus({preventScroll: true});
  }
}

function reviewWarnings(element, warnings) {
  element.replaceChildren(...warnings.map(value => node("li", value)));
  element.hidden = warnings.length === 0;
}

function excludedItems() {
  return [...$("detections").querySelectorAll("input:not(:checked)")];
}

function updateRisk() {
  $("accept-risk").hidden = excludedItems().length === 0;
  $("approve-visible").checked = false;
}

function displayReview(data, previous = new Set()) {
  state.review = data;
  reviewWarnings($("review-warnings"), data.warnings);
  const items = data.groups.map((group, index) => {
    const label = node("label");
    label.className = "detection";
    const checkbox = node("input");
    checkbox.type = "checkbox";
    checkbox.value = String(index);
    checkbox.checked = !previous.has(group.text);
    checkbox.addEventListener("change", () => {
      for (const [otherIndex, other] of data.groups.entries()) {
        if (other.text === group.text) $("detections").children[otherIndex].firstChild.checked = checkbox.checked;
      }
      updateRisk();
    });
    const body = node("div");
    body.append(node("strong", group.text), node("span", `${group.kind} · ${group.count} occorrenz${group.count === 1 ? "a" : "e"}`));
    for (const context of group.contexts) body.append(node("small", context));
    label.append(checkbox, body);
    return label;
  });
  $("detections").replaceChildren(...(items.length ? items : [node("p", "Nessun valore rilevato. Puoi aggiungere un valore a mano.")]));
  $("manual-values").textContent = state.extra.join(" · ");
  $("manual-values").hidden = state.extra.length === 0;
  updateRisk();
  show("review");
}

function diagnose(label, entries) {
  if (entries.length === 0) return;
  const container = node("div");
  container.className = "notice warning";
  const values = node("ul");
  for (const entry of [...new Set(entries)]) values.append(node("li", entry));
  container.append(node("strong", label), values);
  $("diagnostics").append(container);
}

function displayResult(result) {
  state.result = result;
  const ext = result.name.split(".").at(-1).toUpperCase();
  $("result-heading").textContent = state.mode === "mask" ? "Documento mascherato" : "Risposta ripristinata";
  $("output-type").textContent = ext;
  const operation = state.mode === "mask" ? "mascherat" : "ripristinat";
  const endings = result.count === 1 ? `valore ${operation}o` : `valori ${operation}i`;
  $("result-summary").textContent = `${result.count} ${endings}. ${result.name}`;
  $("diagnostics").replaceChildren();
  if (state.mode === "mask") {
    diagnose("Valori lasciati visibili", result.excluded ? [`${result.excluded} valori esclusi durante la revisione.`] : []);
    diagnose("Elementi da controllare", result.warnings);
  } else {
    diagnose("Segnaposto alterati e recuperati", result.altered.map(([raw, canonical]) => `${raw} → ${canonical}`));
    diagnose("Segnaposto sconosciuti, lasciati nel risultato", result.unknown);
    diagnose("Segnaposto assenti dal documento inviato, lasciati nel risultato", result.unexpected);
    diagnose("Segnaposto mancanti rispetto al documento inviato", result.missing);
    diagnose("Confronto dei mancanti", result.compared ? [] : ["Aggiungi il documento inviato all’AI per poterli rilevare."]);
    diagnose("Elementi da controllare", result.warnings);
  }
  $("preview").textContent = result.text ?? "";
  $("preview").hidden = $("copy").hidden = result.text === null;
  $("download").textContent = `Scarica ${ext}`;
  show("result");
}

async function start() {
  const payload = await operationPayload();
  if (state.mode === "mask") {
    displayReview(await request("review", {...payload, extra: state.extra}));
    return;
  }
  const reference = $("reference-file").files[0];
  const last = state.last?.project === payload.project ? state.last.input : null;
  payload.sent = reference ? await filePayload(reference) : last;
  displayResult(await request("restore", payload));
}

async function mask() {
  const exclude = excludedItems().map(input => Number(input.value));
  if (exclude.length && !$("approve-visible").checked) {
    throw new Error("Conferma i valori da lasciare visibili oppure selezionali di nuovo.");
  }
  const payload = await operationPayload();
  const result = await request("mask", {...payload, review: state.review.review, extra: state.extra, exclude});
  if (result.blocked) {
    reviewWarnings($("review-warnings"), result.warnings);
    showFeedback(`Risultato bloccato dai controlli. Sono ancora presenti: ${result.leaks.join(", ")}.`);
    $("feedback").scrollIntoView({block: "nearest"});
    return;
  }
  state.last = {project: payload.project, input: result.data ? {name: result.name, data: result.data} : {text: result.text}};
  displayResult(result);
}

async function addValue() {
  const term = $("manual").value.trim();
  if (!term) throw new Error("Inserisci il valore da cercare.");
  if (state.extra.includes(term)) throw new Error("Questo valore è già stato cercato.");
  const previous = new Set(excludedItems().map(input => state.review.groups[Number(input.value)].text));
  const payload = await operationPayload();
  const extra = [...state.extra, term];
  const result = await request("review", {...payload, extra});
  state.extra = extra;
  $("manual").value = "";
  displayReview(result, previous);
  if (!result.groups.some(group => group.text.toLocaleLowerCase() === term.toLocaleLowerCase())) {
    showFeedback("Il valore non compare tra i rilevamenti. Controlla il testo o le corrispondenze già presenti.", "warning");
  }
}

for (const tab of tabs) {
  tab.addEventListener("click", () => {
    if (tab.dataset.mode !== state.mode) setMode(tab.dataset.mode);
  });
}
for (const button of inputs) button.addEventListener("click", () => { setInput(button.dataset.input); showFeedback(""); });
$("project").addEventListener("change", () => {
  $("password").value = "";
  updateReference();
  resetReview();
});
$("password").addEventListener("change", () => showFeedback(""));
$("flow").addEventListener("submit", event => {
  event.preventDefault();
  if (!$("entry").hidden) work(state.mode === "mask" ? "Analisi del documento…" : "Ripristino in corso…", start);
});
$("confirm").addEventListener("click", () => work("Mascheramento e controlli in corso…", mask));
$("add-value").addEventListener("click", () => work("Cerco il valore nel documento…", addValue));
$("manual").addEventListener("keydown", event => {
  if (event.key === "Enter") { event.preventDefault(); $("add-value").click(); }
});
$("choose").addEventListener("click", () => $("input-file").click());
$("input-file").addEventListener("change", () => selectFile($("input-file").files[0]));
$("pdf-output").addEventListener("change", () => { updateFormats(); showFeedback(""); });
$("remove").addEventListener("click", () => { clearSource(); showFeedback(""); updateFormats(); });
$("reference-file").addEventListener("change", () => {
  const reference = $("reference-file").files[0];
  showFeedback("");
  if (!reference) return;
  try { checkFile(reference); }
  catch (error) { $("reference-file").value = ""; showFeedback(error.message); }
});
for (const type of ["dragover", "drop"]) {
  window.addEventListener(type, event => {
    if (event.dataTransfer.types.includes("Files")) event.preventDefault();
  });
}
const dropTarget = $("entry");
dropTarget.addEventListener("dragover", event => {
  if (state.busy || !event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "copy";
  dropTarget.classList.add("dragging");
  $("drop").classList.add("dragging");
});
dropTarget.addEventListener("dragleave", event => {
  if (!dropTarget.contains(event.relatedTarget)) clearDrag();
});
function clearDrag() {
  dropTarget.classList.remove("dragging");
  $("drop").classList.remove("dragging");
}
dropTarget.addEventListener("drop", event => {
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  clearDrag();
  if (state.busy || state.closed) return;
  if (event.dataTransfer.files.length > 1) showFeedback("Trascina un solo file alla volta.");
  else selectFile(event.dataTransfer.files[0]);
});
for (const id of ["back", "again"]) $(id).addEventListener("click", resetReview);

$("copy").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(state.result.text);
    showFeedback("Testo copiato.", "success");
  } catch {
    const selection = getSelection();
    const range = document.createRange();
    range.selectNodeContents($("preview"));
    selection.removeAllRanges();
    selection.addRange(range);
    showFeedback("Testo selezionato. Usa il comando Copia del dispositivo.", "warning");
  }
});

$("download").addEventListener("click", () => {
  const result = state.result;
  const bytes = result.data ? Uint8Array.from(atob(result.data), character => character.charCodeAt(0)) : result.text;
  const url = URL.createObjectURL(new Blob([bytes], {type: types[result.name.split(".").at(-1)]}));
  const link = node("a");
  link.href = url;
  link.download = result.name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  $("announcement").textContent = "Download avviato.";
});

const dialog = $("new-dialog");
$("new").addEventListener("click", () => {
  $("new-form").reset();
  $("create-feedback").hidden = true;
  dialog.showModal();
});
$("cancel").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => $("new-form").reset());
$("new-form").addEventListener("submit", async event => {
  event.preventDefault();
  const project = $("new-name").value.trim();
  const password = $("new-password").value;
  const feedback = $("create-feedback");
  feedback.hidden = true;
  if (password !== $("repeat-password").value) {
    feedback.textContent = "Le password non coincidono.";
    feedback.hidden = false;
    return;
  }
  $("create").disabled = $("cancel").disabled = true;
  $("create").textContent = "Creazione…";
  waiting(true, "Creazione del vault cifrato…");
  try {
    const data = await request("create", {project, password});
    useProjects(data, project);
    dialog.close();
    updateReference();
    resetReview();
  } catch (error) {
    feedback.textContent = error.message;
    feedback.hidden = false;
  } finally {
    clearPasswords();
    $("create").disabled = $("cancel").disabled = false;
    $("create").textContent = "Crea progetto";
    waiting(false);
  }
});
dialog.addEventListener("cancel", event => { if (state.busy) event.preventDefault(); });
dialog.addEventListener("close", clearPasswords);
window.addEventListener("pagehide", clearPasswords);

$("close").addEventListener("click", () => work("Chiusura di Persona…", async () => {
  try {
    await request("close", {});
  } finally {
    lockScreen();
  }
}));

function setDemoScenario(scenario) {
  if (state.busy) return;
  demo.scenario = scenario;
  state.last = null;
  setMode(scenario === "restore" ? "restore" : "mask");
  $("project").value = demo.project;
  $("password").value = demo.password;
  if (scenario === "restore") {
    $("input-text").value = demo.answer;
    state.last = {project: demo.project, input: {text: demo.sent}};
    updateReference();
  } else if (scenario === "format") {
    selectFile(new File(["Esempio"], "preventivo.doc"));
  } else {
    $("input-text").value = demo.source;
  }
}

mobile.addEventListener("change", positionProject);
positionProject();
setMode("mask");
if (demo) {
  $("demo").hidden = false;
  $("close").hidden = true;
  $("scenario").addEventListener("change", () => setDemoScenario($("scenario").value));
}

async function initialize() {
  waiting(true, "Caricamento dei progetti…");
  try {
    useProjects(await request("projects", {}));
    waiting(false);
    if (demo) setDemoScenario("mask");
  } catch (error) {
    state.closed = true;
    waiting(false);
    failure(error);
  }
}

initialize();
