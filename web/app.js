// Page logic for web/index.html: reads strings.json, runs checkText() on the
// pasted text and draws the table. All text comes from strings.json; the
// language follows ?lang= or the browser setting. No storage, no network
// beyond the page's own files.

import { checkText, TABLES } from "./bio_check.js";
import { viewRows, summarize, fill } from "./view.js";

const $ = (id) => document.getElementById(id);
let S = null;          // strings.json
let lang = null;       // current language block
let last = null;       // last checkText() result

function pickLanguage() {
  const langs = S.languages;
  const fromUrl = new URLSearchParams(location.search).get("lang");
  if (fromUrl && langs[fromUrl]) return fromUrl;
  const nav = (navigator.language || "").slice(0, 2).toLowerCase();
  return langs[nav] ? nav : S.settings.default_language;
}

function applyLanguage(code) {
  const box = $("input");
  if (lang && box.value === lang.example_text) box.value = S.languages[code].example_text;
  lang = S.languages[code];
  document.documentElement.lang = code;
  document.title = lang.title;
  for (const el of document.querySelectorAll("[data-i18n]")) {
    const key = el.dataset.i18n;
    if (el.id === "summary" && last) continue;
    if (lang[key] !== undefined) el.textContent = lang[key];
  }
  for (const el of document.querySelectorAll("[data-i18n-aria]")) el.setAttribute("aria-label", lang[el.dataset.i18nAria]);
  for (const el of document.querySelectorAll("[data-i18n-alt]")) el.setAttribute("alt", lang[el.dataset.i18nAlt]);
  $("video-label").textContent = fill(lang.video_label, { seconds: S.settings.video_seconds });
  for (const b of document.querySelectorAll("[data-lang]")) b.setAttribute("aria-pressed", String(b.dataset.lang === code));
  if (last) render();
}

function cell(tr, label, content, cls) {
  const td = document.createElement("td");
  td.dataset.label = label;
  if (cls) td.className = cls;
  const span = document.createElement("span");
  if (content instanceof Node) span.append(content); else span.textContent = content;
  td.append(span);
  tr.append(td);
}

function stack(items) {
  const frag = document.createDocumentFragment();
  items.forEach((t, i) => {
    if (i) frag.append(document.createElement("br"));
    frag.append(t);
  });
  return frag;
}

function render() {
  const rows = viewRows(last, lang, TABLES);
  const sum = summarize(rows);
  $("summary").textContent = sum.words === 0 ? lang.empty
    : fill(sum.hit ? lang.summary : lang.summary_clean, sum);

  const hide = $("hide-clean").checked;
  const shown = rows.filter((r) => !hide || r.phantoms.length);
  const max = S.settings.max_rows;
  const body = $("rows");
  body.replaceChildren();
  for (const r of shown.slice(0, max)) {
    const tr = document.createElement("tr");
    if (!r.phantoms.length) tr.className = "clean";
    cell(tr, lang.line, String(r.line), "num");
    cell(tr, lang.word, r.word, "mono");
    cell(tr, lang.instruction, r.name, "mono");
    if (r.phantoms.length) {
      cell(tr, lang.field, stack(r.phantoms.map((p) => p.field)), "mono");
      cell(tr, lang.register, stack(r.phantoms.map((p) => `${p.reg} ${p.regName}`)));
      cell(tr, lang.effect, stack(r.phantoms.map((p) => p.mechanism)));
    } else {
      cell(tr, lang.field, lang.clean, "muted");
      cell(tr, lang.register, "", "empty");
      cell(tr, lang.effect, "", "empty");
    }
    const badge = document.createElement("span");
    badge.className = `badge ${r.official}`;
    badge.textContent = lang[`official_${r.official}`];
    cell(tr, lang.official, badge);
    body.append(tr);
  }
  $("table").hidden = shown.length === 0;
  const trunc = $("truncated");
  trunc.hidden = shown.length <= max;
  if (!trunc.hidden) trunc.textContent = fill(lang.truncated, { shown: max, total: shown.length });

  const list = $("skipped-list");
  list.replaceChildren();
  for (const s of last.skipped) {
    const li = document.createElement("li");
    li.textContent = `${s.line}: ${s.text}`;
    list.append(li);
  }
  $("skipped").hidden = last.skipped.length === 0;
}

function run() {
  last = checkText($("input").value);
  render();
}

async function start() {
  S = await (await fetch("strings.json")).json();
  $("errata-link").href = S.settings.errata_map_url;
  $("source-link").href = S.settings.repo_url;
  $("kit-link").href = S.settings.kit_url;
  $("video-link").href = S.settings.video_url;
  applyLanguage(pickLanguage());
  $("check").addEventListener("click", run);
  $("example").addEventListener("click", () => { $("input").value = lang.example_text; run(); });
  $("clear").addEventListener("click", () => { $("input").value = ""; last = null; $("summary").textContent = lang.empty; $("table").hidden = true; $("skipped").hidden = true; $("truncated").hidden = true; });
  $("hide-clean").addEventListener("change", () => { if (last) render(); });
  $("input").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) run(); });
  for (const b of document.querySelectorAll("[data-lang]")) b.addEventListener("click", () => applyLanguage(b.dataset.lang));
  document.body.classList.add("ready");
}

start();
