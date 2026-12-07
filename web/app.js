/* Library app */
const { api, esc, escT, authorsShort } = RT;
const toast = (m, ms) => RT.toast(m, ms);
let DOCS = [];

const TAB_TITLES = { home: "Home", library: "Library", check: "Find references", ask: "Ask", notes: "Highlights & notes", requests: "PDF requests", settings: "Settings" };
function go(tab) {
  document.querySelectorAll("nav.tabs button").forEach(x => x.classList.toggle("active", x.dataset.tab === tab));
  document.querySelectorAll("main > section").forEach(s => s.classList.toggle("hidden", s.id !== "tab-" + tab));
  document.getElementById("pageTitle").textContent = TAB_TITLES[tab] || "";
  if (tab === "home") RT.loadHome?.();
  if (tab === "requests") loadRequests();
  if (tab === "notes") loadAnnotations();
  if (tab === "settings") loadSettings();
  if (tab === "check") setTimeout(() => document.getElementById("checkText").focus(), 50);
  if (tab === "ask") setTimeout(() => document.getElementById("askText").focus(), 50);
  try { localStorage.setItem("rt_tab", tab); } catch (e) {}
  window.scrollTo(0, 0);
}
RT.go = go;
document.querySelectorAll("nav.tabs button").forEach(b => b.onclick = () => go(b.dataset.tab));
RT.showLibrary = (view) => { if (view) { VIEW = view; SEL.clear(); } go("library"); renderSidebar(); renderDocs(); };

// ------------------------------------------------------------ library
async function loadDocs() { DOCS = await api("/api/documents"); RT.DOCS = DOCS; await loadOrg(); renderDocs(); }
const needsAttention = d => d.status === "error" || d.retracted || d.meta_source === "pdf";

function statusPill(d) {
  if (d.retracted) return `<span class="pill bad">retracted</span>`;
  return {
    ready: `<span class="pill good">ready</span> <span class="small muted">${d.n_pages}p</span>`,
    queued: `<span class="pill info">queued</span>`,
    indexing: `<span class="pill info"><span class="spinner"></span> reading</span>`,
    metadata: `<span class="pill warn" title="Details only. Add the PDF to enable searching and reading">no PDF</span>`,
    error: `<span class="pill bad" title="${esc(d.error)}">error</span>`,
  }[d.status] || esc(d.status);
}

// ------------------------------------------------------------ collections & tags
let COLLS = [], TAGS = [], VIEW = { kind: "all" }, SEL = new Set(), OPEN = new Set();
try { OPEN = new Set(JSON.parse(localStorage.getItem("rt_open") || "[]")); } catch (e) {}

async function loadOrg() {
  const c = await api("/api/collections");
  COLLS = c.collections; TAGS = await api("/api/tags");
  document.getElementById("cntAll").textContent = c.total;
  document.getElementById("cntUnfiled").textContent = c.unfiled;
  document.getElementById("cntNoPdf").textContent = DOCS.filter(d => !d.has_pdf).length || "";
  document.getElementById("cntCheck").textContent = DOCS.filter(needsAttention).length || "";
  renderSidebar();
}
function kids(pid) { return COLLS.filter(c => (c.parent_id ?? null) === pid); }
function subtreeIds(id) { const out = [id]; kids(id).forEach(k => out.push(...subtreeIds(k.id))); return out; }
function collPath(id) { const c = COLLS.find(x => x.id === id); return c ? (c.parent_id ? collPath(c.parent_id) + " › " : "") + c.name : ""; }

function renderSidebar() {
  const tree = (pid, depth) => kids(pid).map(c => {
    const has = kids(c.id).length, open = OPEN.has(c.id);
    return `<div class="navitem ${VIEW.kind === "coll" && VIEW.id === c.id ? "active" : ""}" data-coll="${c.id}" style="padding-left:${6 + depth * 14}px">
        <span class="tw" data-tw="${c.id}">${has ? (open ? "▾" : "▸") : ""}</span>📁 ${esc(c.name)}<span class="cnt">${c.n || ""}</span></div>
      ${has && open ? tree(c.id, depth + 1) : ""}`;
  }).join("");
  document.getElementById("collTree").innerHTML = tree(null, 0) || `<div class="small muted" style="padding:4px 6px">No collections yet.</div>`;
  document.getElementById("tagList").innerHTML = TAGS.map(t =>
    `<div class="navitem ${VIEW.kind === "tag" && VIEW.name === t.name ? "active" : ""}" data-tag="${esc(t.name)}" data-tid="${t.id}"># ${esc(t.name)}<span class="cnt">${t.n}</span></div>`).join("")
    || `<div class="small muted" style="padding:4px 6px">No tags yet.</div>`;
  document.querySelectorAll("[data-nav]").forEach(n => n.classList.toggle("active", VIEW.kind === n.dataset.nav));
  document.getElementById("bulkColl").innerHTML = `<option value="">Add to collection…</option>` +
    COLLS.map(c => ({ c, p: collPath(c.id) })).sort((a, b) => a.p.localeCompare(b.p)).map(({ c, p }) => `<option value="${c.id}">${esc(p)}</option>`).join("");
  document.getElementById("tagNames").innerHTML = TAGS.map(t => `<option value="${esc(t.name)}">`).join("");
  const cs = document.getElementById("checkColl");
  if (cs) { const v = cs.value; cs.innerHTML = `<option value="">Search whole library</option>` +
    COLLS.map(c => `<option value="${c.id}">Only in: ${esc(collPath(c.id))}</option>`).join(""); cs.value = v; }
  const as = document.getElementById("askColl");
  if (as) { const v = as.value; as.innerHTML = `<option value="">Ask the whole library</option>` +
    COLLS.map(c => `<option value="${c.id}">Only in: ${esc(collPath(c.id))}</option>`).join(""); as.value = v; }
}

