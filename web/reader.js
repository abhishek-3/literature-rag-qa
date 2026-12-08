/* PDF reader with highlights + notes (PDF.js renders the PDF in your browser). */
const { api, esc, escT, authorsShort } = RT;
const P = new URLSearchParams(location.search);
const DOC_ID = +P.get("doc");
const START_PAGE = +P.get("page") || 1;
const FIND = P.get("find") || "";
pdfjsLib.GlobalWorkerOptions.workerSrc = "/library/vendor/pdf.worker.min.js"; // bundled: the reader works offline

let pdf, doc, scale = 1.3, ANN = [];
const pages = []; // {div, rendered, num, w, h}
const viewer = document.getElementById("viewer");

if (P.get("win")) document.getElementById("back").style.display = "none"; // opened in its own window
document.getElementById("back").onclick = () => history.length > 1 ? history.back() : (location.href = "/library/");
document.getElementById("sysOpen").onclick = () => api(`/api/documents/${DOC_ID}/open`, {});

// ------------------------------------------------------------------ load
(async () => {
  doc = await api(`/api/documents/${DOC_ID}`);
  document.title = (doc.title || "PDF").replace(/<[^>]+>/g, "") + " · Reader";
  document.getElementById("title").innerHTML = escT(doc.title);
  document.getElementById("cite").innerHTML = `${esc(authorsShort(doc.authors))} · ${esc(doc.year || "n.d.")} · <i>${esc(doc.journal || "")}</i>`;
  document.getElementById("docNotes").value = doc.notes || "";
  ANN = await api(`/api/documents/${DOC_ID}/annotations`);
  pdf = await pdfjsLib.getDocument({ url: `/api/documents/${DOC_ID}/pdf` }).promise;
  const w1 = (await pdf.getPage(1)).getViewport({ scale: 1 }).width;
  scale = Math.max(0.6, Math.min(1.6, (viewer.clientWidth - 70) / w1)); // fit width
  await layout();
  renderAnnList();
  const target = pages[Math.min(START_PAGE, pdf.numPages) - 1];
  await renderPage(target);
  target.div.scrollIntoView();
  if (FIND) flashText(target, FIND);
})().catch(e => { document.getElementById("title").textContent = "Could not open PDF: " + e.message; });

async function layout() {
  viewer.innerHTML = ""; pages.length = 0;
  const first = await pdf.getPage(1);
  const vp0 = first.getViewport({ scale });
  for (let n = 1; n <= pdf.numPages; n++) {
    const div = document.createElement("div");
    div.className = "page"; div.dataset.num = n;
    div.style.width = vp0.width + "px"; div.style.height = vp0.height + "px";
    div.innerHTML = `<span class="pnum">${n}</span>`;
    viewer.appendChild(div);
    pages.push({ div, num: n, rendered: false });
  }
  const io = new IntersectionObserver(es => es.forEach(e => {
    if (e.isIntersecting) renderPage(pages[+e.target.dataset.num - 1]);
  }), { root: viewer, rootMargin: "600px 0px" });
  pages.forEach(p => io.observe(p.div));
  updatePageInfo();
  document.getElementById("zoomVal").textContent = Math.round(scale * 100) + "%";
}

function updatePageInfo() {
  const mid = viewer.scrollTop + viewer.clientHeight / 3;
  const p = pages.find(p => p.div.offsetTop + p.div.offsetHeight > mid) || pages[pages.length - 1];
  if (p) document.getElementById("pageInfo").textContent = `Page ${p.num} / ${pdf.numPages}`;
}
viewer.addEventListener("scroll", () => requestAnimationFrame(updatePageInfo));

