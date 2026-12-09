/* Word task pane: reads the selection, shows matches, inserts live citations + bibliography. */
const { api, esc } = RT;
const CITE = "rt-cite:", BIB = "rt-bib";
let trackedSel = null;
const msg = t => (document.getElementById("msg").textContent = t || "");  // error text comes from outside: never as HTML

window.__rtlog?.("taskpane.js running; Office=" + typeof Office);
// anything that fails inside Word is invisible otherwise: show it in the panel and send it to the server log
window.addEventListener("unhandledrejection", e => { const m = (e.reason && e.reason.message) || String(e.reason); window.__rtlog?.("unhandled: " + m); msg(m); });
Office.onReady(async info => {
  window.__rtlog?.("onReady host=" + info.host + " platform=" + info.platform + " WordApi1.3=" +
    (Office.context.requirements && Office.context.requirements.isSetSupported("WordApi", "1.3")));
  if (info.host !== Office.HostType.Word) { msg("Open this add-in in Word."); return; }
  const st = await api("/api/styles");
  const saved = Office.context.document.settings.get("rt_style");
  document.getElementById("style").innerHTML = Object.entries(st.styles)
    .map(([k, v]) => `<option value="${k}" ${k === (saved || st.default) ? "selected" : ""}>${esc(v)}</option>`).join("");
  document.getElementById("style").onchange = async e => {
    Office.context.document.settings.set("rt_style", e.target.value);
    Office.context.document.settings.saveAsync();
    await refresh();
  };
  const cs = await api("/api/collections");
  const name = id => { const c = cs.collections.find(x => x.id === id); return c ? (c.parent_id ? name(c.parent_id) + " › " : "") + c.name : ""; };
  document.getElementById("scope").innerHTML = `<option value="">Search whole library</option>` +
    cs.collections.map(c => `<option value="${c.id}">Only in: ${esc(name(c.id))}</option>`).join("");
  document.getElementById("scope").value = Office.context.document.settings.get("rt_scope") || "";
  document.getElementById("scope").onchange = e => { Office.context.document.settings.set("rt_scope", e.target.value); Office.context.document.settings.saveAsync(); };
  document.getElementById("btnAnalyse").onclick = () => analyseSelection().catch(e => { window.__rtlog?.("analyse failed: " + e.message); msg(e.message); });
  document.getElementById("btnRefresh").onclick = refresh;
  document.getElementById("btnBib").onclick = insertBibliography;
  document.getElementById("btnScan").onclick = scanSelection;
}).catch(e => msg("Office failed to load: " + e.message));

const style = () => document.getElementById("style").value;

async function analyseSelection() {
  msg("");
  let text = "";
  await Word.run(async ctx => {
    const sel = ctx.document.getSelection();
    sel.load("text");
    await ctx.sync();
    text = (sel.text || "").replace(/\s+/g, " ").trim();
    if (trackedSel) { try { ctx.trackedObjects.remove(trackedSel); } catch (e) {} }
    sel.track();
    trackedSel = sel;
    await ctx.sync();
  });
  // ignore existing citation markers in the analysed text
  text = text.replace(/\[\d+(?:[–,\s\d\]\[]*)\]/g, "").replace(/\((?:[A-Z][^()]*?(?:et al\.)?,? \d{4}[a-z]?;?\s?)+\)/g, "").trim();
  if (text.length < 15) { msg("Select one or two sentences first."); return; }
  const n = (text.match(/[.!?](\s|$)/g) || []).length;
  const sb = document.getElementById("selBox");
  sb.classList.remove("hidden");
  sb.innerHTML = `<b>Selected:</b> ${esc(text)}` + (n > 3 ? `<div class="small" style="color:var(--warn)">Long selection. For best results check 1–2 sentences, or use <b>Scan for missing citations</b>.</div>` : "");
  document.getElementById("scanOut").innerHTML = "";
  await RT.analyse(text, document.getElementById("out"), { onCite: citeHere, collectionId: document.getElementById("scope").value || null });
}

