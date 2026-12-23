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

// buttons beside each picture; a change counts for every screening of the film
function addTools(films) {
  document.querySelectorAll("#films .film:not(.film-spacer)").forEach((row, i) => {
    const tools = document.createElement("div");
    tools.className = "tools";
    for (const [label, path] of [["Other crop", "/admin/crop"], ["Other picture", "/admin/picture"]]) {
      const button = document.createElement("button");
      button.textContent = label;
      button.disabled = path === "/admin/crop" && !films[i].still && !films[i].poster;
      button.onclick = () => change(tools, path, films[i].title);
      tools.append(button);
    }
    tools.append(document.createElement("span"));
    row.append(tools);
  });
}

async function change(tools, path, title) {
  const buttons = tools.querySelectorAll("button");
  const note = tools.querySelector("span");
  buttons.forEach(b => b.disabled = true);
  note.textContent = "...";
  try {
    const res = await fetch(location.origin + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    const data = await res.json();
    note.textContent = !res.ok ? data.detail : data.count ? `${data.number} of ${data.count}` : "";
    if (res.ok) await updatePictures();
  } catch {
    note.textContent = "That didn't work";
  }
  buttons.forEach(b => b.disabled = false);
}

function getSchedule() {
  // location.origin: without a login from the address bar, which fetch refuses
  return fetch(location.origin + "/admin/schedule", { cache: "no-store" });
}

// replace only the pictures that changed, so the page stays where it is
async function updatePictures() {
  const before = JSON.parse(lastSchedule);
  lastSchedule = await (await getSchedule()).text();
  const films = JSON.parse(lastSchedule);
  document.querySelectorAll("#films .film:not(.film-spacer) > .poster").forEach((el, i) => {
    if (poster(films[i]) !== poster(before[i])) el.outerHTML = poster(films[i]);
  });
}

async function loadPreview() {
  try {
    const res = await getSchedule();
    if (!res.ok) return;
    const text = await res.text();
    if (text === lastSchedule) return;
    lastSchedule = text;
    renderPreview(JSON.parse(text));
    addTools(JSON.parse(text));
  } catch (err) {
    console.error("preview failed, keeping what is shown:", err);
  }
}

loadPreview();
window.addEventListener("focus", loadPreview);   // a newly loaded schedule shows on return