const side = document.querySelector(".side");
side.addEventListener("click", e => {
  const tw = e.target.closest("[data-tw]");
  if (tw && tw.textContent) { const id = +tw.dataset.tw; OPEN.has(id) ? OPEN.delete(id) : OPEN.add(id);
    try { localStorage.setItem("rt_open", JSON.stringify([...OPEN])); } catch (er) {} renderSidebar(); return; }
  const n = e.target.closest(".navitem"); if (!n) return;
  if (n.dataset.nav) VIEW = { kind: n.dataset.nav };
  else if (n.dataset.coll) VIEW = { kind: "coll", id: +n.dataset.coll };
  else if (n.dataset.tag) VIEW = { kind: "tag", name: n.dataset.tag };
  SEL.clear(); renderSidebar(); renderDocs();
});
document.getElementById("newColl").onclick = async e => {
  e.stopPropagation();
  const name = prompt("New collection name (e.g. Chapter 2 – DFT):");
  if (name) { await api("/api/collections", { name, parent_id: null }); loadOrg(); }
};

// right-click menu on collections and tags
function ctxMenu(x, y, items) {
  document.querySelectorAll(".ctx").forEach(m => m.remove());
  const m = document.createElement("div"); m.className = "ctx";
  m.style.left = x + "px"; m.style.top = y + "px";
  items.forEach(([label, fn]) => { const d = document.createElement("div"); d.textContent = label; d.onclick = () => { m.remove(); fn(); }; m.appendChild(d); });
  document.body.appendChild(m);
  setTimeout(() => document.addEventListener("click", () => m.remove(), { once: true }), 0);
}
side.addEventListener("contextmenu", e => {
  const c = e.target.closest("[data-coll]"), t = e.target.closest("[data-tid]");
  if (!c && !t) return;
  e.preventDefault();
  if (c) {
    const id = +c.dataset.coll, coll = COLLS.find(x => x.id === id);
    ctxMenu(e.clientX, e.clientY, [
      ["New sub-collection", async () => { const n = prompt(`Sub-collection inside "${coll.name}":`); if (n) { await api("/api/collections", { name: n, parent_id: id }); OPEN.add(id); loadOrg(); } }],
      ["Rename", async () => { const n = prompt("Rename collection:", coll.name); if (n) { await api(`/api/collections/${id}`, { name: n }, "PATCH"); loadOrg(); } }],
      ["Move to top level", async () => { await api(`/api/collections/${id}`, { parent_id: null }, "PATCH"); loadOrg(); }],
      ["Delete collection", async () => {
        if (!confirm(`Delete collection "${coll.name}" and its sub-collections?\nThe papers stay in your library.`)) return;
        await api(`/api/collections/${id}`, undefined, "DELETE");
        if (VIEW.kind === "coll") VIEW = { kind: "all" }; loadOrg(); loadDocs();
      }],
    ]);
  } else {
    const id = +t.dataset.tid, name = t.dataset.tag;
    ctxMenu(e.clientX, e.clientY, [
      ["Rename tag", async () => { const n = prompt("Rename tag:", name); if (n) { await api(`/api/tags/${id}`, { name: n }, "PATCH"); loadOrg(); loadDocs(); } }],
      ["Delete tag", async () => { if (confirm(`Remove tag "${name}" from all papers?`)) { await api(`/api/tags/${id}`, undefined, "DELETE"); if (VIEW.kind === "tag") VIEW = { kind: "all" }; loadOrg(); loadDocs(); } }],
    ]);
  }
});

// drag papers onto a collection
document.getElementById("docRows").addEventListener("dragstart", e => {
  const tr = e.target.closest("tr"); if (!tr) return;
  const id = +tr.dataset.id;
  const ids = SEL.has(id) ? [...SEL] : [id];
  e.dataTransfer.setData("text/rt-docs", JSON.stringify(ids));
  e.dataTransfer.effectAllowed = "copy";
});
side.addEventListener("dragover", e => {
  const c = e.target.closest("[data-coll]"); if (!c || !e.dataTransfer.types.includes("text/rt-docs")) return;
  e.preventDefault(); side.querySelectorAll(".drop").forEach(x => x.classList.remove("drop")); c.classList.add("drop");
});
side.addEventListener("dragleave", e => e.target.closest?.("[data-coll]")?.classList.remove("drop"));
side.addEventListener("drop", async e => {
  const c = e.target.closest("[data-coll]"); if (!c) return;
  e.preventDefault(); c.classList.remove("drop");
  const ids = JSON.parse(e.dataTransfer.getData("text/rt-docs") || "[]");
  await api(`/api/collections/${c.dataset.coll}/docs`, { doc_ids: ids });
  toast(`${ids.length} paper(s) added to "${collPath(+c.dataset.coll)}"`);
  loadOrg(); loadDocs();
});

// bulk actions
function updateBulk() {
  document.getElementById("bulkBar").classList.toggle("hidden", SEL.size === 0);
  document.getElementById("selCount").textContent = `${SEL.size} selected`;
  document.getElementById("bulkRemove").classList.toggle("hidden", VIEW.kind !== "coll");
}
document.getElementById("bulkColl").onchange = async e => {
  if (!e.target.value) return;
  await api(`/api/collections/${e.target.value}/docs`, { doc_ids: [...SEL] }); e.target.value = ""; loadOrg(); loadDocs();
};
document.getElementById("bulkRemove").onclick = async () => {
  await api(`/api/collections/${VIEW.id}/docs`, { doc_ids: [...SEL], remove: true }); SEL.clear(); loadOrg(); loadDocs();
};
const doTag = async () => {
  const t = document.getElementById("bulkTag").value.trim(); if (!t) return;
  await api("/api/doc-tags", { doc_ids: [...SEL], tag: t }); document.getElementById("bulkTag").value = ""; loadOrg(); loadDocs();
};
document.getElementById("bulkTagBtn").onclick = doTag;
document.getElementById("bulkTag").onkeydown = e => { if (e.key === "Enter") doTag(); };
document.getElementById("bulkClear").onclick = () => { SEL.clear(); renderDocs(); };
document.getElementById("selAll").onchange = e => {
  document.querySelectorAll("#docRows tr").forEach(tr => e.target.checked ? SEL.add(+tr.dataset.id) : SEL.delete(+tr.dataset.id));
  renderDocs();
};

