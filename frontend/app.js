// Minimal typeahead client.
// - debounced /suggest (only after >= 3 chars)  -> reduces backend calls
// - product-card dropdown
// - keyboard navigation (Up/Down/Enter/Escape)
// - /search submission shows the dummy response and refreshes trending

const $q = document.getElementById("q");
const $go = document.getElementById("go");
const $list = document.getElementById("suggestions");
const $meta = document.getElementById("meta");
const $result = document.getElementById("result");
const $trending = document.getElementById("trending");

let items = [];        // current suggestion data
let active = -1;       // highlighted index for keyboard nav
let debounceTimer = null;
let seq = 0;           // guards against out-of-order responses

const MIN = 3;
const star = (s) => "★".repeat(Math.round(Number(s) || 0)) || "—";

function show(el, on) { el.hidden = !on; }

function renderMeta(d) {
  const hitClass = d.cache === "hit" ? "hit" : "miss";
  $meta.innerHTML =
    `<span>bucket <code>${d.bucket}</code></span>` +
    `<span>routed to <b>${d.routed_to}</b></span>` +
    `<span class="badge ${hitClass}">cache ${d.cache}</span>` +
    `<span>${d.suggestions.length} results</span>`;
  show($meta, true);
}

function render(list) {
  items = list;
  active = -1;
  if (!list.length) {
    $list.innerHTML = `<li class="empty">No matches.</li>`;
    show($list, true);
    return;
  }
  $list.innerHTML = list.map((p, i) => `
    <li class="card" role="option" data-i="${i}">
      <img src="${p.img}" alt="" loading="lazy"
           onerror="this.style.visibility='hidden'"/>
      <div class="body">
        <p class="title" title="${escapeAttr(p.title)}">${escapeHtml(p.title)}</p>
        <div class="sub">
          <span class="price">$${p.price}</span>
          <span class="stars">${star(p.stars)} <span class="muted">(${p.reviews})</span></span>
          <span class="cat">${escapeHtml(p.category)}</span>
        </div>
      </div>
      <div class="count"><span class="cn">${p.count}</span><span class="cl">count</span></div>
    </li>`).join("");
  show($list, true);
  [...$list.querySelectorAll(".card")].forEach((el) => {
    el.addEventListener("click", () => submit(items[+el.dataset.i].title));
  });
}

async function fetchSuggestions(q) {
  if (q.trim().length < MIN) { show($list, false); show($meta, false); return; }
  const my = ++seq;
  $list.innerHTML = `<li class="spinner">Loading…</li>`;
  show($list, true);
  try {
    const r = await fetch(`/suggest?q=${encodeURIComponent(q)}&limit=10`);
    if (my !== seq) return;               // a newer keystroke already won
    if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
    const d = await r.json();
    if (my !== seq) return;
    renderMeta(d);
    render(d.suggestions);
  } catch (e) {
    if (my !== seq) return;
    $list.innerHTML = `<li class="error">Error: ${escapeHtml(e.message)}</li>`;
    show($list, true);
  }
}

async function submit(query) {
  query = (query ?? $q.value).trim();
  if (!query) return;
  $q.value = query;
  show($list, false);
  try {
    const r = await fetch("/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query }),
    });
    const d = await r.json();
    $result.innerHTML =
      `<div>You searched: <b>${escapeHtml(query)}</b></div>` +
      `<div>Server says: <span class="resp">${escapeHtml(d.message)}</span> ` +
      `<span class="muted">(handled by ${d.routed_to})</span></div>`;
    show($result, true);
  } catch (e) {
    $result.innerHTML = `<div class="error">Search failed: ${escapeHtml(e.message)}</div>`;
    show($result, true);
  }
  loadTrending();
}

// ---- keyboard navigation ----
function move(delta) {
  if (!items.length) return;
  active = (active + delta + items.length) % items.length;
  [...$list.querySelectorAll(".card")].forEach((el, i) =>
    el.classList.toggle("active", i === active));
  const el = $list.querySelector(".card.active");
  if (el) el.scrollIntoView({ block: "nearest" });
}

$q.addEventListener("input", () => {
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(() => fetchSuggestions($q.value), 220);
});
$q.addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
  else if (e.key === "Enter") {
    submit(active >= 0 ? items[active].title : $q.value);
  } else if (e.key === "Escape") { show($list, false); }
});
$go.addEventListener("click", () => submit($q.value));

// ---- trending ----
async function loadTrending() {
  try {
    const d = await (await fetch("/trending?n=10")).json();
    if (!d.trending.length) {
      $trending.innerHTML = `<span class="muted">No searches yet.</span>`;
      return;
    }
    $trending.innerHTML = d.trending.map((t) => `
      <span class="chip" title="${escapeAttr(t.query)}">
        ${escapeHtml(t.query)}<span class="heat">▲${t.recent_score}</span>
      </span>`).join("");
    [...$trending.querySelectorAll(".chip")].forEach((el, i) =>
      el.addEventListener("click", () => { $q.value = d.trending[i].query; fetchSuggestions($q.value); }));
  } catch { /* ignore */ }
}

// ---- tiny escaping helpers ----
function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}
function escapeAttr(s) { return escapeHtml(s).replace(/'/g, "&#39;"); }

loadTrending();