async function renderPage(p) {
  if (p.rendered) return p.ready;
  p.rendered = true;
  p.ready = (async () => {
    const page = await pdf.getPage(p.num);
    const vp = page.getViewport({ scale });
    const ratio = window.devicePixelRatio || 1;
    p.div.style.width = vp.width + "px"; p.div.style.height = vp.height + "px";
    const canvas = document.createElement("canvas");
    canvas.width = vp.width * ratio; canvas.height = vp.height * ratio;
    canvas.style.width = vp.width + "px"; canvas.style.height = vp.height + "px";
    p.div.appendChild(canvas);
    await page.render({ canvasContext: canvas.getContext("2d"), viewport: vp, transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : null }).promise;
    const tl = document.createElement("div");
    tl.className = "textLayer";
    tl.style.setProperty("--scale-factor", vp.scale);
    p.div.appendChild(tl);
    await pdfjsLib.renderTextLayer({ textContentSource: await page.getTextContent(), container: tl, viewport: vp, textDivs: [] }).promise;
    p.tl = tl;
    drawHighlights(p);
  })();
  return p.ready;
}

// ------------------------------------------------------------------ zoom & find
async function rezoom(f) {
  const cur = Math.max(1, Math.round(viewer.scrollTop / (pages[0]?.div.offsetHeight + 14 || 1)) + 1);
  scale = Math.min(3, Math.max(0.6, scale * f));
  await layout();
  await renderPage(pages[cur - 1]); pages[cur - 1].div.scrollIntoView();
}
document.getElementById("zoomIn").onclick = () => rezoom(1.15);
document.getElementById("zoomOut").onclick = () => rezoom(1 / 1.15);

const norm = s => s.toLowerCase().replace(/[^a-z0-9]+/g, "");
document.getElementById("find").onkeydown = async e => {
  if (e.key !== "Enter") return;
  const q = norm(e.target.value); if (!q) return;
  for (let n = 1; n <= pdf.numPages; n++) {
    const tc = await (await pdf.getPage(n)).getTextContent();
    if (norm(tc.items.map(i => i.str).join("")).includes(q)) {
      const p = pages[n - 1]; await renderPage(p); p.div.scrollIntoView(); flashText(p, e.target.value); return;
    }
  }
  e.target.style.borderColor = "var(--bad)"; setTimeout(() => e.target.style.borderColor = "", 1200);
};

function flashText(p, text) {
  // mark the text-layer spans covering the first ~60 characters of the target sentence
  if (!p.tl) return;
  const spans = [...p.tl.querySelectorAll("span")];
  let joined = "", map = [];
  spans.forEach((s, i) => { const t = norm(s.textContent); for (const _ of t) map.push(i); joined += t; });
  const q = norm(text).slice(0, 60);
  let at = joined.indexOf(q);
  if (at < 0) at = joined.indexOf(q.slice(0, 25));
  if (at < 0) return;
  const hit = new Set(map.slice(at, at + norm(text).length));
  hit.forEach(i => spans[i].classList.add("flash"));
  spans[[...hit][0]]?.scrollIntoView({ block: "center" });
  setTimeout(() => hit.forEach(i => spans[i].classList.remove("flash")), 6000);
}

// ------------------------------------------------------------------ highlights
function drawHighlights(p) {
  p.div.querySelectorAll(".hl").forEach(h => h.remove());
  for (const a of ANN.filter(a => a.page === p.num)) {
    for (const [x, y, w, h] of JSON.parse(a.rects || "[]")) {
      const d = document.createElement("div");
      d.className = `hl ${a.color}`; d.dataset.id = a.id;
      Object.assign(d.style, { left: x * 100 + "%", top: y * 100 + "%", width: w * 100 + "%", height: h * 100 + "%" });
      p.div.appendChild(d);
    }
  }
}

const pop = document.getElementById("pop");
let pending = null;
viewer.addEventListener("mouseup", () => setTimeout(() => {
  const sel = window.getSelection();
  const text = sel.toString().trim();
  if (!text || sel.rangeCount === 0) { pop.style.display = "none"; return; }
  const range = sel.getRangeAt(0);
  const pageDiv = range.startContainer.parentElement?.closest(".page");
  if (!pageDiv) return;
  const box = pageDiv.getBoundingClientRect();
  const rects = [...range.getClientRects()].filter(r => r.width > 1 && r.height > 1)
    .map(r => [(r.left - box.left) / box.width, (r.top - box.top) / box.height, r.width / box.width, r.height / box.height]);
  pending = { page: +pageDiv.dataset.num, text, rects: mergeRects(rects) };
  const last = range.getBoundingClientRect();
  pop.style.left = Math.min(innerWidth - 260, last.left) + "px";
  pop.style.top = Math.max(50, last.top - 46) + "px";
  pop.style.display = "block";
}, 10));