function inView(d) {
  if (VIEW.kind === "unfiled") return !d.collections.length;
  if (VIEW.kind === "nopdf") return !d.has_pdf;
  if (VIEW.kind === "check") return needsAttention(d);
  if (VIEW.kind === "ids") return VIEW.ids.includes(d.id);
  if (VIEW.kind === "coll") { const ids = subtreeIds(VIEW.id); return d.collections.some(c => ids.includes(c)); }
  if (VIEW.kind === "tag") return d.tags.some(t => t.toLowerCase() === VIEW.name.toLowerCase());
  return true;
}

let LIMIT = 200;
const SORTS = {
  added: (a, b) => (b.added_at || 0) - (a.added_at || 0),
  year: (a, b) => (b.year || 0) - (a.year || 0),
  title: (a, b) => String(a.title || "").localeCompare(String(b.title || "")),
  author: (a, b) => String(a.authors?.[0]?.family || "~").localeCompare(String(b.authors?.[0]?.family || "~")),
};
try { document.getElementById("sortBy").value = localStorage.getItem("rt_sort") || "added"; } catch (e) {}
function viewName() {
  return VIEW.kind === "coll" ? collPath(VIEW.id) : VIEW.kind === "tag" ? "#" + VIEW.name : VIEW.kind === "unfiled" ? "Unfiled papers"
    : VIEW.kind === "nopdf" ? "No PDF yet" : VIEW.kind === "check" ? "Needs attention" : VIEW.kind === "ids" ? VIEW.label : "All papers";
}
function renderDocs() {
  const f = document.getElementById("filter").value.toLowerCase().trim();
  const words = f.split(/\s+/).filter(Boolean);
  const rows = DOCS.filter(inView).filter(d => {
    if (!words.length) return true;
    const hay = [d.title, d.journal, d.journal_abbrev, d.year, d.doi, (d.authors || []).map(a => a.family).join(" "), d.tags.join(" ")].join(" ").toLowerCase();
    return words.every(w => hay.includes(w));
  }).sort(SORTS[document.getElementById("sortBy").value] || SORTS.added);
  document.getElementById("emptyMsg").classList.toggle("hidden", DOCS.length > 0);
  document.getElementById("viewTitle").textContent = viewName();
  document.getElementById("viewCount").textContent = `${rows.length.toLocaleString()} paper${rows.length === 1 ? "" : "s"}`;
  document.getElementById("selAll").checked = rows.length > 0 && rows.every(d => SEL.has(d.id));
  updateBulk();
  const shown = rows.slice(0, LIMIT);
  document.getElementById("moreRows").classList.toggle("hidden", rows.length <= LIMIT);
  document.getElementById("btnMore").textContent = `Show more (${(rows.length - LIMIT).toLocaleString()} left)`;
  document.getElementById("docRows").innerHTML = shown.map(d => `
    <tr data-id="${d.id}" draggable="true" class="${SEL.has(d.id) ? "sel" : ""}">
      <td><input type="checkbox" data-sel="${d.id}" ${SEL.has(d.id) ? "checked" : ""}></td>
      <td class="title"><b>${escT(d.title)}</b>${d.meta_source === "pdf" ? ` <span class="pill warn" title="DOI not found. Click Edit to add details">check details</span>` : ""}
        ${d.tags.length ? `<div>${d.tags.map(t => `<span class="tag">#${esc(t)}</span>`).join("")}</div>` : ""}
        <div class="doi">${d.doi ? "doi:" + esc(d.doi) : esc((d.path || "").split(/[\\/]/).pop())}</div></td>
      <td>${esc(authorsShort(d.authors))}</td><td>${esc(d.year || "")}</td>
      <td><i>${esc(d.journal_abbrev || d.journal || "")}</i></td>
      <td>${statusPill(d)}</td>
      <td style="white-space:nowrap">
        ${d.has_pdf && d.status === "ready" ? `<button class="small primary" data-act="read">Read</button>` : ""}
        <span class="rowact"><button class="small" data-act="edit">Edit</button>
        <button class="small ghost danger" data-act="del" title="Remove from library (your file is kept)">✕</button></span></td>
    </tr>`).join("");
}
document.getElementById("filter").oninput = () => { LIMIT = 200; renderDocs(); };
document.getElementById("sortBy").onchange = e => { try { localStorage.setItem("rt_sort", e.target.value); } catch (er) {} renderDocs(); };
document.getElementById("btnMore").onclick = () => { LIMIT += 400; renderDocs(); };
document.getElementById("docRows").addEventListener("dblclick", e => {
  const tr = e.target.closest("tr"); if (!tr || e.target.closest("button,input")) return;
  const d = DOCS.find(x => x.id === +tr.dataset.id);
  if (d?.has_pdf && d.status === "ready") openReader(d.id); else if (d) editDoc(d);
});
document.getElementById("docRows").onclick = async e => {
  const cb = e.target.closest("[data-sel]");
  if (cb) { const id = +cb.dataset.sel; cb.checked ? SEL.add(id) : SEL.delete(id); cb.closest("tr").classList.toggle("sel", cb.checked);
    updateBulk(); return; }
  const b = e.target.closest("button"); if (!b) return;
  const id = +b.closest("tr").dataset.id, d = DOCS.find(x => x.id === id);
  if (b.dataset.act === "read") openReader(id);
  if (b.dataset.act === "del" && confirm(`Remove "${d.title}" from the library?\n(The PDF file on your disk is NOT deleted.)`)) {
    await api(`/api/documents/${id}`, undefined, "DELETE"); loadDocs();
  }
  if (b.dataset.act === "edit") editDoc(d);
};

