"use strict";

const demoVaults = new Map([["Studio Cedro", {
  password: "esempio",
  entries: new Map([
    ["[PERSONA_1]", "Lucia Serra"],
    ["[EMAIL_1]", "lucia@example.test"],
    ["[AZIENDA_1]", "Officina Cedro S.r.l."],
  ]),
}]]);
const demoFields = [
  ["PERSONA", "Lucia Serra"],
  ["EMAIL", "lucia@example.test"],
  ["AZIENDA", "Officina Cedro S.r.l."],
];
const demoFormats = ["TXT", "MD", "DOCX", "XLSX", "PDF"];

function demoProjects() {
  return {projects: [...demoVaults.keys()], location: "C:\\Utenti\\Esempio\\.persona\\projects", formats: demoFormats};
}

function demoText(input, fallback) {
  if (input.text !== undefined) return input.text;
  const extension = input.name.split(".").at(-1).toLowerCase();
  if (!["txt", "md"].includes(extension)) return fallback;
  return new TextDecoder().decode(Uint8Array.from(atob(input.data), character => character.charCodeAt(0)));
}

function demoOutput(input, name) {
  return name + (input.name?.toLowerCase().endsWith(".md") ? ".md" : ".txt");
}

window.personaDemo = {
  scenario: "mask",
  project: "Studio Cedro",
  password: "esempio",
  source: "Buongiorno Lucia Serra,\n\nil preventivo per Officina Cedro S.r.l. è pronto. Puoi rispondere a lucia@example.test per fissare la consegna.",
  sent: "Il preventivo per [AZIENDA_1] è pronto. Contatti: [PERSONA_1], [EMAIL_1].",
  answer: "Il preventivo per [AZIENDA_1] è pronto.\nScrivi a [email_1] e inoltra una copia a [EMAIL_8].",
  async request(operation, payload) {
    await new Promise(resolve => setTimeout(resolve, operation === "projects" ? 0 : 650));
    if (operation === "projects") return demoProjects();
    if (operation === "create") {
      if (!payload.project) throw new Error("Inserisci un nome per il progetto.");
      if (demoVaults.has(payload.project)) throw new Error("Esiste già un progetto con questo nome.");
      demoVaults.set(payload.project, {password: payload.password, entries: new Map()});
      return demoProjects();
    }
    const project = demoVaults.get(payload.project);
    if (!project || project.password !== payload.password) throw new Error("La password del progetto di esempio non coincide.");

    const restoring = operation === "restore";
    let text = demoText(payload.input, restoring ? thisDemo().answer : thisDemo().source);
    const warnings = payload.input.name && !/\.(txt|md)$/i.test(payload.input.name)
      ? ["Simulazione con dati sintetici. Il mockup mostra un risultato TXT per questo file."] : [];
    if (restoring) {
      const altered = [];
      const unknown = [];
      const unexpected = [];
      const sent = payload.sent ? demoText(payload.sent, thisDemo().sent) : "";
      const expected = new Set(sent.match(/\[[A-Z]+_\d+\]/g) || []);
      const found = new Set();
      let count = 0;
      text = text.replace(/\[([a-z]+_\d+)\]/gi, original => {
        const canonical = original.toUpperCase();
        if (!project.entries.has(canonical)) {
          unknown.push(original);
          return original;
        }
        if (payload.sent && !expected.has(canonical)) {
          unexpected.push(original);
          return original;
        }
        found.add(canonical);
        count += 1;
        if (canonical !== original) altered.push([original, canonical]);
        return project.entries.get(canonical);
      });
      return {
        name: demoOutput(payload.input, "risposta-ripristinata"), text, count, altered, unknown, unexpected, warnings,
        compared: Boolean(payload.sent), missing: [...expected].filter(placeholder => !found.has(placeholder)),
      };
    }

    const extraFields = payload.extra.map(term => ["ALTRO", term]);
    const groups = [...new Map([...demoFields, ...extraFields].map(item => [item[1], item])).values()]
      .map(([kind, value]) => {
        const start = text.indexOf(value);
        return {
          kind, text: value, count: text.split(value).length - 1,
          contexts: start < 0 ? [] : [`…${text.slice(Math.max(start - 22, 0), start)}«${value}»${text.slice(start + value.length, start + value.length + 22)}…`],
        };
      }).filter(group => group.count > 0);
    if (operation === "review") return {groups, warnings, review: "demo"};
    if (thisDemo().scenario === "blocked" && !payload.extra.includes("preventivo")) {
      return {blocked: true, leaks: ["preventivo"], warnings};
    }
    let count = 0;
    for (const [index, group] of groups.entries()) {
      if (payload.exclude.includes(index)) continue;
      const previous = [...project.entries].find(([, value]) => value === group.text);
      const next = [...project.entries.keys()].filter(key => key.startsWith(`[${group.kind}_`)).length + 1;
      const placeholder = previous?.[0] ?? `[${group.kind}_${next}]`;
      project.entries.set(placeholder, group.text);
      text = text.replaceAll(group.text, placeholder);
      count += group.count;
    }
    return {
      name: demoOutput(payload.input, "documento-mascherato"), text, count, excluded: payload.exclude.length, warnings,
    };
  },
};

function thisDemo() {
  return window.personaDemo;
}