function mergeRects(rs) {
  // merge pieces on the same line so highlights look clean
  rs.sort((a, b) => a[1] - b[1] || a[0] - b[0]);
  const out = [];
  for (const r of rs) {
    const l = out[out.length - 1];
    if (l && Math.abs(l[1] - r[1]) < 0.004 && r[0] <= l[0] + l[2] + 0.01) {
      const right = Math.max(l[0] + l[2], r[0] + r[2]); l[2] = right - l[0]; l[3] = Math.max(l[3], r[3]);
    } else out.push([...r]);
  }
  return out;
}

pop.querySelectorAll(".sw").forEach(s => s.onclick = async () => {
  if (!pending) return;
  const a = await api("/api/annotations", { doc_id: DOC_ID, ...pending, color: s.dataset.c });
  ANN.push(a); pending = null; pop.style.display = "none"; window.getSelection().removeAllRanges();
  drawHighlights(pages[a.page - 1]); renderAnnList(a.id);
});
document.getElementById("popCopy").onclick = () => {
  if (!pending) return;
  navigator.clipboard?.writeText(`"${pending.text.replace(/\s+/g, " ")}" (${authorsShort(doc.authors)}, ${doc.year || "n.d."}, p. ${pending.page})`);
  pop.style.display = "none";
};
document.addEventListener("mousedown", e => { if (!pop.contains(e.target) && !viewer.contains(e.target)) pop.style.display = "none"; });

function renderAnnList(focusId) {
  document.getElementById("annCount").textContent = ANN.length ? `(${ANN.length})` : "";
  const box = document.getElementById("annList");
  box.innerHTML = ANN.slice().sort((a, b) => a.page - b.page || a.id - b.id).map(a => `
    <div class="ann ${a.color}" data-id="${a.id}">
      <div class="meta">p. ${a.page} <span style="float:right"><a href="#" data-del="${a.id}" title="Delete highlight">✕</a></span></div>
      <div>${esc(a.text.length > 400 ? a.text.slice(0, 400) + "…" : a.text)}</div>
      <textarea rows="2" placeholder="Add a note…" data-note="${a.id}">${esc(a.note || "")}</textarea>
    </div>`).join("") || `<div class="small muted" style="margin-top:8px">No highlights yet.</div>`;
  if (focusId) box.querySelector(`[data-note="${focusId}"]`)?.focus();
}
const annList = document.getElementById("annList");
annList.addEventListener("click", async e => {
  const del = e.target.closest("[data-del]");
  if (del) {
    e.preventDefault();
    if (!confirm("Delete this highlight and its note?")) return;
    const id = +del.dataset.del; await api(`/api/annotations/${id}`, undefined, "DELETE");
    const a = ANN.find(x => x.id === id); ANN = ANN.filter(x => x.id !== id);
    drawHighlights(pages[a.page - 1]); renderAnnList(); return;
  }
  const card = e.target.closest(".ann");
  if (card && e.target.tagName !== "TEXTAREA") {
    const a = ANN.find(x => x.id === +card.dataset.id), p = pages[a.page - 1];
    await renderPage(p);
    const hl = p.div.querySelector(`.hl[data-id="${a.id}"]`);
    (hl || p.div).scrollIntoView({ block: "center" });
    p.div.querySelectorAll(".hl.active").forEach(x => x.classList.remove("active"));
    p.div.querySelectorAll(`.hl[data-id="${a.id}"]`).forEach(x => x.classList.add("active"));
  }
});
let noteTimer;
annList.addEventListener("input", e => {
  const id = +e.target.dataset.note; if (!id) return;
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => { api(`/api/annotations/${id}`, { note: e.target.value }, "PATCH"); ANN.find(a => a.id === id).note = e.target.value; }, 600);
});