function editDoc(d) {
  const F = ["title", "year", "journal", "journal_abbrev", "volume", "issue", "pages", "doi", "publisher", "doc_type"];
  const body = document.getElementById("modalBody");
  body.innerHTML = `<h2>Edit reference details</h2>
    <div class="row" style="margin-bottom:8px"><input id="eDoi" placeholder="Paste DOI, e.g. 10.1002/adma.201102306" value="${esc(d.doi || "")}" style="flex:1">
      <button id="eLookup">Fill from DOI</button></div>
    <div class="form-grid">
      <label>Tags</label><input id="e_tags" value="${esc((d.tags || []).join(", "))}" placeholder="e.g. NO2, DFT, review (comma-separated)" list="tagNames">
      <label>Collections</label><div class="small">${d.collections?.length ? d.collections.map(c => `<span class="tag">📁 ${esc(collPath(c))}</span>`).join("") : `<span class="muted">none (drag the paper onto a collection)</span>`}</div>
      <label>Authors</label><input id="e_authors" value="${esc((d.authors || []).map(a => `${a.family}, ${a.given}`).join("; "))}" title="Family, Given; Family, Given">
      ${F.map(k => `<label>${k.replace("_", " ")}</label><input id="e_${k}" value="${esc(d[k] ?? "")}">`).join("")}
    </div>
    <div class="row" style="margin-top:10px"><button class="primary" id="eSave">Save</button><button id="eCancel">Cancel</button>
    ${d.status === "error" ? `<button id="eRetry">Retry reading PDF</button><span class="small muted">${esc(d.error)}</span>` : ""}</div>`;
  document.getElementById("modal").classList.remove("hidden");
  const close = () => document.getElementById("modal").classList.add("hidden");
  document.getElementById("eCancel").onclick = close;
  document.getElementById("eLookup").onclick = async () => {
    try { await api(`/api/documents/${d.id}/lookup-doi`, { doi: document.getElementById("eDoi").value }); close(); loadDocs(); }
    catch (e) { alert("DOI not found on Crossref."); }
  };
  if (document.getElementById("eRetry")) document.getElementById("eRetry").onclick = async () => { await api(`/api/documents/${d.id}/reindex`, {}); close(); loadDocs(); };
  document.getElementById("eSave").onclick = async () => {
    const patch = {};
    F.forEach(k => patch[k] = document.getElementById("e_" + k).value.trim());
    patch.year = parseInt(patch.year) || null;
    patch.authors = document.getElementById("e_authors").value.split(";").map(s => s.trim()).filter(Boolean)
      .map(s => { const [family, given] = s.split(",").map(x => (x || "").trim()); return { family, given: given || "" }; });
    await api(`/api/documents/${d.id}`, patch, "PATCH");
    await api(`/api/documents/${d.id}/tags`, { tags: document.getElementById("e_tags").value.split(",") }, "PUT");
    close(); loadDocs();
  };
}

RT.editDoc = d => editDoc(d);
async function addAction(path, label) {
  const r = await api(path, {});
  if (r.cancelled) return;
  addResult(r, label);
}
// In the desktop app, use native Windows dialogs; in a browser, fall back to the server-side dialog.
const native = () => window.pywebview && window.pywebview.api;
async function addResult(r, label) {
  const msg = `${label}: ${r.added} new PDF(s) queued` + (r.duplicate ? ` · ${r.duplicate} already in library` : "") + (r.moved ? ` · ${r.moved} moved` : "");
  toast(r.added ? "✔ " + msg + ". Reading them now…" : msg);
  loadDocs(); loadFolders();
}
RT.addResult = addResult;
document.getElementById("btnFolder").onclick = async () => {
  if (!native()) return addAction("/api/pick-folder", "Folder added");
  const path = await window.pywebview.api.pick_folder();
  if (path) addResult(await api("/api/add-path", { path, watch: true }), "Folder added");
};
// In a browser: pick PDFs with the browser's own dialog and upload them (works from any computer).
const uploadInput = Object.assign(document.createElement("input"), { type: "file", accept: "application/pdf,.pdf", multiple: true, hidden: true });
document.body.append(uploadInput);
uploadInput.onchange = async () => {
  const files = [...uploadInput.files]; uploadInput.value = "";
  const tot = { added: 0, duplicate: 0, moved: 0 }, failed = [];
  for (const [i, f] of files.entries()) {
    toast(`Uploading ${i + 1} of ${files.length}: ${f.name}`, 60000);
    try {
      const r = await fetch(`/api/upload?name=${encodeURIComponent(f.name)}`, { method: "POST", headers: { "Content-Type": "application/pdf" }, body: f });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      const j = await r.json(); for (const k in tot) tot[k] += j[k] || 0;
    } catch (e) { failed.push(`${f.name}: ${e.message}`); }
  }
  if (files.length) addResult(tot, "Uploaded");
  if (failed.length) setTimeout(() => toast("Not added: " + failed.join("; "), 8000), 1500);
};
document.getElementById("btnFiles").onclick = async () => {
  if (!native()) return uploadInput.click();
  const files = await window.pywebview.api.pick_files();
  const tot = { added: 0, duplicate: 0, moved: 0 };
  for (const f of files) { const r = await api("/api/add-path", { path: f }); for (const k in tot) tot[k] += r[k] || 0; }
  if (files.length) addResult(tot, "Files added");
};
// open web links (DOI, publisher pages, PDF downloads) in your normal browser, not inside the app
document.addEventListener("click", e => {
  const a = e.target.closest("a[href^='http']");
  if (a && native()) { e.preventDefault(); window.pywebview.api.open_external(a.href); }
});
document.getElementById("btnRescan").onclick = () => addAction("/api/rescan", "Rescan");

