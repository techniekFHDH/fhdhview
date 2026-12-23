// The whole schedule, day by day, in the rows of the display (see info.js).
const DAYS_NL = ["zo", "ma", "di", "wo", "do", "vr", "za"];
let lastSchedule = null;

function dayName(iso) {
  const d = parseDay(iso);
  return `${DAYS_NL[d.getDay()]} ${d.getDate()} ${MONTHS_NL[d.getMonth()]}`;
}

function renderPreview(films) {
  const days = new Map();
  for (const f of films) {
    const day = f.start.slice(0, 10);
    if (!days.has(day)) days.set(day, []);
    days.get(day).push(f);
  }
  document.getElementById("films").innerHTML = [...days].map(([day, rows]) =>
    `<section id="d${day}"><h1>${dayName(day)}</h1>${rows.map(filmRow).join("")}`
    + `<div class="film film-spacer" aria-hidden="true"></div></section>`
  ).join("") || "<p>No schedule yet.</p>";
  document.getElementById("days").innerHTML = [...days].map(([day, rows]) => {
    const cards = new Set(rows.filter(f => !f.still && !f.poster).map(f => f.title)).size;
    return `<a class="price-row" href="#d${day}"><span>${dayName(day)}</span>`
      + `<span>${rows.length} screenings${cards ? ` · ${cards} logo card` : ""}</span></a>`;
  }).join("");
}

async function loadPreview() {
  try {
    // location.origin: without a login from the address bar, which fetch refuses
    const res = await fetch(location.origin + "/admin/schedule", { cache: "no-store" });
    if (!res.ok) return;
    const text = await res.text();
    if (text === lastSchedule) return;
    lastSchedule = text;
    renderPreview(JSON.parse(text));
  } catch (err) {
    console.error("preview failed, keeping what is shown:", err);
  }
}

loadPreview();
window.addEventListener("focus", loadPreview);   // a newly loaded schedule shows on return
