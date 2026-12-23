// how often to fetch new data: every 5 minutes, or ?poll=<seconds> for local
// testing (the beta tester opens the display with poll=5)
const POLL_S = Number(new URLSearchParams(location.search).get("poll"));
const POLL_MS = POLL_S >= 1 ? POLL_S * 1000 : 5 * 60 * 1000;

// layouts, chosen with ?layout=:
//   (none)       the final layout, v11
//   poster       v1: 70x100 poster left of the info
//   wide         v2: very wide film still right of the info, fading in from the left
//   wide-sharp   v3: as v2, with hard edges instead of the fade
//   wide-tight-soft  v11: wide still with a shorter fade, larger text, kijkwijzer
//                    icons right of the title, time/title/icons on one line
const LAYOUT_PARAM = new URLSearchParams(location.search).get("layout") || "wide-tight-soft";
const LAYOUT_CLASSES = {
  "wide":            [],
  "wide-sharp":      ["no-fade"],
  "wide-tight-soft": ["v11"],
};
const LAYOUT = LAYOUT_PARAM in LAYOUT_CLASSES ? "wide" : "poster";
const ICONS_INLINE = LAYOUT_PARAM === "wide-tight-soft";
document.body.classList.add(`layout-${LAYOUT}`, ...(LAYOUT_CLASSES[LAYOUT_PARAM] || []));

// "2026-10-13T17:30:00" -> "17:30"
function hhmm(iso) {
  return iso.slice(11, 16);
}

// escape text for use in HTML (titles come from the XML)
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// The wide layout prefers a landscape still and falls back to (a crop of) the
// poster. Without an image, or when it fails to load, the film gets a card with
// the Filmhuis logo, so no row ever looks unfinished.
function poster(f) {
  const src = LAYOUT === "wide" ? (f.still || f.poster) : f.poster;
  const fromPoster = LAYOUT === "wide" && !f.still && f.poster;
  // the part of the picture to show, when it was placed on the faces or by hand
  const crop = LAYOUT === "wide" && f.crop != null ? `style="object-position: 50% ${Number(f.crop)}%" ` : "";
  const img = src
    ? `<img src="${esc(src)}" alt="" decoding="async" ${crop}`
      + `onerror="this.parentNode.classList.add('logo-card'); this.remove()">`
    : "";
  return `<div class="poster${fromPoster ? " from-poster" : ""}${src ? "" : " logo-card"}">${img}</div>`;
}

// map kijkwijzer codes to /static/<name>.png
function kijkwijzerIcons(codes) {
  return (codes || []).map(c =>
    `<img class="kijkwijzer" src="/static/kw/${c}.png" alt="${c}">`
  ).join("");
}

// the most screenings the API sends, and the rows the list is divided into
const MAX_ROWS = 8;

let lastFilmsHtml = null;

function filmRow(f) {
  const isBoutique = f.screen === "6";
  const ratio = f.seats_sold / f.seats_total;
  const start = new Date(f.start);          // "2026-10-13T18:00:00" parses as local time
  const minsUntil = (start - new Date()) / 60000;
  const badge = ratio >= 1
  ? '<div class="badge-last uitverkocht">Uitverkocht</div>'
  : "";
  const icons = `<div class="icons">${kijkwijzerIcons(f.kijkwijzer)}</div>`;

  return `
  <div class="film">
    ${poster(f)}
    <div class="times"><div class="start">${hhmm(f.start)}</div><div class="end">${hhmm(f.end)}</div></div>
    ${ICONS_INLINE ? "" : icons}
    <div class="info">
      ${ICONS_INLINE
        ? `<div class="title-line"><div class="title">${esc(f.title)}</div>${icons}</div>`
        : `<div class="title">${esc(f.title)}</div>`}
      <div class="meta">
        ${isBoutique
          ? `<span class="pill">Zaal 6 - Boutique Cinema</span>`
          : `<span class="zaal">Zaal ${f.screen}</span>`}
        ${f.en_subs ? "<span class='subs'>EN subs</span>" : ""}
      </div>
    </div>
    ${badge}
  </div>`;
}

// a title that is too long for one line gets just small enough to fit
function fitTitles() {
  for (const title of document.querySelectorAll(".title-line .title")) {
    title.style.fontSize = "";
    const size = parseFloat(getComputedStyle(title).fontSize);
    for (let s = size - .5; title.scrollWidth > title.clientWidth && s >= size * .65; s -= .5) {
      title.style.fontSize = `${s}px`;
    }
  }
}
document.fonts.ready.then(fitTitles);   // the widths change once the font is there