async function loadFolders() {
  const fs = await api("/api/folders");
  document.getElementById("folderList").innerHTML = fs.length
    ? fs.map(f => `<div class="row" style="gap:4px;flex-wrap:nowrap;margin:3px 0" title="${esc(f)}">
        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1">📂 ${esc(f.split(/[\\/]/).filter(Boolean).pop() || f)}</span>
        <a href="#" data-mk="${esc(f)}" title="Create collections that mirror this folder's subfolders">sync</a>
        <a href="#" data-f="${esc(f)}" title="Stop watching this folder">✕</a></div>`).join("")
    : "None yet. Add a folder to watch it for new PDFs.";
}
document.getElementById("folderList").onclick = async e => {
  const mk = e.target.closest("a[data-mk]");
  if (mk) { e.preventDefault(); const r = await api("/api/folders/collections", { path: mk.dataset.mk });
    toast(`Collections synced with subfolders (${r.added + r.duplicate + r.moved} papers filed)`); loadDocs(); return; }
  const a = e.target.closest("a[data-f]"); if (!a) return; e.preventDefault();
  if (confirm("Stop watching this folder? (Papers already in the library stay.)")) { await api("/api/folders", { path: a.dataset.f }, "DELETE"); loadFolders(); }
};

// ------------------------------------------------------------ BibTeX / RIS import & export
function showImportResult(r) {
  const body = document.getElementById("modalBody");
  body.innerHTML = `<h2>Import finished</h2>
    <table style="width:auto">
      <tr><td>References in file</td><td><b>${r.records}</b></td></tr>
      <tr><td>New papers with PDF (being read now)</td><td><b>${r.new_with_pdf}</b></td></tr>
      <tr><td>New papers without PDF (details only, citable)</td><td><b>${r.new_without_pdf}</b></td></tr>
      <tr><td>Already in library (details/tags merged)</td><td><b>${r.updated_existing}</b></td></tr>
      <tr><td>PDFs linked from the file</td><td><b>${r.pdf_linked}</b></td></tr>
      ${r.pdf_missing ? `<tr><td>PDF paths not found on this laptop</td><td><b>${r.pdf_missing}</b></td></tr>` : ""}
    </table>
    <p class="small muted">Everything is filed in the collection "Imported: …". Papers without a PDF are marked <i>no PDF</i>. Add their PDFs later and they'll merge automatically by DOI.</p>
    <button class="primary" id="impOk">OK</button>`;
  document.getElementById("modal").classList.remove("hidden");
  document.getElementById("impOk").onclick = () => document.getElementById("modal").classList.add("hidden");
  loadDocs();
}
document.getElementById("btnImport").onclick = async () => {
  if (native()) {
    const path = await window.pywebview.api.pick_bib();
    if (!path) return;
    toast("Importing…");
    try { showImportResult(await api("/api/import", { path })); } catch (e) { alert("Import failed: " + e.message); }
  } else document.getElementById("importFile").click();
};
document.getElementById("importFile").onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  try { showImportResult(await api("/api/import", { text: await f.text(), filename: f.name })); } catch (er) { alert("Import failed: " + er.message); }
  e.target.value = "";
};

document.getElementById("btnExport").onclick = () => {
  const viewName = VIEW.kind === "coll" ? "this collection (" + collPath(VIEW.id) + ")" : VIEW.kind === "tag" ? "tag #" + VIEW.name : VIEW.kind === "unfiled" ? "unfiled papers" : null;
  const body = document.getElementById("modalBody");
  body.innerHTML = `<h2>Export references</h2>
    <div class="form-grid">
      <label>Which papers</label><select id="xScope">
        ${SEL.size ? `<option value="sel">Selected papers (${SEL.size})</option>` : ""}
        ${viewName ? `<option value="view">Papers in ${esc(viewName)}</option>` : ""}
        <option value="all">Whole library (${DOCS.length})</option></select>
      <label>Format</label><select id="xFmt">
        <option value="bib">BibTeX (.bib): LaTeX, Overleaf, Zotero, Mendeley, JabRef</option>
        <option value="ris">RIS (.ris): EndNote, Mendeley, Zotero, RefWorks</option></select>
    </div>
    <p class="small muted">PDF file locations, tags and abstracts are included, so Zotero and Mendeley can import the PDFs too.</p>
    <div class="row"><button class="primary" id="xGo">Export</button><button id="xCancel">Cancel</button></div>`;
  document.getElementById("modal").classList.remove("hidden");
  const close = () => document.getElementById("modal").classList.add("hidden");
  document.getElementById("xCancel").onclick = close;
  document.getElementById("xGo").onclick = async () => {
    const scope = document.getElementById("xScope").value, format = document.getElementById("xFmt").value;
    const req = { format };
    if (scope === "sel") req.doc_ids = [...SEL];
    if (scope === "view") req.doc_ids = DOCS.filter(inView).map(d => d.id);
    const fname = `references_${new Date().toISOString().slice(0, 10)}.${format}`;
    if (native()) {
      const r = await api("/api/export", req);
      const path = await window.pywebview.api.save_text(fname, r.text);
      if (!path) return;
      toast(`✔ Exported ${r.count} reference(s) to ${path}`);
    } else {
      const r = await api("/api/export", req);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([r.text], { type: "text/plain" })); a.download = fname; a.click();
      toast(`✔ Exported ${r.count} reference(s)`);
    }
    close();
  };
};

