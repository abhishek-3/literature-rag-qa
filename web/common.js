/* Shared by the Library app and the Word add-in: API calls + the analysis flow + result cards. */
const RT = (() => {
  const API = location.origin;
  async function api(path, body, method) {
    const r = await fetch(API + path, {
      method: method || (body === undefined ? "GET" : "POST"),
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!r.ok) throw new Error((await r.text()) || r.statusText);
    return r.json();
  }
  // some publisher metadata arrives already HTML-encoded ("Chemical &amp; Engineering"): decode once, then escape
  const esc = s => String(s ?? "").replace(/&(amp|lt|gt|quot|#39);/g, (m, e) => ({ amp: "&", lt: "<", gt: ">", quot: '"', "#39": "'" }[e])).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // titles may carry <sub>/<sup>/<i> for chemical formulas (Ti<sub>3</sub>C<sub>2</sub>)
  const escT = s => esc(s).replace(/&lt;(\/?)(sub|sup|i)&gt;/g, "<$1$2>");
  function authorsShort(a) {
    if (!a || !a.length) return "Unknown authors";
    if (a.length === 1) return a[0].family;
    if (a.length === 2) return `${a[0].family} & ${a[1].family}`;
    return `${a[0].family} et al.`;
  }
  function scoreClass(v) { return v >= 80 ? "good" : v >= 50 ? "warn" : "bad"; }
  const VERDICT = {
    "supports": ["good", "✔ Supports"], "partially supports": ["warn", "◐ Partially supports"],
    "contradicts": ["bad", "✖ Contradicts"], "unrelated": ["bad", "– Not related"],
  };

  function toast(msg, ms = 3800) {
    let box = document.getElementById("toasts");
    if (!box) { box = document.createElement("div"); box.id = "toasts"; document.body.appendChild(box); }
    const t = document.createElement("div"); t.className = "toast"; t.textContent = msg;
    box.appendChild(t);
    setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 300); }, ms);
  }

  let SETTINGS = null;
  async function settings() { return SETTINGS || (SETTINGS = await api("/api/settings")); }

  // ---------------------------------------------------------------- card
  function card(item, opts) {
    const d = item.doc, el = document.createElement("div");
    el.className = "result";
    const src = item.kind === "library"
      ? `<span class="pill info">Your library · p. ${item.page}</span>`
      : { in_library: `<span class="pill good">In your library</span>`,
          open_access: `<span class="pill good">Open access</span>`,
          paywalled: `<span class="pill warn">Abstract only · full text paywalled</span>` }[item.status];
    el.innerHTML = `
      <div class="row" style="align-items:flex-start;flex-wrap:nowrap">
        <div style="flex:1;min-width:0">
          <div class="t">${escT(d.title)}</div>
          <div class="small muted">${esc(authorsShort(d.authors))} · ${esc(d.year || "n.d.")} · <i>${esc(d.journal || "")}</i>
            ${d.doi ? ` · <a href="https://doi.org/${esc(d.doi)}" target="_blank">doi</a>` : ""}</div>
          <div class="row small" style="margin-top:4px">${src || ""}
            ${d.retracted ? `<span class="pill bad">RETRACTED, do not cite</span>` : ""}
            <span class="verdict"><span class="spinner"></span> <span class="muted">checking support…</span></span></div>
        </div>
        <div style="text-align:right">
          <div class="score ${scoreClass(item.similarity)}" title="Usable score">${Math.round(item.similarity)}%</div>
          <div class="small muted label">${item.match === "keywords" ? "word match" : "similarity"}</div>
        </div>
      </div>
      <blockquote class="ev">${esc(item.evidence)}</blockquote>
      <div class="small muted note"></div>
      ${item.verbatim >= 60 ? `<div class="warnbox">⚠ Your text is <b>${item.verbatim}%</b> word-for-word identical to this source. A plagiarism checker will flag it.
        Put it in quotation marks with this citation, or paraphrase it in your own words.</div>` : ""}
      ${item.kind === "online" && item.status === "paywalled" ? `<div class="fulltext small muted"></div>` : ""}
      <div class="row actions" style="margin-top:8px"></div>`;
    const actions = el.querySelector(".actions");
    const btn = (label, fn, primary) => {
      const b = document.createElement("button"); b.className = "small" + (primary ? " primary" : "");
      b.textContent = label; b.onclick = () => fn(b); actions.appendChild(b); return b;
    };
    if (opts.onCite && !d.retracted) btn("Cite here", async b => {
      b.disabled = true;
      try {
        let doc = d;
        if (item.kind === "online") doc = item.library_doc_id ? { key: (await api("/api/documents")).find(x => x.id === item.library_doc_id).key } : await api("/api/import-online", { doc: d });
        await opts.onCite(doc.key, item);
        b.textContent = "✔ Cited";
      } catch (e) { b.textContent = "Error"; b.title = e.message; b.disabled = false; }
    }, true);
    if (item.kind === "library") btn(RT.openReader ? "Read at this line" : "Open PDF", () =>
      RT.openReader ? RT.openReader(d.id, item.page, item.evidence) : api(`/api/documents/${d.id}/open`, {}));
    btn("Copy line", b => { navigator.clipboard?.writeText(el.querySelector(".ev").textContent); b.textContent = "Copied"; });
    if (item.kind === "online" && item.status === "open_access" && /^https?:\/\//i.test(d.oa_url || "")) btn("Download PDF ↗", () => (window.pywebview?.api ? window.pywebview.api.open_external(d.oa_url) : window.open(d.oa_url, "_blank")));
    if (item.kind === "online" && item.status === "paywalled") btn("Add to PDF requests", async b => {
      await api("/api/requests", { doc: d, text: opts.text, score: item.usable ?? item.similarity });
      b.textContent = "✔ Requested"; b.disabled = true;
    });
    el._item = item;
    return el;
  }

  function applyVerdict(el, v, minScore) {
    const item = el._item;
    const vbox = el.querySelector(".verdict");
    if (v.skipped || v.error) { vbox.innerHTML = `<span class="muted">${v.error ? "AI check failed" : ""}</span>`; return item.similarity >= minScore; }
    const [cls, label] = VERDICT[v.verdict] || ["info", v.verdict];
    vbox.innerHTML = `<span class="pill ${cls}">${esc(label)}</span>`;
    el.querySelector(".score").textContent = `${Math.round(v.usable)}%`;
    el.querySelector(".score").className = `score ${scoreClass(v.usable)}`;
    el.querySelector(".label").textContent = "usable";
    el.querySelector(".label").title = `similarity ${Math.round(item.similarity)}% · AI support ${v.support_score}%`;
    if (v.evidence) el.querySelector(".ev").textContent = v.evidence;
    el.querySelector(".note").textContent = v.note ? "AI: " + v.note : "";
    const ft = el.querySelector(".fulltext");
    if (ft) ft.innerHTML = v.likely_in_full_text
      ? `📥 <b>The full paper likely contains your reference.</b> Please download it and add it to your library to find the exact line.`
      : "";
    item.usable = v.usable;
    if (v.verdict === "contradicts" && item.similarity >= 60) {
      el.insertAdjacentHTML("beforeend", `<div class="badbox">This source appears to state the opposite of your sentence. Don't cite it as support; consider discussing it as a contrasting result.</div>`);
      return true; // show contradictions: they're important to know
    }
    return v.usable >= minScore;
  }

  // ---------------------------------------------------------------- flow
  async function analyse(text, root, opts = {}) {
    const S = await settings();
    const minScore = S.min_score ?? 50;
    root.innerHTML = `
      <div class="card nc"><b>Needs a citation?</b> <span class="spinner"></span></div>
      <div class="section-title">📚 From your library</div><div class="lib">
        <div class="result"><div class="skel" style="height:14px;width:70%"></div><div class="skel" style="height:11px;width:40%;margin-top:8px"></div><div class="skel" style="height:44px;margin-top:10px"></div></div>
        <div class="result"><div class="skel" style="height:14px;width:60%"></div><div class="skel" style="height:11px;width:35%;margin-top:8px"></div><div class="skel" style="height:44px;margin-top:10px"></div></div></div>
      <div class="libHidden small muted"></div>
      <div class="section-title">🌐 From online databases</div>
      <div class="online card">
        <div class="small muted">Searches OpenAlex, Semantic Scholar &amp; arXiv for free. Only short keywords are sent, never your sentence.</div>
        <button class="small" style="margin-top:6px">Prepare online search</button>
      </div>`;
    const ncBox = root.querySelector(".nc"), libBox = root.querySelector(".lib");
    let local;
    try { local = await api("/api/search-local", { text, collection_id: opts.collectionId || null }); }
    catch (e) {
      let msg = e.message; try { msg = JSON.parse(e.message).detail || msg; } catch (_) {}
      ncBox.remove(); libBox.innerHTML = `<div class="card bad"></div>`; libBox.firstChild.textContent = msg;
      root.querySelector(".online button").onclick = () => onlineFlow(text, root.querySelector(".online"), opts, minScore);
      return;
    }
    const h = local.heuristic;
    const ncHtml = r => `<b>Needs a citation?</b> ${r.needs_citation ? `<span class="pill warn">Yes</span>` : `<span class="pill good">Probably not</span>`}
        <span class="small muted"> ${esc(r.claim_type)} · ${esc(r.reason)} <i>(${esc(r.source || "rules")})</i></span>`;
    ncBox.innerHTML = ncHtml(h) + (S.use_llm ? ` <span class="spinner"></span>` : "");

    libBox.innerHTML = "";
    const cands = local.results.filter(r => r.similarity >= 30);
    if (!cands.length) libBox.innerHTML = `<div class="muted small">No passage in your library comes close to this sentence. Try the online search below.</div>`;
    const cards = cands.map(r => { const c = card(r, { ...opts, text }); libBox.appendChild(c); return c; });

    if (S.use_llm) {
      try { ncBox.innerHTML = ncHtml(await api("/api/needs-citation", { text })); } catch (e) { ncBox.innerHTML = ncHtml(h); }
    }
    let hidden = 0;
    for (const c of cards) {
      let keep;
      try { keep = applyVerdict(c, await api("/api/judge", { text, chunk_id: c._item.chunk_id, similarity: c._item.similarity, evidence: c._item.evidence }), minScore); }
      catch (e) { keep = applyVerdict(c, { error: e.message }, minScore); }
      if (!keep) { c.classList.add("hidden"); hidden++; }
    }
    sortCards(libBox);
    if (cards.length && hidden === cards.length) libBox.insertAdjacentHTML("afterbegin", `<div class="muted small">No library passage reached ${minScore}%.</div>`);
    if (hidden) root.querySelector(".libHidden").textContent = `${hidden} weaker match(es) below ${minScore}% hidden.`;

    root.querySelector(".online button").onclick = () => onlineFlow(text, root.querySelector(".online"), opts, minScore);
    if (opts.autoOnline) root.querySelector(".online button").click();
  }

  function sortCards(box) {
    [...box.querySelectorAll(".result")].sort((a, b) => (b._item.usable ?? b._item.similarity) - (a._item.usable ?? a._item.similarity))
      .forEach(c => box.appendChild(c));
  }

  function failure(el, e) {  // show the server's message instead of leaving a spinner
    let msg = e.message; try { msg = JSON.parse(e.message).detail || msg; } catch (_) {}
    el.innerHTML = `<div class="card bad"></div>`; el.firstChild.textContent = msg;
  }

  async function onlineFlow(text, box, opts, minScore) {
    box.innerHTML = `<span class="spinner"></span> <span class="small muted">extracting keywords…</span>`;
    let query;
    try { ({ query } = await api("/api/online/keywords", { text })); } catch (e) { failure(box, e); return; }
    box.innerHTML = `
      <div class="small"><b>Only this will be sent</b> to OpenAlex / Semantic Scholar / arXiv (edit if you like):</div>
      <div class="row" style="margin-top:6px"><input class="q" style="flex:1" value="${esc(query)}"><button class="primary small go">Search</button></div>
      <div class="out" style="margin-top:8px"></div>`;
    box.querySelector(".go").onclick = async () => {
      const out = box.querySelector(".out");
      out.innerHTML = `<span class="spinner"></span> <span class="small muted">searching, then comparing abstracts…</span>`;
      let res;
      try { res = await api("/api/online/search", { text, query: box.querySelector(".q").value }); } catch (e) { failure(out, e); return; }
      out.innerHTML = "";
      const errs = Object.entries(res.errors || {});
      if (errs.length) out.insertAdjacentHTML("beforeend", `<div class="small muted">Unavailable: ${errs.map(([k]) => k).join(", ")}</div>`);
      const cands = res.results.filter(r => r.similarity >= 30);
      if (!cands.length) { out.insertAdjacentHTML("beforeend", `<div class="muted small">No abstract matched closely. Try different keywords.</div>`); return; }
      const cards = cands.map(r => { const c = card(r, { ...opts, text }); out.appendChild(c); return c; });
      let hidden = 0;
      for (const c of cards) {
        let keep;
        try { keep = applyVerdict(c, await api("/api/judge", { text, item: c._item }), minScore); }
        catch (e) { keep = applyVerdict(c, { error: e.message }, minScore); }
        if (!keep) { c.classList.add("hidden"); hidden++; }
      }
      sortCards(out);
      if (hidden) out.insertAdjacentHTML("beforeend", `<div class="small muted">${hidden} weaker match(es) below ${minScore}% hidden.</div>`);
    };
  }

  // Reads /api/ask/stream: shows the answer while a local model writes it, returns the final checked answer.
  async function askStream(body, out) {
    const resp = await fetch("/api/ask/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!resp.ok) throw new Error((await resp.text()) || resp.statusText);
    const reader = resp.body.getReader(), dec = new TextDecoder();
    const live = document.createElement("div"); live.className = "card muted"; live.style.whiteSpace = "pre-wrap";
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

  return { api, esc, escT, authorsShort, analyse, settings, toast, askStream };
})();