function renderFilms(films) {
  const rows = (films || []).map(filmRow).join("");
  // a full list ends in a plain rule; a shorter one (the last films of the day)
  // ends in a rule that says so
  const end = (films || []).length < MAX_ROWS
    ? `<div class="film-end"><span>Einde van de dag</span></div>`
    : `<div class="film film-spacer" aria-hidden="true"></div>`;
  const html = rows + end;
  // only touch the DOM when something changed, so posters don't flicker on refresh
  if (html !== lastFilmsHtml) {
    document.getElementById("films").innerHTML = html;
    fitTitles();
    lastFilmsHtml = html;
  }
}

const MONTHS_NL = ["jan", "feb", "mrt", "apr", "mei", "jun",
                   "jul", "aug", "sep", "okt", "nov", "dec"];

// "2026-12-01" -> local midnight Date, or null when empty/unparsable
function parseDay(iso) {
  if (!iso) return null;
  const d = new Date(`${iso}T00:00:00`);
  return isNaN(d) ? null : d;
}

// local midnight today
function today() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d;
}

function priceHeader(iso) {
  const d = parseDay(iso);
  const m = MONTHS_NL[d.getMonth()];
  return `per ${d.getDate()} ${m[0].toUpperCase()}${m.slice(1)}`;
}

// How the upcoming prices should be shown:
//   null                       -> single column, current prices
//   { header, active: false }  -> extra column with the new prices
//   { active: true }           -> the start date has passed: new prices are
//                                 now the current ones
function newPriceState(prices) {
  const rows = (prices && prices.prijzen) || [];
  if (!rows.some(r => r.price_new)) return null;

  const starts = parseDay(prices.price_start);
  if (!starts) return null;
  if (starts <= today()) return { active: true };
  return { header: priceHeader(prices.price_start) };
}

// Rows as they should read today. Once the start date has passed the new price
// is simply the price; rows without a price_new keep their current one.
function effectiveRows(rows, state) {
  if (!state || !state.active) return rows || [];
  return (rows || []).map(p => ({ label: p.label, price: p.price_new || p.price }));
}

function priceRows(rows) {
  return (rows || []).map(p =>
    `<div class="price-row"><span>${p.label}</span><span class="price">${p.price}</span></div>`
  ).join("");
}

function renderPrices(prices) {
  const state = newPriceState(prices);
  const el = document.getElementById("prijzen");
  const twoColumn = Boolean(state) && !state.active;
  el.classList.toggle("has-new", twoColumn);

  if (!twoColumn) {
    el.innerHTML = priceRows(effectiveRows(prices.prijzen, state));
  } else {
    el.innerHTML =
      `<span class="price-head"></span><span class="price-head"></span>`
      + `<span class="price-head right">${state.header}</span>`
      + prices.prijzen.map(p =>
          `<span>${p.label}</span>`
          + `<span class="price">${p.price}</span>`
          + `<span class="price new">${p.price_new || ""}</span>`
        ).join("");
  }

  document.getElementById("kortingsprijzen").innerHTML =
    priceRows(prices.kortingsprijzen);
}

function renderClock() {
  const d = new Date();
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  document.getElementById("date").innerHTML = `${hh}<span class="colon">:</span>${mm}`;
}

async function refresh() {
  try {
    const [filmsRes, pricesRes] = await Promise.all([
      fetch("/api/screenings"),
      fetch("/api/screenings/prices"),
    ]);
    renderFilms(await filmsRes.json());
    renderPrices(await pricesRes.json());
  } catch (err) {
    console.error("refresh failed, keeping current display:", err);
  }
}

// Reload the whole page once a night, so a display that runs for weeks picks up
// a new version of the page and starts fresh. Only when the server answers:
// reloading while it is down would replace the programme with an error page.
const RELOAD_HOUR = 5;

function msUntilReload() {
  const next = new Date();
  next.setHours(RELOAD_HOUR, 0, 0, 0);
  if (next <= new Date()) next.setDate(next.getDate() + 1);
  return next - new Date();
}

async function nightlyReload() {
  try {
    const res = await fetch("/health/", { cache: "no-store" });
    if (res.ok) {
      location.reload();
      return;
    }
  } catch (err) {
    console.error("nightly reload: server not reachable", err);
  }
  setTimeout(nightlyReload, 5 * 60 * 1000);   // try again in 5 minutes
}

// the preview page (preview.js) only uses the functions above
if (!("preview" in document.body.dataset)) {
  setTimeout(nightlyReload, msUntilReload());

  renderClock();
  setInterval(renderClock, 1_000);  // every second: updates minutes + blinks the colon
  refresh();                        // initial paint
  setInterval(refresh, POLL_MS);    // poll every 5 minutes
  setInterval(renderClock, 30_000); // keep the clock accurate
}

// the same picture in any window: everything grows or shrinks together
function fitScreen() {
  const scale = Math.min(innerWidth / 1920, innerHeight / 1080);
  document.documentElement.style.setProperty("--scale", scale || 1);
}
if (!("preview" in document.body.dataset)) {
  fitScreen();
  addEventListener("resize", fitScreen);
}
