// The whole schedule, day by day, in the rows of the display (see info.js).
const DAYS_NL = ["zo", "ma", "di", "wo", "do", "vr", "za"];
let lastSchedule = null;

function dayName(iso) {
  const d = parseDay(iso);
  return `${DAYS_NL[d.getDay()]} ${d.getDate()} ${MONTHS_NL[d.getMonth()]}`;
}

function byDay(films) {
  const days = new Map();
  for (const f of films) {
    const day = f.start.slice(0, 10);
    if (!days.has(day)) days.set(day, []);
    days.get(day).push(f);
  }
  return days;
}

function renderPreview(films) {
  const days = byDay(films);
  document.getElementById("films").innerHTML = [...days].map(([day, rows]) =>
    `<section id="d${day}"><h1>${dayName(day)}</h1>${rows.map(filmRow).join("")}`
    + `<div class="film film-spacer" aria-hidden="true"></div></section>`
  ).join("") || "<p>No schedule yet.</p>";
  renderDays(days);
}

function renderDays(days) {
  document.getElementById("days").innerHTML = [...days].map(([day, all]) => {
    const rows = all.filter(f => !f.removed);
    const cards = new Set(rows.filter(f => !f.still && !f.poster).map(f => f.title)).size;
    const notes = [`${rows.length} screenings`];
    if (cards) notes.push(`${cards} logo card`);
    if (rows.length < all.length) notes.push(`${all.length - rows.length} removed`);
    return `<a class="price-row" href="#d${day}"><span>${dayName(day)}</span><span>${notes.join(" · ")}</span></a>`;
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
      button.className = path.split("/").pop();
      button.onclick = () => change(tools, path, { title: films[i].title });
      tools.append(button);
    }
    const own = document.createElement("button");
    own.className = "own";
    own.textContent = "Own picture";
    own.onclick = () => chooseFile(tools, films[i].title);
    tools.append(own);
    const remove = document.createElement("button");
    remove.className = "remove";
    remove.onclick = () => change(tools, "/admin/remove",
      { screening: films[i].session, removed: !row.classList.contains("removed") });
    tools.append(remove, document.createElement("span"));
    row.append(tools);
  });
  updateTools(films);
}

// a removed screening stays in the preview, greyed out, so it can be put back
function updateTools(films) {
  document.querySelectorAll("#films .film:not(.film-spacer)").forEach((row, i) => {
    row.classList.toggle("removed", films[i].removed);
    row.querySelector(".remove").textContent = films[i].removed ? "Put back" : "Remove";
    const missing = !films[i].still && !films[i].poster;
    row.querySelector(".crop").hidden = missing;
    row.querySelector(".picture").textContent = missing ? "Fetch picture" : "Other picture";
  });
}

// a picture from this computer
function chooseFile(tools, title) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/jpeg,image/png,image/webp";
  input.onchange = () => {
    const body = new FormData();
    body.append("title", title);
    body.append("file", input.files[0]);
    change(tools, "/admin/picture/own", body);
  };
  input.click();
}

// one change at a time, so an older answer never overwrites a newer one
let queue = Promise.resolve();
function change(tools, path, body) {
  tools.querySelectorAll("button").forEach(b => b.disabled = true);
  queue = queue.then(() => send(tools, path, body));
}

function searchLink(title) {
  const a = document.createElement("a");
  a.textContent = "search on Google";
  a.target = "_blank";
  a.rel = "noreferrer";
  // without a series label in front ("EDUCATIE: ...")
  a.href = "https://www.google.com/search?udm=2&q=" +
    encodeURIComponent(title.replace(/^([A-Z0-9 ]{3,}|.*\bpresents?):\s+/, "") + " film");
  return a;
}

async function send(tools, path, body) {
  const buttons = tools.querySelectorAll("button");
  const note = tools.querySelector("span");
  note.textContent = "...";
  try {
    const res = await fetch(location.origin + path, {
      method: "POST",
      ...(body instanceof FormData ? { body }
        : { body: JSON.stringify(body), headers: { "Content-Type": "application/json" } }),
    });
    const data = await res.json();
    note.textContent = !res.ok ? data.detail : data.count ? `${data.number} of ${data.count}` : "";
    if (res.status === 404 && path === "/admin/picture") note.append(" · ", searchLink(body.title));
    if (res.ok) await updatePictures();
  } catch {
    note.textContent = "That didn't work";
  }
  buttons.forEach(b => b.disabled = false);
  updateTools(JSON.parse(lastSchedule));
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
  updateTools(films);
  renderDays(byDay(films));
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
    fitTitles();
  } catch (err) {
    console.error("preview failed, keeping what is shown:", err);
  }
}

loadPreview();
window.addEventListener("focus", loadPreview);   // a newly loaded schedule shows on return
