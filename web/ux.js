/* Home dashboard, command palette (Ctrl+K), keyboard shortcuts, welcome guide, theme switch, drop-to-add. */
(() => {
  const { api, esc, escT } = RT;
  const $ = id => document.getElementById(id);

  // ------------------------------------------------------------ theme
  function setTheme(t) {
    if (t === "auto") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t;
    try { localStorage.setItem("rt_theme", t); } catch (e) {}
    document.querySelectorAll("#themes button").forEach(b => b.classList.toggle("on", b.dataset.theme === t));
  }
  let theme = "auto"; try { theme = localStorage.getItem("rt_theme") || "auto"; } catch (e) {}
  setTheme(theme);
  $("themes").onclick = e => { const b = e.target.closest("button"); if (b) setTheme(b.dataset.theme); };

  // ------------------------------------------------------------ home dashboard
  const ago = t => {
    const s = Date.now() / 1000 - t;
    if (s < 3600) return Math.max(1, Math.round(s / 60)) + " min ago";
    if (s < 86400) return Math.round(s / 3600) + " h ago";
    if (s < 86400 * 30) return Math.round(s / 86400) + " d ago";
    return new Date(t * 1000).toLocaleDateString();
  };
  const greet = () => { const h = new Date().getHours(); return h < 5 ? "Working late" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };
  const docLi = d => `<div class="li" data-doc="${d.id}"><div class="ico">${d.has_pdf ? "📄" : "⏳"}</div>
      <div style="min-width:0"><div class="tt">${escT(d.title)}</div><div class="ss">${esc(d.authors || "")}${d.year ? " · " + esc(d.year) : ""}${d.journal ? " · <i>" + esc(d.journal) + "</i>" : ""}</div></div></div>`;
  const COLORS = { yellow: "#f5c400", green: "#3cc46a", blue: "#4a9cff", pink: "#ff6fae" };

  async function loadHome() {
    let D;
    try { D = await api("/api/dashboard"); } catch (e) { return; }
    const T = D.totals;
    $("heroHello").textContent = greet();
    $("heroSub").textContent = T.papers
      ? `${T.papers.toLocaleString()} papers in your library${T.added_week ? `, ${T.added_week} added this week` : ""}. Select a sentence in Word, or paste one here, to find the line that supports it.`
      : "Let's build your library. Add the folder where you keep downloaded papers; subfolders become collections.";
    const pctRead = T.ready ? Math.round(100 * T.highlighted_papers / T.ready) : 0;
    $("stats").innerHTML = `
      <div class="card stat fade-in"><div class="l">Papers</div><div class="v">${T.papers.toLocaleString()}</div>
        <div class="s">${T.ready.toLocaleString()} searchable · ${T.no_pdf} without PDF</div></div>
      <div class="card stat fade-in"><div class="l">Passages indexed</div><div class="v">${T.passages.toLocaleString()}</div>
        <div class="s">every sentence ready for matching</div></div>
      <div class="card stat fade-in"><div class="l">Cited in your writing</div><div class="v">${T.cited}</div>
        <div class="s">papers cited through the Word panel</div></div>
      <div class="card stat fade-in row" style="flex-wrap:nowrap;gap:14px"><div class="ring" style="--p:${pctRead}">${pctRead}%</div>
        <div><div class="l">Papers you've annotated</div><div class="s" style="margin-top:2px">${T.highlights} highlights · ${T.notes} with notes</div></div></div>`;

    const H = D.health;
    const hrow = (n, label, sub, view, cls) => `<div class="health"><div class="n" style="color:var(--${n ? cls : "good"})">${n}</div>
        <div style="flex:1"><div style="font-weight:550">${label}</div><div class="small muted">${sub}</div></div>
        ${n ? `<button class="small" data-view='${esc(JSON.stringify(view))}'>Review</button>` : `<span class="pill good">✔</span>`}</div>`;
    const healthScore = T.papers ? Math.max(0, Math.round(100 - 100 * (H.retracted.length * 5 + H.errors.length + H.check_details.length + H.duplicates.length / 2) / T.papers)) : 100;
    $("dash").innerHTML = `
      <div class="card fade-in"><h2>Recently added <button class="small ghost" style="margin-left:auto" data-go="library">Open library →</button></h2>
        ${D.recent.length ? D.recent.map(docLi).join("") : `<div class="empty" style="padding:20px"><p>No papers yet.</p><button class="primary" data-go="addfolder">📁 Add a folder</button></div>`}</div>
      <div class="card fade-in"><h2>Library health <span class="pill ${healthScore >= 90 ? "good" : healthScore >= 70 ? "warn" : "bad"}">${healthScore}/100</span></h2>
        ${hrow(H.retracted.length, "Retracted papers", "never cite these; replace them", { kind: "ids", ids: H.retracted, label: "Retracted papers" }, "bad")}
        ${hrow(H.errors.length, "PDFs that couldn't be read", "scanned images or damaged files", { kind: "ids", ids: H.errors, label: "Unreadable PDFs" }, "bad")}
        ${hrow(H.check_details.length, "Details to check", "no DOI found; title/authors taken from the PDF", { kind: "ids", ids: H.check_details, label: "Details to check" }, "warn")}
        ${hrow(H.duplicates.length, "Possible duplicates", "same title appears more than once", { kind: "ids", ids: H.duplicates, label: "Possible duplicates" }, "warn")}
        ${hrow(H.no_pdf.length, "Papers without a PDF", "citable, but not searchable line-by-line", { kind: "nopdf" }, "warn")}</div>
      <div class="card fade-in"><h2>Cited in your writing <span class="pill info">${T.cited}</span></h2>
        ${D.cited.length ? D.cited.map(d => docLi(d).replace('<div class="ss">', `<div class="ss">cited ${ago(d.last_at)} · `)).join("")
          : `<p class="small muted">Papers you cite from the Word panel appear here, so you can see what your writing relies on.</p>`}</div>
      <div class="card fade-in"><h2>Latest highlights <button class="small ghost" style="margin-left:auto" data-go="notes">All →</button></h2>
        ${D.highlights.length ? D.highlights.map(h => `<div class="li" data-hl="${h.doc_id}" data-page="${h.page}" data-text="${esc((h.text || "").slice(0, 200))}">
            <div class="ico" style="background:${COLORS[h.color] || "#ccc"}33;color:${COLORS[h.color] || "#999"}">❝</div>
            <div style="min-width:0"><div class="tt" style="font-weight:450">${esc(h.text)}</div><div class="ss">${escT(h.title)} · p. ${h.page}</div></div></div>`).join("")
          : `<p class="small muted">Open a paper with <b>Read</b> and highlight a sentence. Your highlights and notes show up here.</p>`}</div>
      ${D.requests.length ? `<div class="card fade-in"><h2>PDFs to download <button class="small ghost" style="margin-left:auto" data-go="requests">All →</button></h2>
        ${D.requests.map(r => `<div class="li" data-go="requests"><div class="ico">${r.status === "received" ? "✔" : "📥"}</div><div style="min-width:0">
          <div class="tt">${escT(r.title)}</div><div class="ss">${r.status === "received" ? "received, check your sentence again" : `${Math.round(r.score || 0)}% match by abstract`}</div></div></div>`).join("")}</div>` : ""}`;
  }
  RT.loadHome = loadHome;

  document.addEventListener("click", e => {
    const g = e.target.closest("[data-go]");
    if (g) {
      const t = g.dataset.go;
      if (t === "addfolder") { RT.go("library"); $("btnFolder").click(); }
      else if (t === "palette") openPalette();
      else RT.go(t);
      return;
    }
    const v = e.target.closest("[data-view]");
    if (v) { RT.showLibrary(JSON.parse(v.dataset.view)); return; }
    const d = e.target.closest("#tab-home [data-doc]");
    if (d) { const doc = RT.DOCS?.find(x => x.id === +d.dataset.doc); if (doc?.has_pdf && doc.status === "ready") RT.openReader(doc.id); else if (doc) RT.editDoc(doc); return; }
    const h = e.target.closest("[data-hl]");
    if (h) RT.openReader(+h.dataset.hl, +h.dataset.page, h.dataset.text);
  });

  // ------------------------------------------------------------ command palette
  const COMMANDS = [
    ["🏠", "Go to Home", () => RT.go("home"), "G H"],
    ["📚", "Go to Library", () => RT.go("library"), "G L"],
    ["🔎", "Find references for a sentence", () => RT.go("check"), "G C"],
    ["💬", "Ask your library a question", () => RT.go("ask"), "G A"],
    ["🖍", "Highlights & notes", () => RT.go("notes"), "G N"],
    ["📥", "PDF requests", () => RT.go("requests"), "G R"],
    ["⚙", "Settings", () => RT.go("settings"), "G S"],
    ["📁", "Add a folder of PDFs", () => { RT.go("library"); $("btnFolder").click(); }, "Ctrl O"],
    ["📄", "Add PDF files", () => { RT.go("library"); $("btnFiles").click(); }],
    ["↻", "Rescan watched folders", () => $("btnRescan").click()],
    ["⬇", "Import BibTeX / RIS", () => { RT.go("library"); $("btnImport").click(); }],
    ["⬆", "Export references", () => { RT.go("library"); $("btnExport").click(); }],
    ["⚠", "Show papers that need attention", () => RT.showLibrary({ kind: "check" })],
    ["⏳", "Show papers without a PDF", () => RT.showLibrary({ kind: "nopdf" })],
    ["💾", "Back up library now", async () => { await api("/api/backups", {}); RT.toast("✔ Library backed up"); }],
    ["☀", "Light theme", () => setTheme("light")], ["☾", "Dark theme", () => setTheme("dark")], ["◐", "Follow Windows theme", () => setTheme("auto")],
    ["⌨", "Keyboard shortcuts", () => showHelp(), "?"],
    ["👋", "Show the welcome guide", () => showWelcome(true)],
  ];
  let pal = null, palItems = [], palOn = 0;
  function openPalette(initial = "") {
    if (pal) return;
    pal = document.createElement("div"); pal.className = "palette";
    pal.innerHTML = `<div class="box"><input placeholder="Search papers by title, author, year, DOI… or type a command" value="${esc(initial)}">
      <div class="list"></div><div class="hint"><span><kbd>↑</kbd> <kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>Esc</kbd> close</span><span style="margin-left:auto">Tip: type <b>&gt;</b> for commands only</span></div></div>`;
    document.body.appendChild(pal);
    const inp = pal.querySelector("input");
    inp.oninput = () => renderPalette(inp.value);
    inp.onkeydown = e => {
      if (e.key === "ArrowDown") { e.preventDefault(); palOn = Math.min(palOn + 1, palItems.length - 1); hilite(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); palOn = Math.max(palOn - 1, 0); hilite(); }
      else if (e.key === "Enter") { e.preventDefault(); palItems[palOn]?.run(); }
      else if (e.key === "Escape") closePalette();
    };
    pal.onclick = e => { if (e.target === pal) closePalette(); const it = e.target.closest(".it"); if (it) palItems[+it.dataset.i]?.run(); };
    pal.onmousemove = e => { const it = e.target.closest(".it"); if (it && +it.dataset.i !== palOn) { palOn = +it.dataset.i; hilite(); } };
    renderPalette(initial); inp.focus();
  }
  function closePalette() { pal?.remove(); pal = null; }
  function hilite() {
    pal.querySelectorAll(".it").forEach(el => el.classList.toggle("on", +el.dataset.i === palOn));
    pal.querySelector(".it.on")?.scrollIntoView({ block: "nearest" });
  }
  function renderPalette(q) {
    const cmdOnly = q.startsWith(">"); q = q.replace(/^>/, "").trim().toLowerCase();
    const words = q.split(/\s+/).filter(Boolean);
    const cmds = COMMANDS.filter(c => words.every(w => c[1].toLowerCase().includes(w))).slice(0, cmdOnly ? 30 : (q ? 5 : 8));
    let docs = [];
    if (!cmdOnly && words.length && RT.DOCS) {
      docs = RT.DOCS.map(d => {
        const t = String(d.title || "").toLowerCase(), au = (d.authors || []).map(a => a.family).join(" ").toLowerCase();
        const hay = `${t} ${au} ${d.year || ""} ${(d.journal || "").toLowerCase()} ${(d.doi || "").toLowerCase()} ${d.tags.join(" ").toLowerCase()}`;
        if (!words.every(w => hay.includes(w))) return null;
        return { d, s: (t.startsWith(words[0]) ? 3 : 0) + (au.includes(words[0]) ? 2 : 0) + (t.includes(q) ? 2 : 0) };
      }).filter(Boolean).sort((a, b) => b.s - a.s).slice(0, 12).map(x => x.d);
    }
    palItems = []; let html = "";
    if (docs.length) {
      html += `<div class="grp">Papers</div>`;
      docs.forEach(d => {
        const i = palItems.length;
        palItems.push({ run: () => { closePalette(); d.has_pdf && d.status === "ready" ? RT.openReader(d.id) : RT.editDoc(d); } });
        html += `<div class="it" data-i="${i}"><span class="ico">${d.has_pdf ? "📄" : "⏳"}</span><span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escT(d.title)}</span>
          <span class="sub">${esc(RT.authorsShort(d.authors))} · ${esc(d.year || "")}</span></div>`;
      });
    }
    if (cmds.length) {
      html += `<div class="grp">Actions</div>`;
      cmds.forEach(c => {
        const i = palItems.length;
        palItems.push({ run: () => { closePalette(); c[2](); } });
        html += `<div class="it" data-i="${i}"><span class="ico">${c[0]}</span>${esc(c[1])}${c[3] ? `<span class="sub"><kbd>${c[3]}</kbd></span>` : ""}</div>`;
      });
    }
    if (!cmdOnly && words.length) {
      const i = palItems.length, text = q;
      palItems.push({ run: () => { closePalette(); RT.go("check"); $("checkText").value = text; RT.runCheck(); } });
      html += `<div class="grp">Find references</div><div class="it" data-i="${i}"><span class="ico">🔎</span>Find references for “${esc(q.slice(0, 70))}”</div>`;
    }
    pal.querySelector(".list").innerHTML = html || `<div class="empty" style="padding:24px">Nothing found</div>`;
    palOn = 0; hilite();
  }
  $("openPalette").onclick = () => openPalette();

  // ------------------------------------------------------------ help & welcome
  function modal(html) {
    $("modalBody").innerHTML = html; $("modal").classList.remove("hidden");
    $("modalBody").querySelectorAll("[data-close]").forEach(b => b.onclick = () => $("modal").classList.add("hidden"));
  }
  $("modal").addEventListener("click", e => { if (e.target.id === "modal") $("modal").classList.add("hidden"); });
  function showHelp() {
    modal(`<h2>Keyboard shortcuts</h2><div class="keys" style="margin:12px 0 16px">
      <span><kbd>Ctrl</kbd> <kbd>K</kbd></span><span>Search papers and actions</span>
      <span><kbd>/</kbd></span><span>Filter the library</span>
      <span><kbd>Ctrl</kbd> <kbd>O</kbd></span><span>Add a folder of PDFs</span>
      <span><kbd>Ctrl</kbd> <kbd>Enter</kbd></span><span>Find references (in the sentence box)</span>
      <span><kbd>G</kbd> then <kbd>H</kbd> / <kbd>L</kbd> / <kbd>C</kbd> / <kbd>N</kbd> / <kbd>R</kbd> / <kbd>S</kbd></span><span>Home, Library, Check, Notes, Requests, Settings</span>
      <span><kbd>Ctrl</kbd> <kbd>A</kbd></span><span>Select every paper in view (Library)</span>
      <span><kbd>Esc</kbd></span><span>Clear selection or close a window</span>
      <span>Double-click</span><span>Open a paper (or edit its details)</span>
      <span><kbd>?</kbd></span><span>This list</span></div>
      <button class="primary" data-close>Got it</button>`);
  }
  $("btnHelp").onclick = showHelp;
  function showWelcome(force) {
    let seen = false; try { seen = localStorage.getItem("rt_welcome") === "1"; } catch (e) {}
    if (seen && !force) return;
    modal(`<div class="welcome"><div class="brand" style="padding:0 0 6px"><div class="logo" style="width:44px;height:44px;border-radius:12px"></div><div><b style="font-size:18px">Welcome to Reference Tracker</b><span>A reference manager, a reference finder and questions answered from your papers</span></div></div>
      <div class="steps">
        <div class="step"><div class="n">1</div><div><b>Add your papers</b><div class="small muted">Choose the folder with your PDFs. Each paper is read once; subfolders become collections. You can also drop PDFs onto the window or import a .bib/.ris file from Mendeley or Zotero.</div></div></div>
        <div class="step"><div class="n">2</div><div><b>Select a sentence in Word</b><div class="small muted">Open <b>References → Find References</b>. The panel tells you whether the sentence needs a citation and shows the exact supporting line from your PDFs, with a usable score.</div></div></div>
        <div class="step"><div class="n">3</div><div><b>Cite and build the bibliography</b><div class="small muted">Click <b>Cite here</b>, then <b>Insert bibliography</b>. Choose from 10 styles; numbering updates automatically.</div></div></div>
        <div class="step"><div class="n">🔒</div><div><b>What goes to Google</b><div class="small muted">Gemini reads the text of your papers (to index them), your questions and the sentences you check. Online search sends only short keywords you can see and edit.</div></div></div>
      </div>
      <div class="row"><button class="primary" id="wGo">📁 Add my papers folder</button><button data-close>Explore first</button><div class="spacer"></div><span class="small muted">Press <kbd>Ctrl</kbd> <kbd>K</kbd> anytime</span></div></div>`);
    try { localStorage.setItem("rt_welcome", "1"); } catch (e) {}
    $("wGo").onclick = () => { $("modal").classList.add("hidden"); RT.go("library"); $("btnFolder").click(); };
  }
  const firstRun = () => { if (!RT.DOCS) return setTimeout(firstRun, 500); if (RT.DOCS.length === 0) showWelcome(false); else { try { if (!localStorage.getItem("rt_welcome")) { localStorage.setItem("rt_welcome", "1"); RT.toast("Tip: press Ctrl+K to search papers and actions", 5000); } } catch (e) {} } };
  setTimeout(firstRun, 800);

  // ------------------------------------------------------------ shortcuts
  let gPending = 0;
  const typing = el => el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
  document.addEventListener("keydown", e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); pal ? closePalette() : openPalette(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "o") { e.preventDefault(); RT.go("library"); $("btnFolder").click(); return; }
    if (e.key === "Escape") {
      if (pal) return closePalette();
      if (!$("modal").classList.contains("hidden")) return $("modal").classList.add("hidden");
      if (!$("bulkBar").classList.contains("hidden")) return $("bulkClear").click();
      if (typing(document.activeElement)) document.activeElement.blur();
      return;
    }
    if (typing(document.activeElement) || pal || e.ctrlKey || e.altKey || e.metaKey) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a" && !typing(document.activeElement) && !$("tab-library").classList.contains("hidden")) {
        e.preventDefault(); $("selAll").checked = true; $("selAll").onchange({ target: $("selAll") });
      }
      return;
    }
    if (e.key === "/") { e.preventDefault(); RT.go("library"); $("filter").focus(); return; }
    if (e.key === "?") { showHelp(); return; }
    if (e.key.toLowerCase() === "g") { gPending = Date.now(); return; }
    if (Date.now() - gPending < 1200) {
      const t = { h: "home", l: "library", c: "check", a: "ask", n: "notes", r: "requests", s: "settings" }[e.key.toLowerCase()];
      gPending = 0; if (t) RT.go(t);
    }
  });

  // ------------------------------------------------------------ drop PDFs onto the window
  let dz = null, dzT = 0;
  const hasFiles = e => [...(e.dataTransfer?.types || [])].includes("Files");
  window.addEventListener("dragover", e => {
    if (!hasFiles(e)) return; e.preventDefault();
    if (!dz) { dz = document.createElement("div"); dz.className = "dropzone"; dz.innerHTML = `<div>📥 Drop PDFs or folders to add them to your library</div>`; document.body.appendChild(dz); }
    clearTimeout(dzT); dzT = setTimeout(() => { dz?.remove(); dz = null; }, 250);
  });
  window.addEventListener("drop", e => {
    if (!hasFiles(e)) return; e.preventDefault(); dz?.remove(); dz = null;
    if (!window.pywebview) RT.toast("Dropping files works in the desktop app. Here, use Add folder / Add PDFs.");
    // in the desktop app, the native side receives the full file paths and adds them (see desktop.py)
  });
})();