// ------------------------------------------------------------ reader + highlights
function openReader(id, page, find) {
  const q = new URLSearchParams({ doc: id });
  if (page) q.set("page", page);
  if (find) q.set("find", find.slice(0, 300));
  const path = "/library/reader.html?" + q;
  if (native()) { q.set("win", "1"); window.pywebview.api.open_window("/library/reader.html?" + q, "Reader"); }
  else location.href = path;
}
RT.openReader = openReader; // used by "Open PDF" on search results

async function loadAnnotations() {
  const q = document.getElementById("annFilter").value.trim();
  const rows = await api("/api/annotations" + (q ? "?q=" + encodeURIComponent(q) : ""));
  const box = document.getElementById("annAll");
  if (!rows.length) { box.innerHTML = q ? `<div class="empty"><h2>No matches</h2></div>`
    : `<div class="empty"><div class="big">🖍</div><h2>No highlights yet</h2><p>Open a paper with <b>Read</b>, select a sentence and pick a colour.<br>Every highlight and note appears here, searchable.</p></div>`; return; }
  const byDoc = {};
  rows.forEach(r => (byDoc[r.doc_id] = byDoc[r.doc_id] || []).push(r));
  box.innerHTML = Object.values(byDoc).map(list => `
    <div class="card" style="margin-bottom:10px">
      <div class="t"><b>${escT(list[0].title)}</b> <span class="small muted">· ${esc(authorsShort(JSON.parse(list[0].authors || "[]")))} · ${esc(list[0].year || "")}</span></div>
      ${list.map(a => `<div class="result" style="border-left:4px solid ${{ yellow: "#ffe200", green: "#50dc78", blue: "#5aaaff", pink: "#ff78b4" }[a.color] || "#ccc"};cursor:pointer"
          data-doc="${a.doc_id}" data-page="${a.page}" data-text="${esc(a.text.slice(0, 200))}">
          <div class="small muted">p. ${a.page}</div><div>${esc(a.text.length > 350 ? a.text.slice(0, 350) + "…" : a.text)}</div>
          ${a.note ? `<div class="small" style="margin-top:4px">📝 ${esc(a.note)}</div>` : ""}</div>`).join("")}
    </div>`).join("");
}
document.getElementById("annFilter").oninput = () => { clearTimeout(window._af); window._af = setTimeout(loadAnnotations, 250); };
document.getElementById("annAll").onclick = e => {
  const r = e.target.closest("[data-doc]"); if (r) openReader(+r.dataset.doc, +r.dataset.page, r.dataset.text);
};

// ------------------------------------------------------------ status polling
let lastDone = -1;
async function poll() {
  try {
    const s = await api("/api/status");
    const p = s.progress, c = s.counts;
    const ready = c.ready || 0, pending = (c.queued || 0) + (c.indexing || 0);
    document.getElementById("progressBox").classList.toggle("hidden", !pending);
    if (pending) {
      const total = ready + pending + (c.error || 0);
      document.getElementById("progressText").textContent = `Reading & indexing PDFs (one time only): ${ready} of ${total} ready${p.current ? " · now: " + p.current : ""}`;
      document.getElementById("progressBar").style.width = (100 * ready / Math.max(total, 1)) + "%";
    }
    document.getElementById("statusLine").textContent = !s.ai.key_set ? "Add your Gemini API key in Settings"
      : s.reindex_needed ? "Re-index needed: see Settings"
      : `${ready.toLocaleString()} papers · ${s.chunks.toLocaleString()} passages` + (s.index_loading ? " · loading index…" : "");
    document.getElementById("healthDot").classList.toggle("bad", !s.ai.key_set || s.reindex_needed);
    document.getElementById("libBadge").textContent = pending || "";
    document.getElementById("libBadge").classList.toggle("hidden", !pending);
    const badge = document.getElementById("reqBadge");
    badge.textContent = s.received_requests ? `${s.received_requests} received` : s.open_requests;
    badge.className = "pill " + (s.received_requests ? "good" : "warn") + (s.open_requests || s.received_requests ? "" : " hidden");
    if (p.done !== lastDone) { lastDone = p.done; loadDocs(); }
  } catch (e) { document.getElementById("statusLine").textContent = "Engine not reachable"; document.getElementById("healthDot").classList.add("bad"); }
  setTimeout(poll, 2000);
}

// ------------------------------------------------------------ requests
async function loadRequests() {
  const rs = await api("/api/requests");
  const box = document.getElementById("reqList");
  if (!rs.length) { box.innerHTML = `<div class="empty"><div class="big">📥</div><h2>Nothing to download</h2><p>When an online result is paywalled, click <b>Add to PDF requests</b> and it is listed here.</p></div>`; return; }
  box.innerHTML = rs.map(r => {
    const a = JSON.parse(r.authors || "[]");
    return `<div class="result" data-id="${r.id}">
      <div class="row"><div style="flex:1"><div class="t">${escT(r.title)}</div>
        <div class="small muted">${esc(authorsShort(a))} · ${esc(r.year || "")} · <i>${esc(r.journal || "")}</i></div></div>
        ${r.status === "open" ? `<span class="pill warn">needed · ${Math.round(r.score)}%</span>` : r.status === "received" ? `<span class="pill good">received ✔</span>` : `<span class="pill">${esc(r.status)}</span>`}</div>
      ${r.for_text ? `<blockquote>For your sentence: ${esc(r.for_text)}</blockquote>` : ""}
      <div class="row">${r.url ? `<a href="${esc(r.url)}" target="_blank">Open publisher page ↗</a>` : ""}
        ${r.doi ? `<span class="small muted">DOI ${esc(r.doi)}</span>` : ""}<div class="spacer"></div>
        ${r.status === "received" && r.for_text ? `<button class="small primary" data-act="recheck">Check sentence again</button>` : ""}
        ${r.status === "open" ? `<button class="small" data-act="dismiss">Dismiss</button>` : `<button class="small" data-act="done">Remove</button>`}</div>
    </div>`;
  }).join("");
  box.onclick = async e => {
    const b = e.target.closest("button"); if (!b) return;
    const id = +b.closest(".result").dataset.id, r = rs.find(x => x.id === id);
    if (b.dataset.act === "recheck") { go("check"); document.getElementById("checkText").value = r.for_text; runCheck(); return; }
    await api(`/api/requests/${id}`, { status: b.dataset.act === "dismiss" ? "dismissed" : "done" }, "PATCH");
    loadRequests();
  };
}