// ------------------------------------------------------------------ document notes (autosave)
let docTimer;
document.getElementById("docNotes").addEventListener("input", e => {
  clearTimeout(docTimer);
  document.getElementById("notesSaved").textContent = "…";
  docTimer = setTimeout(async () => {
    await api(`/api/documents/${DOC_ID}/notes`, { notes: e.target.value }, "PATCH");
    document.getElementById("notesSaved").textContent = "Saved ✔";
  }, 700);
});

// ------------------------------------------------------------------ ask this paper
// Answers and passages are model/PDF text: always set with textContent, never innerHTML.
const STARTERS = [
  "What is this paper about, and what are its main conclusions?",
  "Which materials and methods were used?",
  "What key results and numbers are reported?",
  "What limitations or open questions do the authors mention?",
  // worded like the papers' own comparisons ("compared to previously reported ..."), so search finds those passages
  "How do the results compare with previously reported studies?",
];
const askQ = document.getElementById("askQ"), askGo = document.getElementById("askGo"), askLog = document.getElementById("askLog");
for (const q of STARTERS) {
  const b = document.createElement("button");
  b.className = "small"; b.textContent = q; b.onclick = () => askPaper(q);
  document.getElementById("askChips").append(b);
}
const HISTORY = [];  // this conversation's {q, a} turns, sent with each question so follow-ups are understood
const askClear = document.getElementById("askClear");
askClear.onclick = () => { HISTORY.length = 0; askLog.replaceChildren(); askClear.hidden = true; askQ.focus(); };
askGo.onclick = () => askPaper(askQ.value);
askQ.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); askPaper(askQ.value); } };

async function goToPage(page, text) {
  if (!pdf) return;
  const p = pages[Math.min(Math.max(page, 1), pdf.numPages) - 1];
  await renderPage(p);
  p.div.scrollIntoView();
  if (text) flashText(p, text);
}

async function askPaper(question) {
  question = question.trim();
  if (!question || askGo.disabled) return;
  askQ.value = ""; askGo.disabled = askClear.disabled = true;  // New chat mid-answer would mix two conversations
  const turn = document.createElement("div"), q = document.createElement("div"), out = document.createElement("div");
  turn.className = "qa"; q.className = "q"; q.textContent = question;
  out.className = "a muted"; out.textContent = "Reading this paper…";
  turn.append(q, out); askLog.append(turn); turn.scrollIntoView({ block: "nearest" });
  try {
    if (!Number.isInteger(DOC_ID) || DOC_ID < 1) throw new Error("This reader was opened without a paper.");
    const r = await RT.askStream({ question, doc_id: DOC_ID, history: HISTORY.slice(-4) }, out);
    const a = document.createElement("div"); a.className = "a"; a.textContent = r.answer;
    out.replaceWith(a);
    document.getElementById("askLive").textContent = r.answer;
    HISTORY.push({ q: question, a: r.answer }); askClear.hidden = false;
    if (r.model && r.model.endsWith("(local)")) {
      const n = document.createElement("div"); n.className = "small muted";
      n.textContent = `Gemini's limit is used up, so ${r.model} answered on this computer.`;
      turn.append(n);
    }
    if (r.cited.length) {  // one button per cited passage: jump to it and flash it in the PDF
      const row = document.createElement("div"); row.className = "pages";
      const shown = new Set();
      for (const s of r.cited) {
        if (shown.has(s.page)) continue;
        shown.add(s.page);
        const b = document.createElement("button");
        b.className = "small"; b.textContent = "Show p. " + s.page; b.title = s.text.slice(0, 200);
        b.onclick = () => goToPage(s.page, s.text.slice(0, 120));
        row.append(b);
      }
      turn.append(row);
    }
  } catch (e) {
    let msg = e.message; try { msg = JSON.parse(e.message).detail || msg; } catch (_) {}
    out.className = "a bad"; out.textContent = msg;
    document.getElementById("askLive").textContent = msg;
  } finally { askGo.disabled = askClear.disabled = false; }
}
