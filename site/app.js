(() => {
  "use strict";
  const PLATFORMS = ["PS1", "PS2", "PSP", "PS3", "Vita", "PS4", "PS5"];
  const NAMES = { PS1: "PlayStation", PS2: "PlayStation 2", PSP: "PlayStation Portable", PS3: "PlayStation 3",
    Vita: "PlayStation Vita", PS4: "PlayStation 4", PS5: "PlayStation 5" };
  const COLORS = { PS1: "var(--ps1)", PS2: "var(--ps2)", PSP: "var(--psp)", PS3: "var(--ps3)",
    Vita: "var(--vita)", PS4: "var(--ps4)", PS5: "var(--ps5)" };
  const PER_OPTIONS = ["10", "20", "30", "all"];
  const DEFAULT_PER = "30";
  const CHUNK = 120; // "All" mode renders progressively while scrolling

  // The raw genre text comes from several sources ("Role-playing (RPG)", "Action RPG.", "Beat'em Up"…);
  // each part of it is matched against these rules to get broad categories. Order matters: a game's
  // first category is its main one (used for sorting), so the more specific genres come first.
  const GENRE_RULES = [
    ["Visual Novel", /visual novel|sound novel|interactive (fiction|comic|drama|movie)|\bfmv\b|laser disc|denpa/],
    ["Dating & Otome", /dating|otome/],
    ["RPG", /role|rpg|dungeon crawl|rogue|rouge|soulslike|souls-like|creature collection/],
    ["Horror", /horror/],
    ["Shooter", /shoot(?!ing)|^(gun|shooting)$|bullet hell|battle royale|artillery/],
    ["Fighting", /fight|wrestling|boxing|martial|sumo|kendo/],
    ["Platformer", /plat[af]/],
    ["Strategy", /strateg|tactic|\btbs\b|\brts\b|\b4x\b|wargame|tower defense|turn-based|auto battler|battle arena|war simulation/],
    ["Racing", /racing|driving|kart|drift|motocross|^ride$|off-road/],
    ["Sports", /sport|baseball|soccer|football|golf|tennis|basketball|volleyball|(?<!table |air )hockey|\bski|snowboard|skat|bowling|fishing|surf|swim|rugby|olympic|dodgeball|ping pong|squash|climbing|jogging|fitness|bike|kajak/],
    ["Tabletop & Gambling", /board|card|mahjong|shou?gi|\bigo\b|^go$|chess|reversi|backgammon|hanafuda|gambling|casino|pachinko|blackjack|tarot|billiard|^pool$|pinball|darts|table hockey|air hockey/],
    ["Music & Rhythm", /music|rhythm|danc|karaoke|^sing$/],
    ["Puzzle", /puzzle|breakout|block breaker|tetris|jigsaw|nonogram|maze|crossword|physics|escape room|hidden object/],
    ["Quiz & Party", /quiz|trivia|party|mini.?games|social deduction|typing/],
    ["Educational", /educat|edutainment|brain training|drawing|^art( game)?$/],
    ["Simulation", /simula|\bsim\b|construct|building|breeding|raising|farm|city|management|god game|virtual pet|sandbox|beekeeping|dress-up|cooking|flight|vehicle/],
    ["Action", /action|acton|avtion|hack|slash|beat ?'?em|brawler|stealth|sealth|metroidvania|run.(and|'n).gun|side-?scroller|arena|mech|survival(?!.*horror)|combat/],
    ["Adventure", /advent|aventura|point.and.click|walking sim|exploration|mystery/],
    ["Arcade", /arcade|acade/],
    ["Indie", /indie|dōjin/],
  ];
  const GENRES = [...GENRE_RULES.map(r => r[0]), "Other"];
  const NO_GENRE = "none";  // filter value for games with no genre info
  function genreCats(raw) {
    const cats = [];
    for (const part of (raw || "").toLowerCase().split(/\s*[,\/;()]\s*|\s+&\s+/)) {
      const t = part.replace(/\.$/, "").trim();
      if (!t) continue;
      const hit = GENRE_RULES.filter(([, re]) => re.test(t)).map(r => r[0]);
      for (const c of hit.length ? hit : ["Other"]) if (!cats.includes(c)) cats.push(c);
    }
    return cats.length > 1 ? cats.filter(c => c !== "Other") : cats;  // "Other" only when nothing else fits
  }

  const games = (window.PSJP_GAMES || []).map((g, i) => {
    g.i = i;
    g.gc = genreCats(g.g);
    g.y = (g.d || "").slice(0, 4);
    g.rps = [...new Set((g.ed || []).filter(e => e.p && e.p !== g.p).map(e => e.p))];
    g.hay = [g.t, g.ja, ...(g.aka || []), g.pub, g.dev, g.g, ...(g.ed || []).flatMap(e => [e.s, e.t])]
      .filter(Boolean).join(" ").toLowerCase();
    return g;
  });

  // ---------- my list (games to try), kept in this browser's localStorage
  // A game's key is its platform + first original serial (title when there is none), so it survives data rebuilds.
  const LIST_KEY = "psjp-list-v1";
  for (const g of games) {
    const s = (g.ed || []).find(e => !e.re && e.s);
    g.k = `${g.p}:${s ? s.s.split(",")[0] : g.t}${g.demo ? ":demo" : ""}`;
  }
  const byKey = new Map(games.map(g => [g.k, g]));
  // items: { key: { t: title, p: platform, a: added (ms), done?: tried (ms) } }
  function normList(items, into = new Map()) {
    for (const [k, v] of Object.entries(items || {})) {
      if (!v || typeof v !== "object") continue;
      let key = k;
      if (!byKey.has(k)) {  // key changed after a rebuild: find the game by platform + title
        const g = games.find(g => g.p === v.p && g.t === v.t);
        if (g) key = g.k;
      }
      const old = into.get(key);
      into.set(key, old ? { ...v, ...old, a: Math.min(old.a || Infinity, v.a || Infinity) } : { ...v });
    }
    return into;
  }
  function loadList() {
    try { return normList(JSON.parse(localStorage.getItem(LIST_KEY))); } catch { return new Map(); }
  }
  function saveList() {
    try { localStorage.setItem(LIST_KEY, JSON.stringify(Object.fromEntries(saved))); } catch { /* storage off */ }
  }
  let saved = loadList();
  const onList = g => saved.has(g.k);
  const BOOKMARK = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.5 3h11a1 1 0 0 1 1 1v17l-6.5-4.2L5.5 21V4a1 1 0 0 1 1-1z"/></svg>`;

  const $ = id => document.getElementById(id);
  const el = { tabs: $("tabs"), q: $("q"), sort: $("sort"), genre: $("genre"), year: $("year"), covers: $("covers"), demos: $("demos"),
    rr: $("rr"), per: $("per"), grid: $("grid"), count: $("count"), more: $("more"), dlg: $("detail"),
    body: $("detailBody"), pagers: [$("pagerTop"), $("pagerBottom")], listTools: $("listTools") };

  const mobile = window.matchMedia("(max-width: 760px)");
  const filtersBtn = $("filtersBtn"), filtersPanel = $("filters"), header = document.querySelector(".top");

  const state = { p: "All", q: "", sort: "title", genre: "", year: "", covers: false, demos: false, rr: false,
    per: DEFAULT_PER, page: 1 };
  let list = [], shown = 0;

  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmtDate = d => {
    if (!d) return "";
    const [y, m, day] = d.split("-");
    if (!m) return y;
    const mon = new Date(2000, +m - 1, 1).toLocaleString("en", { month: "short" });
    return day ? `${mon} ${+day}, ${y}` : `${mon} ${y}`;
  };
  const youtube = q => `https://www.youtube.com/results?search_query=${encodeURIComponent(q)}`;
  const ytQuery = g => `${g.t} ${NAMES[g.p]}`;
  const YT_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21.6 7.2a2.5 2.5 0 0 0-1.8-1.8C18.2 5 12 5 12 5s-6.2 0-7.8.4A2.5 2.5 0 0 0 2.4 7.2 26 26 0 0 0 2 12a26 26 0 0 0 .4 4.8 2.5 2.5 0 0 0 1.8 1.8C5.8 19 12 19 12 19s6.2 0 7.8-.4a2.5 2.5 0 0 0 1.8-1.8A26 26 0 0 0 22 12a26 26 0 0 0-.4-4.8zM10 15V9l5.2 3L10 15z"/></svg>`;

  // ---------- URL hash <-> state
  function readHash() {
    const h = new URLSearchParams(location.hash.slice(1));
    state.p = PLATFORMS.includes(h.get("p")) || h.get("p") === "list" ? h.get("p") : "All";
    state.q = h.get("q") || "";
    state.sort = h.get("sort") || "title";
    state.genre = GENRES.includes(h.get("g")) || h.get("g") === NO_GENRE ? h.get("g") : "";
    state.year = h.get("y") || "";
    state.covers = h.get("covers") === "1";
    state.demos = h.get("demos") === "1";
    state.rr = h.get("rr") === "1";
    state.per = PER_OPTIONS.includes(h.get("n")) ? h.get("n") : DEFAULT_PER;
    state.page = Math.max(1, parseInt(h.get("pg"), 10) || 1);
  }
  function writeHash() {
    const h = new URLSearchParams();
    if (state.p !== "All") h.set("p", state.p);
    if (state.q) h.set("q", state.q);
    if (state.sort !== "title") h.set("sort", state.sort);
    if (state.genre) h.set("g", state.genre);
    if (state.year) h.set("y", state.year);
    if (state.covers) h.set("covers", "1");
    if (state.demos) h.set("demos", "1");
    if (state.rr) h.set("rr", "1");
    if (state.per !== DEFAULT_PER) h.set("n", state.per);
    if (state.page > 1 && state.per !== "all") h.set("pg", state.page);
    const s = h.toString();
    history.replaceState(null, "", s ? "#" + s : location.pathname + location.search);
  }
  function syncControls() {
    el.q.value = state.q; el.sort.value = state.sort; el.genre.value = state.genre; el.year.value = state.year; el.per.value = state.per;
    el.covers.checked = state.covers; el.demos.checked = state.demos; el.rr.checked = state.rr;
    for (const b of el.tabs.children) b.setAttribute("aria-pressed", String(b.dataset.p === state.p));
    updateFilterCount();
  }
  function updateFilterCount() {
    const n = [state.sort !== "title", state.genre, state.year, state.per !== DEFAULT_PER, state.covers, state.demos, state.rr].filter(Boolean).length;
    $("filterCount").textContent = n ? String(n) : "";
  }

  // ---------- filtering
  function matchQ(g) {
    if (state.q) {
      for (const w of state.q.toLowerCase().split(/\s+/)) if (w && !g.hay.includes(w)) return false;
    }
    return true;
  }
  function baseFilter(g) {
    if (!state.demos && g.demo) return false;
    if (state.covers && !g.img) return false;
    if (state.year && g.y !== state.year) return false;
    if (state.genre && !(state.genre === NO_GENRE ? !g.gc.length : g.gc.includes(state.genre))) return false;
    return matchQ(g);
  }
  const mainGenre = g => g.gc[0] || "￿";
  const cmpTitle = (a, b) => a.t.localeCompare(b.t, "en", { sensitivity: "base", numeric: true });
  const SORTS = {
    title: cmpTitle,
    old: (a, b) => (a.d || "9999").localeCompare(b.d || "9999") || cmpTitle(a, b),
    new: (a, b) => (b.d || "").localeCompare(a.d || "") || cmpTitle(a, b),
    pub: (a, b) => (a.pub || "￿").localeCompare(b.pub || "￿") || cmpTitle(a, b),
    // main genre, then title; games with no genre last
    genre: (a, b) => mainGenre(a).localeCompare(mainGenre(b)) || cmpTitle(a, b),
    added: (a, b) => (saved.get(b.k)?.a || 0) - (saved.get(a.k)?.a || 0) || cmpTitle(a, b),
  };

  // filters changed -> recompute list and go back to page 1 (keepPage: initial load from URL)
  function apply(keepPage) {
    const base = games.filter(baseFilter);
    const counts = { All: base.length };
    const onPlat = (g, p) => g.p === p || (state.rr && g.rps.includes(p));
    for (const g of base) for (const p of PLATFORMS) if (onPlat(g, p)) counts[p] = (counts[p] || 0) + 1;
    for (const b of el.tabs.children) if (b.dataset.p !== "list") b.querySelector("span").textContent = (counts[b.dataset.p] || 0).toLocaleString();
    updateListTab();
    if (state.p === "list") {
      // my list: only the search applies (a saved demo or coverless game still shows); tried games go last
      list = games.filter(g => onList(g) && matchQ(g)).sort(SORTS[state.sort] || cmpTitle);
      list.sort((a, b) => !!saved.get(a.k).done - !!saved.get(b.k).done);
    } else {
      list = state.p === "All" ? base : base.filter(g => onPlat(g, state.p));
      list.sort(SORTS[state.sort] || cmpTitle);
    }
    el.listTools.hidden = state.p !== "list";
    if (!keepPage) state.page = 1;
    updateFilterCount();
    render();
  }

  // ---------- paging
  const perPage = () => (state.per === "all" ? Infinity : +state.per);
  const pageCount = () => (state.per === "all" ? 1 : Math.max(1, Math.ceil(list.length / perPage())));

  function render() {
    state.page = Math.min(Math.max(1, state.page), pageCount());
    const n = list.length;
    const where = state.p === "list" ? " on my list" : state.p !== "All" ? ` on ${NAMES[state.p]}` : "";
    let label = `${n.toLocaleString()} ${n === 1 ? "game" : "games"}${where}` + (state.q ? ` matching “${state.q}”` : "");
    if (state.p === "list" && n) {
      const tried = list.filter(g => saved.get(g.k).done).length;
      if (tried) label += ` · ${tried.toLocaleString()} tried`;
    }
    if (state.per !== "all" && n) {
      const from = (state.page - 1) * perPage() + 1, to = Math.min(n, state.page * perPage());
      label = `Showing ${from.toLocaleString()}–${to.toLocaleString()} of ${label}`;
    }
    el.count.textContent = label;
    const missing = state.p === "list" ? [...saved.keys()].filter(k => !byKey.has(k)).length : 0;
    if (missing) label += ` · ${missing} saved ${missing === 1 ? "game isn't" : "games aren't"} in the current data`;
    el.count.textContent = label;
    el.grid.innerHTML = n ? "" : state.p === "list" && !state.q && !saved.size
      ? `<div class="empty">Your list is empty.<br>Press the bookmark ${BOOKMARK} under any game to add it to the games you want to try.</div>`
      : `<div class="empty">No games match.</div>`;
    if (state.per === "all") {
      shown = 0;
      renderMore();
    } else {
      const start = (state.page - 1) * perPage();
      el.grid.innerHTML = cardsHTML(list.slice(start, start + perPage())) || el.grid.innerHTML;
      shown = list.length; // disables progressive loading
    }
    renderPagers();
    writeHash();
  }

  function pageItems(cur, total) {
    // 1 … cur-2 cur-1 cur cur+1 cur+2 … total   (±1 on phones)
    const r = mobile.matches ? 1 : 2, set = new Set([1, total]);
    for (let p = cur - r; p <= cur + r; p++) if (p >= 1 && p <= total) set.add(p);
    const pages = [...set].sort((a, b) => a - b), out = [];
    pages.forEach((p, i) => {
      if (i && p - pages[i - 1] > 1) out.push("…");
      out.push(p);
    });
    return out;
  }
  function renderPagers() {
    const total = pageCount(), cur = state.page;
    const html = state.per === "all" || total <= 1 ? "" : `
      <button data-go="${cur - 1}" ${cur === 1 ? "disabled" : ""} aria-label="Previous page">‹<span class="lbl"> Prev</span></button>
      ${pageItems(cur, total).map(p => p === "…" ? `<span class="gap">…</span>`
        : `<button data-go="${p}" ${p === cur ? 'aria-current="page"' : ""}>${p.toLocaleString()}</button>`).join("")}
      <button data-go="${cur + 1}" ${cur === total ? "disabled" : ""} aria-label="Next page"><span class="lbl">Next </span>›</button>
      <label class="jump">Page <input type="number" min="1" max="${total}" value="${cur}" aria-label="Go to page"> of ${total.toLocaleString()}</label>`;
    for (const p of el.pagers) p.innerHTML = html;
  }
  mobile.addEventListener("change", renderPagers);
  function goPage(p) {
    p = Math.min(Math.max(1, p), pageCount());
    if (p === state.page) return;
    state.page = p;
    render();
    window.scrollTo({ top: 0 });
    header.classList.remove("hidden");
  }
  for (const pager of el.pagers) {
    pager.addEventListener("click", e => {
      const b = e.target.closest("button[data-go]");
      if (b && !b.disabled) goPage(+b.dataset.go);
    });
    pager.addEventListener("change", e => { if (e.target.matches("input")) goPage(parseInt(e.target.value, 10) || 1); });
  }

  // ---------- rendering
  function coverHTML(g, big) {
    const badge = `<span class="badge" style="--c:${COLORS[g.p]}">${g.p}</span>` + (g.demo ? `<span class="badge demo">DEMO</span>` : "");
    const rr = !big && g.rr ? `<span class="rr" title="${g.rr} re-release${g.rr > 1 ? "s" : ""}${g.rps.length ? " (also on " + g.rps.join(", ") + ")" : ""}">↻ ${g.rr}${g.rps.length ? " · " + g.rps.join(" · ") : ""}</span>` : "";
    const tried = !big && saved.get(g.k)?.done ? `<span class="tried-badge">✓ Tried</span>` : "";
    const marks = big ? "" : badge + rr + tried;
    if (!g.img) return `<div class="cover ph">${marks}<span class="pht">${esc(g.t)}</span></div>`;
    return `<div class="cover">${marks}<img src="${esc(g.img)}"${g.alt ? ` data-alt="${esc(g.alt)}"` : ""} alt="${esc(g.t)} cover" loading="lazy" decoding="async" referrerpolicy="no-referrer"></div>`;
  }
  function cardsHTML(items) {
    return items.map(g => {
      const sub = [state.sort === "genre" && (g.gc.join(", ") || "No genre"), fmtDate(g.d), g.pub].filter(Boolean).join(" · ");
      const v = saved.get(g.k), tip = v ? "Remove from my list" : "Add to my list (games to try)";
      return `<div class="card${v?.done ? " tried" : ""}" data-i="${g.i}"><button class="card-open" data-i="${g.i}">${coverHTML(g)}<div class="meta"><div class="t" title="${esc(g.t)}">${esc(g.t)}</div>${g.ja ? `<div class="ja" lang="ja" title="${esc(g.ja)}">${esc(g.ja)}</div>` : ""}<div class="s">${esc(sub) || "&nbsp;"}</div></div></button>` +
        `<div class="card-acts"><a class="yt" href="${youtube(ytQuery(g))}" target="_blank" rel="noopener" title="Search YouTube for “${esc(ytQuery(g))}”">${YT_ICON}YouTube</a>` +
        `<button type="button" class="save" data-save="${g.i}" aria-pressed="${!!v}" title="${tip}" aria-label="${tip}">${BOOKMARK}</button></div></div>`;
    }).join("");
  }
  function renderMore() {
    const end = Math.min(list.length, shown + CHUNK);
    el.grid.insertAdjacentHTML("beforeend", cardsHTML(list.slice(shown, end)));
    shown = end;
  }
  new IntersectionObserver(es => { if (es[0].isIntersecting && shown < list.length) renderMore(); },
    { rootMargin: "1200px" }).observe(el.more);

  // broken image -> fallback cover, then placeholder
  document.addEventListener("error", e => {
    const img = e.target;
    if (img.tagName !== "IMG" || !img.closest(".cover")) return;
    if (img.dataset.alt) { const a = img.dataset.alt; delete img.dataset.alt; img.src = a; return; }
    const cov = img.closest(".cover");
    cov.classList.add("ph");
    img.replaceWith(Object.assign(document.createElement("span"), { className: "pht", textContent: img.alt.replace(/ cover$/, "") }));
  }, true);

  // ---------- detail dialog
  function openDetail(g) {
    const rows = [
      ["Also known as", (g.aka || []).join(" / ")], ["Platform", NAMES[g.p]], ["JP release", fmtDate(g.d)], ["Re-released on", g.rps.map(p => NAMES[p]).join(", ")], ["Publisher", g.pub], ["Developer", g.dev], ["Genre", g.g],
    ].filter(r => r[1]);
    const byDate = (a, b) => (a.d || "9999").localeCompare(b.d || "9999");
    const eds = (g.ed || []).map(e => e.img === 1 ? { ...e, img: g.img } : e);  // 1 = same cover as the card
    const orig = eds.filter(e => !e.re).sort(byDate), re = eds.filter(e => e.re).sort(byDate);
    const anyP = re.some(e => e.p);
    // releases that have a cover can be clicked to show it
    edView = [...orig, ...re];
    const edRow = e => `<tr class="${e.re ? "re" : ""}${e.img ? " pick" : ""}"${e.img ? ` data-k="${edView.indexOf(e)}" tabindex="0" title="Show this release's cover"` : ""}>${anyP ? `<td class="c-plat"><span class="plat" style="--c:${COLORS[e.p || g.p]}">${e.p || g.p}</span></td>` : ""}<td class="c-ser${e.s ? "" : " none"}">${esc(e.s || "—")}</td><td class="c-date">${esc(fmtDate(e.d)) || "—"}</td><td class="c-title"><div class="ed-t">${e.img ? `<img class="ed-thumb" src="${esc(e.img)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : ""}<span>${esc(e.t)}${e.n ? ` <span style="color:var(--dim)">(${e.n} discs)</span>` : ""}</span></div></td></tr>`;
    const section = (label, items) => items.length ? `<tr class="sec"><td colspan="${anyP ? 4 : 3}">${label}</td></tr>${items.map(edRow).join("")}` : "";
    const edTable = orig.some(e => e.s) || orig.length + re.length > 1 ? `
      <h3 style="margin:18px 0 6px;font-size:14px;color:var(--dim);font-weight:600">Releases (${orig.length + re.length})</h3>
      <div class="table-wrap"><table class="editions"><thead><tr>${anyP ? "<th>Platform</th>" : ""}<th>Serial</th><th>Date</th><th>Title</th></tr></thead><tbody>
      ${re.length ? section("Original release", orig) + section(`Re-releases (${re.length})`, re) : orig.map(edRow).join("")}
      </tbody></table></div>` : "";
    const q = encodeURIComponent(`${g.t} ${NAMES[g.p]}`);
    // Japanese shops only find Japanese text: use the Japanese title, or the main
    // title if it is itself in Japanese script; otherwise leave the shop links out
    const JA_RE = /[぀-ヿ一-鿿ｦ-ﾟ]/;
    const shopQ = (g.ja || (JA_RE.test(g.t) ? g.t : "")).trim();
    // eBay (US): search by the English title, limited to Video Games with region NTSC-J
    const enT = [g.t, ...(g.aka || [])].find(t => t && !JA_RE.test(t));
    const ebayQ = enT && `${enT} ${g.p === "Vita" ? "PS Vita" : g.p}`;
    const ytLinks = [
      `<a class="yt-btn" href="${youtube(ytQuery(g))}" target="_blank" rel="noopener">${YT_ICON}YouTube</a>`,
      g.ja && `<a class="yt-btn" href="${youtube(g.ja + " " + NAMES[g.p])}" target="_blank" rel="noopener" lang="ja">${YT_ICON}YouTube (日本語)</a>`,
    ];
    const shopLinks = [
      shopQ && `<a class="shop-btn surugaya" href="https://www.suruga-ya.jp/search?category=2&search_word=${encodeURIComponent(shopQ)}&searchbox=1" target="_blank" rel="noopener" title="Search Suruga-ya for “${esc(shopQ)}”">Suruga-ya ↗</a>`,
      // Yahoo puts the query in the path, so a "/" in a title would break it
      shopQ && `<a class="shop-btn yahoo" href="https://auctions.yahoo.co.jp/search/search/${encodeURIComponent(shopQ.replace(/\//g, " "))}/25464?fixed=0&b=1&n=50&select=23&mode=3&dest_pref_code=13" target="_blank" rel="noopener" title="Search Yahoo! Auctions for “${esc(shopQ)}”">Yahoo! Auctions ↗</a>`,
      ebayQ && `<a class="shop-btn ebay" href="https://www.ebay.com/sch/i.html?_nkw=${encodeURIComponent(ebayQ)}&_sacat=0&_from=R40&LH_TitleDesc=0&Region%2520Code=NTSC%252DJ%2520%2528Japan%2529&_dcat=139973" target="_blank" rel="noopener" title="Search eBay for “${esc(ebayQ)}” (NTSC-J)">eBay ↗</a>`,
    ];
    const extraLinks = [
      g.igdb && `<a href="${esc(g.igdb)}" target="_blank" rel="noopener">IGDB ↗</a>`,
      g.link && `<a href="${esc(g.link)}" target="_blank" rel="noopener">${g.link.includes("wikipedia") ? "Wikipedia article" : "GameTDB"} ↗</a>`,
      `<a href="https://en.wikipedia.org/w/index.php?search=${q}" target="_blank" rel="noopener">Wikipedia ↗</a>`,
      `<a href="https://ja.wikipedia.org/w/index.php?search=${encodeURIComponent(g.ja || g.t)}" target="_blank" rel="noopener">Wikipedia (JA) ↗</a>`,
      `<a href="https://www.google.com/search?tbm=isch&q=${g.ja ? encodeURIComponent(g.ja + " " + NAMES[g.p]) : q + "%20Japan"}" target="_blank" rel="noopener">Image search ↗</a>`,
    ];
    // one row each: YouTube, shops, other sites (empty rows are left out)
    const links = [ytLinks, shopLinks, extraLinks].map(r => r.filter(Boolean).join(""))
      .filter(Boolean).map(r => `<div class="link-row">${r}</div>`).join("");
    el.body.innerHTML = `<div class="cover-col">${coverHTML(g, true)}<div class="cover-cap" hidden></div></div><div><h2>${esc(g.t)}</h2>${g.ja ? `<div class="ja-big" lang="ja">${esc(g.ja)}</div>` : ""}
      <div class="list-acts">${listActsHTML(g)}</div>
      ${g.demo ? `<div style="color:#e5a50a;font-size:12px;font-weight:600">DEMO / NON-RETAIL</div>` : ""}
      <dl>${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>${edTable}
      <div class="links">${links}</div></div>`;
    edGame = g;
    el.dlg.showModal();
  }
  let edView = [], edGame = null;
  function listActsHTML(g) {
    const v = saved.get(g.k);
    if (!v) return `<button type="button" class="list-btn" data-act="save">${BOOKMARK}Add to my list</button>`;
    return `<button type="button" class="list-btn on" data-act="save" title="Remove from my list">${BOOKMARK}On my list</button>` +
      `<button type="button" class="list-btn${v.done ? " done" : ""}" data-act="tried" aria-pressed="${!!v.done}">${v.done ? "✓ Tried" : "Mark as tried"}</button>` +
      `<span class="list-when">Added ${new Date(v.a).toLocaleDateString()}${v.done ? ` · tried ${new Date(v.done).toLocaleDateString()}` : ""}</span>`;
  }
  function showCover(k) {
    const g = edGame, e = k == null ? null : edView[k];
    const cov = el.body.querySelector(".cover"), cap = el.body.querySelector(".cover-cap");
    const src = e ? e.img : g.img;
    cov.className = src ? "cover" : "cover ph";
    cov.innerHTML = src
      ? `<img src="${esc(src)}"${!e && g.alt ? ` data-alt="${esc(g.alt)}"` : ""} alt="${esc(e ? e.t : g.t)} cover" decoding="async" referrerpolicy="no-referrer">`
      : `<span class="pht">${esc(g.t)}</span>`;
    el.body.querySelectorAll("tr.pick").forEach(r => r.classList.toggle("on", r.dataset.k === String(k)));
    const isMain = !e || (e.img === g.img);
    cap.hidden = isMain;
    if (!isMain) {
      const info = [NAMES[e.p || g.p], fmtDate(e.d), e.s && e.s.split(",")[0]].filter(Boolean).join(" · ");
      cap.innerHTML = `<div><b>${esc(e.t)}</b>${e.re ? ' <span class="cap-re">re-release</span>' : ""}</div><div class="cap-info">${esc(info)}</div><button type="button" class="cap-back">← Main cover</button>`;
    }
    if (mobile.matches) cov.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  el.body.addEventListener("click", e => {
    const act = e.target.closest("[data-act]");
    if (act) return act.dataset.act === "save" ? toggleSaved(edGame) : toggleTried(edGame);
    if (e.target.closest(".cap-back")) return showCover(null);
    const r = e.target.closest("tr.pick");
    if (r) showCover(r.classList.contains("on") ? null : +r.dataset.k);
  });
  el.body.addEventListener("keydown", e => {
    const r = e.target.closest("tr.pick");
    if (r && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); r.click(); }
  });
  // a release thumbnail that fails to load: that row has no usable cover
  el.body.addEventListener("error", e => {
    if (!e.target.classList?.contains("ed-thumb")) return;
    const r = e.target.closest("tr.pick");
    e.target.remove();
    if (r) { r.classList.remove("pick"); r.removeAttribute("tabindex"); r.removeAttribute("title"); }
  }, true);
  // ---------- my list: add / remove / mark tried
  function toggleSaved(g) {
    if (saved.has(g.k)) saved.delete(g.k);
    else saved.set(g.k, { t: g.t, p: g.p, a: Date.now() });
    listChanged(g);
  }
  function toggleTried(g) {
    const v = saved.get(g.k);
    if (!v) return;
    if (v.done) delete v.done; else v.done = Date.now();
    listChanged(g);
  }
  // update in place (a game removed from "My list" stays visible until the view changes, so a mis-tap is easy to undo)
  function listChanged(g) {
    saveList();
    updateListTab();
    for (const c of el.grid.querySelectorAll(`.card[data-i="${g.i}"]`)) c.outerHTML = cardsHTML([g]);
    const acts = el.body.querySelector(".list-acts");
    if (el.dlg.open && edGame === g && acts) acts.innerHTML = listActsHTML(g);
  }
  function updateListTab() {
    const n = games.filter(onList).length;
    el.tabs.querySelector('[data-p="list"] span').textContent = n.toLocaleString();
  }
  window.addEventListener("storage", e => {  // list changed in another tab
    if (e.key !== LIST_KEY) return;
    saved = loadList();
    apply(true);
  });
  $("exportList").onclick = () => {
    const data = { app: "psjp-list", v: 1, exported: new Date().toISOString(), items: Object.fromEntries(saved) };
    const a = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], { type: "application/json" })),
      download: `my-playstation-list-${new Date().toISOString().slice(0, 10)}.json`,
    });
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  $("importList").onclick = () => $("importFile").click();
  $("importFile").onchange = async e => {
    const f = e.target.files[0];
    e.target.value = "";
    if (!f) return;
    try {
      const data = JSON.parse(await f.text());
      const before = saved.size;
      normList(data.items || data, saved);
      saveList();
      apply(true);
      alert(`Imported: ${(saved.size - before).toLocaleString()} new game(s) added to your list.`);
    } catch {
      alert("That file isn't a list exported from this site.");
    }
  };

  el.grid.addEventListener("click", e => {
    const sv = e.target.closest(".save");
    if (sv) return toggleSaved(games[+sv.dataset.save]);
    const c = e.target.closest(".card-open");
    if (c) openDetail(games[+c.dataset.i]);
  });
  $("close").onclick = () => el.dlg.close();
  el.dlg.addEventListener("click", e => { if (e.target === el.dlg) el.dlg.close(); });

  // ---------- controls
  el.tabs.innerHTML = ["All", ...PLATFORMS].map(p =>
    `<button data-p="${p}" aria-pressed="false" title="${NAMES[p] || "All platforms"}">${p}<span></span></button>`).join("") +
    `<button data-p="list" class="list-tab" aria-pressed="false" title="Games you want to try (saved in this browser)">${BOOKMARK}My list<span></span></button>`;
  el.tabs.onclick = e => {
    const b = e.target.closest("button");
    if (!b) return;
    state.p = b.dataset.p; syncControls(); apply(); window.scrollTo({ top: 0 });
  };
  const genreCount = Object.fromEntries(GENRES.map(c => [c, 0]));
  for (const g of games) for (const c of g.gc) genreCount[c]++;
  el.genre.insertAdjacentHTML("beforeend", GENRES.filter(c => genreCount[c]).sort((a, b) => (a === "Other") - (b === "Other") || a.localeCompare(b))
    .map(c => `<option value="${c}">${esc(c)} (${genreCount[c].toLocaleString()})</option>`).join("") +
    `<option value="${NO_GENRE}">No genre listed (${games.filter(g => !g.gc.length).length.toLocaleString()})</option>`);
  const years = [...new Set(games.map(g => g.y).filter(Boolean))].sort();
  el.year.insertAdjacentHTML("beforeend", years.map(y => `<option>${y}</option>`).join(""));

  let t;
  el.q.oninput = () => { clearTimeout(t); t = setTimeout(() => { state.q = el.q.value.trim(); apply(); }, 150); };
  el.sort.onchange = () => { state.sort = el.sort.value; apply(); };
  el.genre.onchange = () => { state.genre = el.genre.value; apply(); };
  el.year.onchange = () => { state.year = el.year.value; apply(); };
  el.covers.onchange = () => { state.covers = el.covers.checked; apply(); };
  el.demos.onchange = () => { state.demos = el.demos.checked; apply(); };
  el.rr.onchange = () => { state.rr = el.rr.checked; apply(); };
  el.per.onchange = () => { state.per = el.per.value; state.page = 1; render(); window.scrollTo({ top: 0 }); };
  document.addEventListener("keydown", e => {
    const typing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement?.tagName);
    if (el.dlg.open) return;
    if (e.key === "/" && document.activeElement !== el.q) { e.preventDefault(); el.q.focus(); el.q.select(); }
    else if (!typing && e.key === "ArrowLeft" && state.per !== "all") goPage(state.page - 1);
    else if (!typing && e.key === "ArrowRight" && state.per !== "all") goPage(state.page + 1);
  });

  // ---------- phones: collapsible filters + header that hides while scrolling down
  const setFilters = open => {
    filtersPanel.classList.toggle("open", open);
    filtersBtn.setAttribute("aria-expanded", String(open));
  };
  filtersBtn.onclick = () => setFilters(!filtersPanel.classList.contains("open"));
  document.addEventListener("click", e => {
    if (filtersPanel.classList.contains("open") && !e.target.closest("#filters, #filtersBtn")) setFilters(false);
  });
  mobile.addEventListener("change", () => { if (!mobile.matches) { setFilters(false); header.classList.remove("hidden"); } });
  let lastY = window.scrollY;
  window.addEventListener("scroll", () => {
    const y = window.scrollY;
    if (!mobile.matches || filtersPanel.classList.contains("open") || document.activeElement === el.q) {
      lastY = y;
      return;
    }
    if (y > lastY + 6 && y > header.offsetHeight) header.classList.add("hidden");
    else if (y < lastY - 6 || y < header.offsetHeight) header.classList.remove("hidden");
    lastY = y;
  }, { passive: true });
  el.q.addEventListener("keydown", e => { if (e.key === "Enter" && mobile.matches) el.q.blur(); }); // hide keyboard

  const meta = window.PSJP_META || {};
  const withImg = games.filter(g => g.img).length;
  $("summary").textContent = `${games.length.toLocaleString()} games released in Japan across ${PLATFORMS.length} PlayStation platforms · ${withImg.toLocaleString()} with cover art`;
  if (meta.built) $("built").textContent = ` Data built ${meta.built}.`;

  const want = new URLSearchParams(location.hash.slice(1)).get("open");
  readHash(); syncControls(); apply(true);
  if (want) {
    const named = games.filter(g => g.t === want).sort((a, b) => !!a.demo - !!b.demo);  // retail before demo
    const hit = named.find(g => state.p === "All" || g.p === state.p) || named[0];
    if (hit) openDetail(hit);
  }
})();