// ------------------------------------------------------------ check tab
async function runCheck() {
  const text = document.getElementById("checkText").value.trim();
  if (!text) return;
  const out = document.getElementById("checkOut");
  await RT.analyse(text, out, {
    collectionId: document.getElementById("checkColl").value || null,
    onCite: async (key) => {
      const style = document.getElementById("checkStyle").value;
      const f = await api("/api/format", { style, citations: [[key]] });
      const ref = f.bibliography[0].replace(/<[^>]+>/g, "");
      await navigator.clipboard?.writeText(ref);
      out.insertAdjacentHTML("afterbegin", `<div class="card small" style="margin-bottom:8px"><b>Copied reference:</b> ${f.bibliography[0]}<br><span class="muted">In Word, use the add-in to insert live, auto-numbered citations.</span></div>`);
    }
  });
}
document.getElementById("btnCheck").onclick = runCheck;
RT.runCheck = runCheck;

// ------------------------------------------------------------ ask tab
// The answer and passages are model/PDF text: always set with textContent, never innerHTML.
function el(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }
function apiMessage(e) { try { return JSON.parse(e.message).detail || e.message; } catch (_) { return e.message; } }

async function runAsk() {
  const question = document.getElementById("askText").value.trim();
  if (!question) return;
  const out = document.getElementById("askOut"), btn = document.getElementById("btnAsk");
  btn.disabled = true; out.replaceChildren(el("div", "card muted", "Reading your papers…"));
  try {
    const r = await askStream({ question, collection_id: document.getElementById("askColl").value || null }, out);
    const card = el("div", "card");
    card.append(el("div", "", r.answer));
    card.firstChild.style.whiteSpace = "pre-wrap";
    if (r.model && r.model.endsWith("(local)")) {
      const kw = r.sources.some(s => s.match === "keywords") ? " Passages were found by keyword search." : "";
      card.append(el("div", "small muted", `Gemini's limit is used up, so ${r.model} answered on this computer.${kw}`));
    }
    out.replaceChildren(card);
    const used = new Set(r.cited.map(s => s.chunk_id));
    if (r.cited.length) {
      out.append(el("h3", "", "Sources"));
      for (const s of r.cited) out.append(sourceCard(s));
    }
    const more = r.sources.filter(s => !used.has(s.chunk_id));
    if (more.length) {
      const d = el("details"); d.append(el("summary", "small muted", `Other passages searched (${more.length})`));
      for (const s of more) d.append(sourceCard(s));
      out.append(d);
    }
  } catch (e) {
    out.replaceChildren(el("div", "card bad", apiMessage(e)));
  } finally { btn.disabled = false; }
}

// Reads /api/ask/stream: shows the answer while a local model writes it, returns the final checked answer.
async function askStream(body, out) {
  const resp = await fetch("/api/ask/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!resp.ok) throw new Error((await resp.text()) || resp.statusText);
  const reader = resp.body.getReader(), dec = new TextDecoder();
  const live = el("div", "card muted", ""); live.style.whiteSpace = "pre-wrap";
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const ev = JSON.parse(buf.slice(0, i)); buf = buf.slice(i + 1);
      if (ev.type === "delta") { if (!live.isConnected) out.replaceChildren(live); live.textContent += ev.text; }
      else if (ev.type === "reset") live.textContent = "";
      else if (ev.type === "error") throw new Error(JSON.stringify({ detail: ev.detail }));
      else if (ev.type === "done") return ev;
    }
  }
  throw new Error("The answer was cut off. Try again.");
}

function sourceCard(s) {
  const c = el("div", "card small"); c.style.marginBottom = "8px";
  c.append(el("b", "", `${s.ref}, p. ${s.page}`), el("div", "muted", s.doc.title || ""));
  const quote = el("div", "", s.text.length > 400 ? s.text.slice(0, 400) + "…" : s.text); quote.style.margin = "6px 0";
  const row = el("div", "row");
  const read = el("button", "", "Read at page " + s.page);
  read.onclick = () => openReader(s.doc.id, s.page, s.text.slice(0, 120));
  const cite = el("button", "", "Copy reference");
  cite.onclick = async () => {
    try {
      const style = document.getElementById("checkStyle").value;
      const f = await api("/api/format", { style, citations: [[s.doc.key]] });
      await navigator.clipboard?.writeText(f.bibliography[0].replace(/<[^>]+>/g, ""));
      toast("✔ Reference copied");
    } catch (e) { toast(apiMessage(e)); }
  };
  row.append(read, cite); c.append(quote, row);
  return c;
}
document.getElementById("btnAsk").onclick = runAsk;
document.getElementById("askText").onkeydown = e => { if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); runAsk(); } };
document.getElementById("checkText").onkeydown = e => { if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); runCheck(); } };