async function citeHere(key) {
  if (!trackedSel) throw new Error("Select the sentence again");
  await Word.run(trackedSel, async ctx => {
    const sel = trackedSel;
    // already a citation in this selection? add to it (e.g. [1,2])
    const ccs = sel.contentControls; ccs.load("items/tag");
    await ctx.sync();
    const existing = ccs.items.find(c => (c.tag || "").startsWith(CITE));
    if (existing) {
      const keys = existing.tag.slice(CITE.length).split(",");
      if (!keys.includes(key)) existing.tag = CITE + [...keys, key].join(",");
      await ctx.sync();
      return;
    }
    // place before the sentence's final full stop if the selection ends with one
    let point = sel.getRange("End");
    const dots = sel.search(".", { matchCase: false }); dots.load("items");
    await ctx.sync();
    if (dots.items.length) {
      const last = dots.items[dots.items.length - 1];
      const tail = last.expandTo(sel.getRange("End")); tail.load("text");
      await ctx.sync();
      if (tail.text.trim() === ".") point = last.getRange("Start");
    }
    const r = point.insertText("[?]", "Before");
    const cc = r.insertContentControl();
    cc.tag = CITE + key;
    cc.title = "Citation";
    cc.appearance = "Hidden";
    await ctx.sync();
  });
  // documents that contain citations open the Reference Finder panel automatically next time
  Office.context.document.settings.set("Office.AutoShowTaskpaneWithDocument", true);
  Office.context.document.settings.saveAsync();
  await refresh();
}

async function insertBibliography() {
  await Word.run(async ctx => {
    const existing = ctx.document.body.contentControls; existing.load("items/tag");
    await ctx.sync();
    if (existing.items.some(c => c.tag === BIB)) { msg("A bibliography already exists. It updates automatically."); return; }
    const sel = ctx.document.getSelection();
    const p = sel.insertParagraph("References", "After");
    const cc = p.insertContentControl();
    cc.tag = BIB; cc.title = "Bibliography (Reference Tracker)"; cc.appearance = "BoundingBox";
    await ctx.sync();
  });
  await refresh();
}

async function refresh() {
  await Word.run(async ctx => {
    const all = ctx.document.body.contentControls; all.load("items/tag");
    await ctx.sync();
    const cites = all.items.filter(c => (c.tag || "").startsWith(CITE));
    const bibs = all.items.filter(c => c.tag === BIB);
    if (!cites.length) { msg("No citations in this document yet."); return; }
    const f = await api("/api/format", { style: style(), citations: cites.map(c => c.tag.slice(CITE.length).split(",")) });
    cites.forEach((c, i) => {
      c.insertText(f.intext[i].text, "Replace");
      c.font.superscript = !!f.intext[i].superscript;
    });
    for (const b of bibs) {
      const html = `<p style="font-weight:bold">References</p>` + f.bibliography.map(e => `<p>${e}</p>`).join("");
      b.insertHtml(html, "Replace");
      b.font.superscript = false;
    }
    await ctx.sync();
    let m = `Updated ${cites.length} citation(s), ${f.order.length} reference(s).`;
    if (!bibs.length) m += " Add a bibliography with <b>Insert bibliography here</b>.";
    if (f.missing.length) m += ` <span style="color:var(--bad)">${f.missing.length} reference(s) missing from the library.</span>`;
    if (f.retracted.length) m += ` <span style="color:var(--bad)">⚠ ${f.retracted.length} cited paper(s) are RETRACTED.</span>`;
    msg(m);
  });
}

async function scanSelection() {
  let text = "";
  await Word.run(async ctx => {
    const sel = ctx.document.getSelection(); sel.load("text"); await ctx.sync();
    text = sel.text || "";
  });
  if (text.trim().length < 15) { msg("Select a paragraph, section or chapter to scan."); return; }
  const out = document.getElementById("scanOut");
  out.innerHTML = `<span class="spinner"></span> scanning…`;
  const r = await api("/api/scan", { text });
  const need = r.sentences.filter(s => s.needs_citation && !s.has_citation);
  out.innerHTML = `<details open><summary>${need.length} of ${r.sentences.length} sentences may need a citation</summary>
    ${need.map((s, i) => `<div class="scanitem" data-i="${i}"><span class="pill warn">${esc(s.claim_type)}</span> ${esc(s.text)}</div>`).join("") || `<div class="small muted">Nothing flagged 🎉</div>`}
    <div class="small muted">Click a sentence to select it in Word and find references.</div></details>`;
  out.onclick = async e => {
    const it = e.target.closest(".scanitem"); if (!it) return;
    const s = need[+it.dataset.i].text;
    await Word.run(async ctx => {
      const res = ctx.document.body.search(s.slice(0, 250), { matchCase: true }); res.load("items"); await ctx.sync();
      if (res.items.length) {
        let rng = res.items[0];
        if (s.length > 250) {
          const end = ctx.document.body.search(s.slice(-120), { matchCase: true }); end.load("items"); await ctx.sync();
          if (end.items.length) rng = rng.expandTo(end.items[0]);
        }
        rng.select(); await ctx.sync();
      }
    });
    await analyseSelection();
  };
}