// ------------------------------------------------------------ settings
async function loadSettings() {
  const s = await api("/api/settings");
  const st = await api("/api/styles");
  const status = await api("/api/status");
  document.getElementById("settingsForm").innerHTML = `
    <label for="s_gemini_api_key">Gemini API key</label><div>
      <input id="s_gemini_api_key" type="password" autocomplete="off" placeholder="${s.gemini_key_set ? "Saved. Paste a new key to replace it" : "Paste your key (free at aistudio.google.com)"}" style="width:100%">
      <div class="small muted">Stored only on this computer. Paper passages, your questions and sentences are sent to Google Gemini to search and answer.</div></div>
    <label>Search index</label><div class="row"><button type="button" class="small" id="s_reindex">Re-index library</button>
      <span class="small muted">${status.reindex_needed ? "<b>Needed:</b> your papers were indexed with a different AI model." : "Only needed after the AI model changes. Re-reads every PDF."}</span></div>`;
  document.getElementById("settingsForm").innerHTML += `
    <label>Start with Windows</label><div class="row"><input id="s_startup" type="checkbox" ${s.start_with_windows ? "checked" : ""}>
      <span class="small muted">Starts Reference Tracker quietly in the tray when you sign in, so the Word panel always works. Applies immediately.</span></div>
    <label>Default style</label><select id="s_default_style">${Object.entries(st.styles).map(([k, v]) => `<option value="${esc(k)}" ${k === s.default_style ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>
    <label>Minimum score</label><input id="s_min_score" type="number" min="50" max="95" value="${esc(s.min_score)}">
    <label>Use AI verdicts</label><input id="s_use_llm" type="checkbox" ${s.use_llm ? "checked" : ""} style="justify-self:start">
    <label>Online sources</label><div class="row">${Object.keys(s.online_sources).map(k => `<label><input type="checkbox" data-src="${esc(k)}" ${s.online_sources[k] ? "checked" : ""}> ${esc(k)}</label>`).join("")}</div>
    <label>Fetch metadata by DOI</label><div class="row"><input id="s_fetch_metadata_online" type="checkbox" ${s.fetch_metadata_online ? "checked" : ""}><span class="small muted">sends only your library PDFs' DOIs to Crossref</span></div>
    <label>Research field</label><input id="s_field_hint" value="${esc(s.field_hint)}">
    <label>Local model when Gemini runs out</label><input id="s_ollama_fallback" type="checkbox" ${s.ollama_fallback ? "checked" : ""} style="justify-self:start" title="Uses Ollama on this computer for answers and verdicts when Gemini's free daily limit is used up">
    <label>Ollama model</label><input id="s_ollama_model" value="${esc(s.ollama_model)}" title="Install with: ollama pull <name>">
    <label>OpenAlex key</label><input id="s_openalex_api_key" value="${esc(s.openalex_api_key)}" placeholder="optional, free from openalex.org">
    <label>Semantic Scholar key</label><input id="s_s2_api_key" value="${esc(s.s2_api_key)}" placeholder="optional, free; avoids rate limits">`;
  document.getElementById("s_reindex").onclick = async e => {
    if (!confirm("Re-read and re-index every PDF with Gemini? This uses your Gemini quota and can take a long time for a big library. Search is unavailable until it finishes.")) return;
    try { const r = await api("/api/reindex-all", {}); toast(`Re-indexing ${r.queued} papers`); }
    catch (err) { toast(err.message); }
  };
  document.getElementById("s_startup").onchange = async e => {
    const r = await api("/api/start-with-windows", { enabled: e.target.checked });
    e.target.checked = r.start_with_windows;
    document.getElementById("savedMsg").textContent = r.start_with_windows ? "Will start with Windows ✔" : "Won't start with Windows";
  };
}
document.getElementById("btnSaveSettings").onclick = async () => {
  const g = id => document.getElementById(id);
  const src = {}; document.querySelectorAll("[data-src]").forEach(c => src[c.dataset.src] = c.checked);
  await api("/api/settings", {
    gemini_api_key: g("s_gemini_api_key").value.trim(),
    default_style: g("s_default_style").value, min_score: Math.max(50, +g("s_min_score").value || 50),
    use_llm: g("s_use_llm").checked, online_sources: src,
    fetch_metadata_online: g("s_fetch_metadata_online").checked, field_hint: g("s_field_hint").value,
    ollama_fallback: g("s_ollama_fallback").checked, ollama_model: g("s_ollama_model").value.trim(),
    openalex_api_key: g("s_openalex_api_key").value.trim(), s2_api_key: g("s_s2_api_key").value.trim(),
  });
  g("savedMsg").textContent = "";
  toast("✔ Settings saved");
  loadSettings();  // shows "Saved" for the key without ever putting the key back in the page
};

async function loadBackups() {
  try {
    const b = await api("/api/backups");
    document.getElementById("backupInfo").textContent = b.backups.length
      ? `Last backup: ${new Date(b.backups[0].time * 1000).toLocaleString()} · ${b.backups.length} kept` : "No backup yet";
  } catch (e) {}
}
document.getElementById("btnBackup").onclick = async () => { await api("/api/backups", {}); toast("✔ Library backed up"); loadBackups(); };
document.getElementById("btnBackupFolder").onclick = () => api("/api/backups/open", {});
const _loadSettings = loadSettings;
loadSettings = async () => { await _loadSettings(); loadBackups(); };

(async () => {
  const st = await api("/api/styles");
  document.getElementById("checkStyle").innerHTML = Object.entries(st.styles).map(([k, v]) => `<option value="${k}" ${k === st.default ? "selected" : ""}>${esc(v)}</option>`).join("");
  let tab = "home"; try { tab = localStorage.getItem("rt_tab") || "home"; } catch (e) {}
  await loadDocs(); loadFolders(); poll();
  go(TAB_TITLES[tab] ? tab : "home");
})();
