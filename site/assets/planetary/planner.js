import { updatePlannerLinks } from "../edition-nav.js";
import { localInstants, localTime } from "../sky/sky-time.js";
import {
  activeAt,
  assertEdition,
  grsAt as forecastAt,
  interpolate,
  listedMonth,
  nightBounds,
  planetGeometry,
  readData,
  readGrs,
  record,
  satelliteNight,
  skyLink,
} from "./data.js";
import {
  getProfiles,
  planetTextureURL,
  portraitWidth,
  ringFace,
} from "./renderer.js";

const $ = (id) => document.getElementById(id);
const { site, year: yearLabel, zone } = $("planetary-planner").dataset;
const year = Number(yearLabel);
const edition = { site, year, zone, path: new URL("../", location.href) };
const names = [
  "Mercury",
  "Venus",
  "Mars",
  "Jupiter",
  "Saturn",
  "Uranus",
  "Neptune",
];
const TOTAL = (Date.UTC(year + 1, 0, 1) - Date.UTC(year, 0, 1)) / 86400000;
const days = Array.from({ length: TOTAL }, (_, day) => day);
const dateOf = (index) => new Date(Date.UTC(year, 0, 1 + index));
const iso = (date) => date.toISOString().slice(0, 10);
const fmtDate = (date, includeYear = false) =>
  new Intl.DateTimeFormat("en-AU", {
    day: "numeric",
    month: "short",
    ...(includeYear ? { year: "numeric" } : {}),
    timeZone: "UTC",
  }).format(date);
const zoneName = new Intl.DateTimeFormat("en-AU", {
  timeZone: zone,
  timeZoneName: "short",
});
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const esc = (value) =>
  String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll('"', "&quot;").replaceAll(">", "&gt;");
const PHOTOS = Object.fromEntries(
  names.map(
    (name) => [
      name,
      new URL(`../sky/bodies/${name.toLowerCase()}.webp`, import.meta.url).href,
    ],
  ),
);
const moonNames = [
  "Io",
  "Europa",
  "Ganymede",
  "Callisto",
  "Enceladus",
  "Tethys",
  "Dione",
  "Rhea",
  "Titan",
  "Iapetus",
];
const moonImages = Object.fromEntries(
  moonNames.map(
    (name) => [
      name,
      new URL(`moons/${name.toLowerCase()}.webp`, import.meta.url).href,
    ],
  ),
);
const moonIcons = Object.fromEntries(
  moonNames.map(
    (name) => [
      name,
      new URL(`moons/${name.toLowerCase()}-icon.webp`, import.meta.url).href,
    ],
  ),
);
const requestedDate = new URLSearchParams(location.search).get("date");
const requestedIndex = /^\d{4}-\d{2}-\d{2}$/.test(requestedDate || "")
  ? (Date.parse(requestedDate + "T00:00:00Z") - +dateOf(0)) / 86_400_000
  : NaN;
const initialNight = requestedIndex >= 0 && requestedIndex < TOTAL &&
    iso(dateOf(requestedIndex)) === requestedDate
  ? requestedIndex
  : 40;
// A dated entry opens both planner panels on the same observing evening.
if (requestedDate === iso(dateOf(initialNight))) $("night").value = requestedDate;
let data = {},
  ready = false,
  selected = initialNight,
  planet = "Jupiter",
  mode = "alt",
  start = 0,
  count = TOTAL,
  current = "Jupiter",
  frame = 0;
let index,
  satIndex,
  grs,
  profiles,
  events = [],
  OBJECT_REFERENCE = {},
  MEDIA = {};
let nightTicket = 0, editionTicket = 0, planetTicket = 0, planetTimer;
const getData = (filename) => readData(edition, filename);
const epochAt = (elapsed) => night.startUtc + (elapsed - 720) * 60000;
const toNightMinute = (stamp) =>
  clamp(
    720 + (Date.parse(stamp) - night.startUtc) / 60000,
    minutes[0],
    minutes.at(-1),
  );
const clock = (instant) => localTime(instant, zone);
const time = (elapsed) => clock(epochAt(elapsed)).time;
const scaleTicks = (end, interval) => [
  ...Array.from(
    { length: Math.ceil((end - 720) / interval) },
    (_, n) => 720 + n * interval,
  ),
  end,
];
function observingError(error) {
  console.warn(error);
  const message = error?.message ?? "";
  if (message === "Missing solar criterion") return "The Sun’s altitude limit is missing.";
  const missingPlanet = "Missing annual row for ";
  if (message.startsWith(missingPlanet)) {
    return "Yearly observing times are missing for " + message.slice(missingPlanet.length) + ".";
  }
  if (message === "Satellite offset schema unavailable") return "The moon positions couldn’t be read.";
  if (message === "Observing data do not match the selected location, year or schema") {
    return "The observing data don’t match this edition.";
  }
  return "The file couldn’t be downloaded or read.";
}

function displayTime(instant, includeYear = false) {
  const local = clock(instant);
  return fmtDate(new Date(local.date + "T00:00:00Z"), includeYear) +
    " " + local.time + " UTC" + local.offset;
}
const palette = [[0, [80, 50, 67]], [30, [161, 91, 114]], [60, [
  217,
  157,
  176,
]], [90, [251, 228, 235]]];
function altitudeColour(a) {
  if (a == null || a <= 0) return "#19252f";
  let i = 0;
  while (i < palette.length - 2 && a > palette[i + 1][0]) i++;
  const [lo, c1] = palette[i],
    [hi, c2] = palette[i + 1],
    f = clamp((a - lo) / (hi - lo), 0, 1);
  return `rgb(${c1.map((v, j) => Math.round(v + (c2[j] - v) * f)).join(",")})`;
}
const period = (v) =>
  v.alt == null
    ? "No night view"
    : v.time >= 16 * 60 && v.time < 22 * 60
    ? "Evening"
    : v.time >= 22 * 60 || v.time < 3 * 60
    ? "Overnight"
    : "Predawn";
const periodColors = {
  "Evening": "#b87583",
  "Overnight": "#799dbe",
  "Predawn": "#a7b4cf",
  "No night view": "#19252f",
};
function renderNames() {
  $("rowNames").innerHTML = "<span></span>" +
    names.map((n) =>
      `<button data-planet="${n}" aria-pressed="${n === planet}"><img src="${
        PHOTOS[n]
      }" alt="">${n}</button>`
    ).join("");
  $("rowNames").querySelectorAll("button").forEach((b) =>
    b.addEventListener("click", () => {
      planet = b.dataset.planet;
      renderSelection();
    })
  );
}
let geom = { w: 1, h: 320, top: 24, row: 42 };
let drag = null;
const annualDate = $("annualDate");
function renderAnnual() {
  if (!ready) return;
  const el = $("annual"),
    w = Math.max(130, el.clientWidth),
    h = el.clientHeight || 320,
    top = w < 400 ? 22 : 24,
    row = (h - top) / 7;
  geom = { w, h, top, row };
  el.setAttribute("viewBox", `0 0 ${w} ${h}`);
  let x = (i) => (i - start) / (count - 1) * w;
  let defs = "", rows = "", ticks = "";
  for (let k = 0; k < 7; k++) {
    const n = names[k], series = data[n], y = top + k * row + 3, hh = row - 6;
    let stops = "";
    if (mode === "alt") {
      for (let j = start; j < start + count; j++) {
        stops += `<stop offset="${
          (j - start) / (count - 1) * 100
        }%" stop-color="${altitudeColour(series[j].alt)}"/>`;
      }
      defs +=
        `<linearGradient id="pgrad${k}" x1="0%" x2="100%">${stops}</linearGradient>`;
      rows +=
        `<rect x="0" y="${y}" width="${w}" height="${hh}" fill="url(#pgrad${k})"/>`;
    } else {for (let j = start; j < start + count; j++) {
        let a = j === start ? 0 : x(j) - w / (count - 1) / 2,
          b = j === start + count - 1 ? w : x(j) + w / (count - 1) / 2;
        rows += `<rect x="${a}" y="${y}" width="${
          b - a + .2
        }" height="${hh}" fill="${periodColors[period(series[j])]}"/>`;
      }}
  }
  let last = -100;
  for (let m = 0; m < 12; m++) {
    let dd = Math.floor(
        (Date.UTC(year, m, 1) - Date.UTC(year, 0, 1)) / 86400000,
      ),
      ix = dd,
      px = x(ix);
    if (px < 0 || px > w) continue;
    ticks +=
      `<line x1="${px}" x2="${px}" y1="${top}" y2="${h}" stroke="#b5c1c8" opacity=".18"/>`;
    if (px - last > (w < 400 ? 37 : 47)) {
      const label = new Date(Date.UTC(year, m, 1)).toLocaleString("en-AU", {
        month: "short",
        timeZone: "UTC",
      });
      ticks += `<text x="${
        clamp(px + 4, 4, w - 24)
      }" y="15" fill="currentColor" font-size="${
        w < 400 ? 10 : 12
      }">${label}</text>`;
      last = px;
    }
  }
  el.innerHTML =
    `<defs>${defs}</defs>${rows}${ticks}<rect id="selRow" fill="none" stroke="#f5f1f1" stroke-width="1.5" pointer-events="none"/><line id="selLine" stroke="#ffffff" stroke-width="1.1" pointer-events="none"/><line id="selHandle" data-date-handle="" stroke="transparent" stroke-width="24" pointer-events="stroke"/><circle id="selPoint" r="3.5" fill="#ffffff" stroke="#19252f" pointer-events="none"/>`;
  renderSelection();
  $("range").textContent = count === TOTAL
    ? "Full year"
    : fmtDate(dateOf(start)) + " - " + fmtDate(dateOf(start + count - 1));
  el.classList.toggle("is-zoomed", count < TOTAL);
  $("minus").disabled = count === TOTAL;
  $("plus").disabled = count <= 7;
  $("full").disabled = count === TOTAL;
}
function renderLegend() {
  $("legend").innerHTML = mode === "alt"
    ? '<span><span class="swatch" style="background:#19252f"></span>No night view</span><div><div class="ramp"></div><div class="ramp-labels"><span>0&deg;</span><span>30&deg;</span><span>60&deg;</span><span>90&deg;</span></div></div><span>Altitude</span>'
    : Object.entries(periodColors).map(([n, c]) =>
      `<span><span class="swatch" style="background:${c}"></span>${n}</span>`
    ).join("");
}
function renderSelection() {
  if (!ready) return;
  const v = data[planet][selected],
    d = dateOf(selected),
    p = names.indexOf(planet),
    { w, h, top, row } = geom;
  const visible = selected >= start && selected < start + count,
    px = (selected - start) / (count - 1) * w;
  for (const id of ["selLine", "selHandle", "selPoint"]) {
    if ($(id)) $(id).style.display = visible ? "" : "none";
  }
  if ($("selRow")) {
    const q = $("selRow");
    q.setAttribute("x", .75);
    q.setAttribute("y", top + p * row + 2);
    q.setAttribute("width", Math.max(0, w - 1.5));
    q.setAttribute("height", row - 4);
  }
  if (visible && $("selLine")) {
    for (const line of [$("selLine"), $("selHandle")]) {
      line.setAttribute("x1", clamp(px, .6, w - .6));
      line.setAttribute("x2", clamp(px, .6, w - .6));
      line.setAttribute("y1", top);
      line.setAttribute("y2", h);
    }
    $("selPoint").setAttribute("cx", clamp(px, 3.5, w - 3.5));
    $("selPoint").setAttribute("cy", top + (p + .5) * row);
  }
  const date = iso(d);
  if (annualDate.value !== date) annualDate.value = date;
  $("annualZone").textContent = zoneName.formatToParts(new Date(+d + 12 * 3600000))
    .find((part) => part.type === "timeZoneName").value;
  const preview = $("annualDatePreview");
  preview.hidden = !visible || !(drag?.date && drag.moved);
  if (!preview.hidden) {
    preview.textContent = fmtDate(d, true);
    const width = preview.offsetWidth;
    preview.style.left = clamp(px - width / 2, 0, Math.max(0, w - width)) + "px";
  }
  updatePlannerLinks(date);
  $("planetTitle").textContent = planet;
  $("planetPhoto").src = PHOTOS[planet];
  $("planetStatus").textContent = v.alt == null
    ? (v.aboveHorizon === 0 ? "Below horizon" : "No night view")
    : period(v) + " · " + v.twilight;
  const f = (x, d = 1) => x == null ? "—" : Number(x).toFixed(d);
  $("planetFacts").innerHTML = `<div><dt>Best altitude</dt><dd>${f(v.alt)}${
    v.alt == null ? "" : "°"
  }</dd></div><div><dt>Local time</dt><dd>${
    v.local
      ? `<time datetime="${esc(v.local)}" title="${
        esc(displayTime(v.utc, true))
      }">${esc(v.local.slice(11, 16))}</time>`
      : "—"
  }</dd></div><div><dt>Solar elongation</dt><dd>${f(v.elong)}${
    v.elong == null ? "" : "°"
  }</dd></div><div><dt>Magnitude</dt><dd>${
    f(v.mag, 2)
  }</dd></div><div><dt>Maximum altitude</dt><dd>${
    f(v.maximum)
  }°</dd></div><div><dt>Time above horizon at night</dt><dd>${
    Math.round(v.duration / 60)
  } min</dd></div>`;
  $("skyLink").hidden = !v.local;
  if (v.local) {
    $("skyLink").href = skyLink(edition, v.utc, planet);
  }
  $("satJump").hidden = !["Jupiter", "Saturn"].includes(planet);
  $("rowNames").querySelectorAll("button").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.planet === planet))
  );
  queuePlanetNight();
}
function selectIndex(i, makeVisible = false) {
  selected = clamp(Math.round(i), 0, TOTAL - 1);
  if (makeVisible && (selected < start || selected >= start + count)) {
    start = clamp(selected - Math.floor(count / 2), 0, TOTAL - count);
    renderAnnual();
  } else renderSelection();
}
function zoom(change, anchor = selected, wheel = false) {
  let old = count, oldStart = start;
  count = change > 0
    ? Math.max(7, Math.ceil(count / 2))
    : Math.min(TOTAL, count * 2);
  if (count !== old) {
    const direction = count < old ? "in" : "out";
    if (wheel) globalThis.nabhastalaUsage?.wheel(direction);
    else globalThis.nabhastalaUsage?.record("view/zoom-" + direction);
  }
  let f = clamp((anchor - oldStart) / Math.max(1, old - 1), 0, 1);
  start = clamp(Math.round(anchor - f * (count - 1)), 0, TOTAL - count);
  renderAnnual();
}
$("altMode").addEventListener("click", () => {
  mode = "alt";
  $("altMode").setAttribute("aria-pressed", "true");
  $("timeMode").setAttribute("aria-pressed", "false");
  renderAnnual();
  renderLegend();
});
$("timeMode").addEventListener("click", () => {
  mode = "time";
  $("altMode").setAttribute("aria-pressed", "false");
  $("timeMode").setAttribute("aria-pressed", "true");
  renderAnnual();
  renderLegend();
});
$("plus").addEventListener("click", () => zoom(1));
$("minus").addEventListener("click", () => zoom(-1));
$("full").addEventListener("click", () => {
  start = 0;
  count = TOTAL;
  renderAnnual();
});
annualDate.addEventListener("change", () => {
  if (!annualDate.validity.valid) return;
  const day = (Date.parse(annualDate.value + "T00:00:00Z") - +dateOf(0)) / 86_400_000;
  selectIndex(day, true);
});
annualDate.addEventListener("blur", () => {
  if (!annualDate.validity.valid) annualDate.value = iso(dateOf(selected));
});

const annual = $("annual");
annual.addEventListener("pointerdown", (e) => {
  if (!e.isPrimary || e.button !== 0) return;
  drag = {
    id: e.pointerId,
    x: e.clientX,
    start,
    selected,
    width: annual.getBoundingClientRect().width,
    date: e.target.hasAttribute("data-date-handle"),
    moved: false,
  };
  annual.setPointerCapture(e.pointerId);
});
annual.addEventListener("pointermove", (e) => {
  if (drag?.id !== e.pointerId) return;
  const dx = e.clientX - drag.x;
  if (!drag.moved && Math.abs(dx) <= 4) return;
  drag.moved = true;
  const offset = dx / drag.width * (count - 1);
  if (drag.date) {
    selectIndex(clamp(drag.selected + offset, start, start + count - 1));
  } else if (count < TOTAL) {
    start = clamp(Math.round(drag.start - offset), 0, TOTAL - count);
    renderAnnual();
  }
});
function endAnnualDrag(e) {
  if (drag?.id !== e.pointerId) return;
  drag = null;
  $("annualDatePreview").hidden = true;
}
annual.addEventListener("pointerup", (e) => {
  if (drag?.id !== e.pointerId) return;
  const moved = drag.moved;
  if (moved && drag.date && drag.selected !== selected) globalThis.nabhastalaUsage?.record("date/marker");
  if (moved && !drag.date && drag.start !== start) globalThis.nabhastalaUsage?.record("view/pan");
  endAnnualDrag(e);
  if (!moved) {
    const r = annual.getBoundingClientRect();
    planet = names[
      clamp(Math.floor((e.clientY - r.top - geom.top) / geom.row), 0, 6)
    ];
    globalThis.nabhastalaUsage?.record("chart/" + planet);
    selectIndex(start + (e.clientX - r.left) / r.width * (count - 1));
  }
});
annual.addEventListener("pointercancel", endAnnualDrag);
annual.addEventListener("lostpointercapture", endAnnualDrag);
annual.addEventListener("wheel", (e) => {
  if (e.ctrlKey || e.metaKey) {
    e.preventDefault();
    const r = annual.getBoundingClientRect();
    zoom(
      e.deltaY < 0 ? 1 : -1,
      start + (e.clientX - r.left) / r.width * (count - 1), true,
    );
  }
}, { passive: false });
$("satJump").addEventListener("click", () => {
  if (["Jupiter", "Saturn"].includes(planet)) {
    $("night").value = iso(dateOf(selected));
    setSystem(planet);
  }
});
const colors = {
  Io: "#e2b56c",
  Europa: "#a3cce6",
  Ganymede: "#b5c99b",
  Callisto: "#d79ca0",
  Enceladus: "#d5e3ee",
  Tethys: "#91c5e4",
  Dione: "#e4b46c",
  Rhea: "#b4c79c",
  Titan: "#d58f6d",
  Iapetus: "#cf9fce",
};
const moonThumb = (n) =>
  moonImages[n]
    ? `<img src="${moonIcons[n]}" alt="">`
    : `<i style="--moon-colour:${colors[n]}"></i>`;
let night,
  minutes = [],
  satMinute = 1440,
  fieldExtent = 500,
  trackExtent = 500;
const svgText = (x, y, s, anchor = "start", size = 13, fill = "#aeb8bf") =>
  `<text x="${x}" y="${y}" text-anchor="${anchor}" font-size="${size}" fill="${fill}" font-family="Atkinson,Arial,sans-serif">${
    esc(s)
  }</text>`;
const line = (x1, y1, x2, y2, stroke = "#53606b", op = .42, dash = "") =>
  `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${stroke}" opacity="${op}" ${
    dash ? 'stroke-dasharray="' + dash + '"' : ""
  }/>`;
function signs() {
  const v = $("orientation").value;
  return [v === "sky" ? -1 : 1, v === "invert" ? 1 : -1];
}
async function readNight() {
  if (!ready) return;
  const ticket = ++nightTicket, system = current, day = $("night").value;
  night = null;
  closeObjectPop();
  $("satelliteContent").hidden = true;
  if (!day || !$("night").validity.valid) {
    $("satNote").textContent = `Select an observing date in ${year}.`;
    return;
  }
  updatePlannerLinks(day);
  if (!satIndex) {
    $("satNote").textContent = "Satellite ephemerides unavailable.";
    return;
  }
  $("satNote").textContent = `Loading ${system} for ${day}…`;
  try {
    const result = await satelliteNight(edition, system, day, satIndex);
    if (ticket !== nightTicket) return;
    const east = result.mf.indexOf("east_arcsec"),
      north = result.mf.indexOf("north_arcsec");
    if (east < 0 || north < 0) {
      throw new Error("Satellite offset schema unavailable");
    }
    night = {
      ...result,
      moons: Object.fromEntries(
        Object.entries(result.moonRows).map(
          ([name, rows]) => [name, rows.map((row) => [row[east], row[north]])],
        ),
      ),
    };
    minutes = Array.from(
      { length: night.parent.length },
      (_, i) => 720 + i * night.step / 60,
    );
    const slider = $("satTime");
    slider.min = minutes[0];
    slider.max = minutes.at(-1);
    satMinute = 1440;
    // Select local midnight even when the UTC elapsed night differs from 24 hours.
    const midnight = new Date(day + "T00:00:00Z");
    midnight.setUTCDate(midnight.getUTCDate() + 1);
    const localMidnight = localInstants(iso(midnight), "00:00", zone)[0];
    if (Number.isFinite(localMidnight)) {
      satMinute = 720 + (localMidnight - night.startUtc) / 60000;
    }
    slider.value = satMinute;
    trackExtent = Math.max(
      50,
      Math.ceil(
        Math.max(
          ...Object.values(night.moons).flat().map((v) => Math.abs(v[0])),
        ) / 50,
      ) * 50,
    );
    $("satelliteContent").hidden = false;
    renderKeys();
    renderTrack();
    renderSatellite();
  } catch (error) {
    if (ticket === nightTicket) {
      night = null;
      $("satelliteContent").hidden = true;
      $("satNote").textContent = `Unable to load ${system}. ${observingError(error)}`;
    }
  }
}
function setSystem(n) {
  current = n;
  document.querySelectorAll("[data-system]").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.system === current))
  );
  $("parentTitle").textContent = current;
  $("grsPanel").hidden = current !== "Jupiter";
  $("saturnGeometry").hidden = current !== "Saturn";
  readNight();
}
function renderKeys() {
  $("moonKey").innerHTML = Object.keys(night.moons).map((n) =>
    `<button type="button" class="moon-chip" data-reference="${n}" aria-label="Information about ${n}"><i style="--moon-colour:${
      colors[n]
    }"></i>${moonThumb(n)}<span>${n}</span></button>`
  ).join("");
  $("satNote").textContent =
    "Noon-to-noon observing night. Apparent satellite offsets from JPL Horizons.";
}
function position(name, elapsed) {
  return [
    moonValue(name, elapsed, "east_arcsec"),
    moonValue(name, elapsed, "north_arcsec"),
  ];
}
function renderTrack() {
  if (!night) return;
  const [sx] = signs(),
    l = 56,
    r = 660,
    top = 24,
    b = 341,
    x = (v) => (l + r) / 2 + sx * v / trackExtent * (r - l) / 2,
    y = (t) =>
      top + (t - minutes[0]) / (minutes.at(-1) - minutes[0]) * (b - top);
  let s = `<rect x="${l}" y="${top}" width="${r - l}" height="${
    b - top
  }" fill="#121b24"/>`;
  for (let v = -trackExtent; v <= trackExtent; v += trackExtent / 4) {
    let px = x(v);
    s += line(px, top, px, b, "#6c7983", v === 0 ? .8 : .28);
    if (Math.abs(v) === trackExtent || v === 0) {
      s += svgText(
        px,
        b + 19,
        v === 0 ? "0" : `${Math.abs(v).toFixed(0)}″`,
        "middle",
        11,
      );
    }
  }
  for (const t of scaleTicks(minutes.at(-1), 120)) {
    const py = y(t);
    s += line(l, py, r, py);
    s += svgText(l - 9, py + 4, time(t), "end", 11);
  }
  for (let i = 0; i < minutes.length - 1; i++) {
    const p = night.parent[i],
      alt = p[night.pf.indexOf("altitude_deg")],
      sun = p[night.pf.indexOf("sun_altitude_deg")];
    if (alt <= 0 || sun > index.criteria.sun_limit_deg) {
      s += `<rect x="${l}" y="${y(minutes[i])}" width="${r - l}" height="${
        y(minutes[i + 1]) - y(minutes[i])
      }" fill="#aab0b8" opacity=".09"/>`;
    }
  }
  if (current === "Jupiter" && $("grsDemo").checked) {
    for (
      const interval of grsIntervals("near_meridian_meets_altitude_criteria")
    ) {
      const a = y(toNightMinute(interval.start_utc)),
        z = y(toNightMinute(interval.end_utc));
      s += `<rect x="${l}" y="${a}" width="${r - l}" height="${
        z - a
      }" fill="#a85848" opacity=".24"/>`;
    }
  }
  for (const [n, vals] of Object.entries(night.moons)) {
    s += `<polyline fill="none" stroke="${
      colors[n]
    }" stroke-width="1.9" points="${
      vals.map((v, i) => `${x(v[0])},${y(minutes[i])}`).join(" ")
    }"/>`;
    for (let i = 0; i < vals.length; i++) {
      s += `<circle cx="${x(vals[i][0])}" cy="${y(minutes[i])}" r="2" fill="${
        colors[n]
      }" opacity=".75"/>`;
    }
  }
  s += svgText(
    l,
    b + 38,
    sx === -1 ? "East" : "West",
    "start",
    12,
    "currentColor",
  ) + svgText((l + r) / 2, b + 38, current, "middle", 12, "currentColor") +
    svgText(
      r,
      b + 38,
      sx === -1 ? "West" : "East",
      "end",
      12,
      "currentColor",
    ) + '<g id="trackSelection"></g>';
  $("tracks").innerHTML = s;
}
let lastScope = 2032;
function opticalSetup() {
  const input = $("scopeFL"), v = Number(input.value);
  if (input.validity.valid && v > 0) lastScope = v;
  const e = Number($("eyepieceFL").value),
    a = Number($("amplifier").value),
    r = Number($("reducer").value),
    auto = $("eyepieceAF").value === "baader",
    af = auto ? 68 - (e - 8) * 1.25 : Number($("eyepieceAF").value),
    effective = lastScope * a * r,
    mag = effective / e,
    tf = af / mag;
  return { effective, mag, af, tf, auto, e, a, r };
}
function syncAF() {
  const sel = $("eyepieceAF"),
    e = Number($("eyepieceFL").value),
    allowed = e >= 8 && e <= 24;
  sel.options[0].disabled = !allowed;
  if (!allowed && sel.value === "baader") sel.value = "60";
}
function resetOptics() {
  $("scopeFL").value = "2032";
  $("eyepieceFL").value = "24";
  $("eyepieceAF").value = "baader";
  $("amplifier").value = "2.5";
  $("reducer").value = "1";
  $("fieldMode").value = "optical";
  lastScope = 2032;
  syncAF();
  renderSatellite();
}
function updateOptics() {
  const o = opticalSetup();
  $("optMag").textContent = o.mag.toFixed(1) + "×";
  $("optAF").textContent = o.af.toFixed(1) + "°";
  $("optTrue").textContent = (o.tf * 60).toFixed(2) + "′";
  $("optEffective").textContent = o.effective.toFixed(0) + " mm";
  $("opticsNote").textContent =
    (o.auto
      ? "Baader Zoom IV: manufacturer click-stop fields, interpolated between stops. "
      : "") +
    "Nominal optical estimate; actual field depends on spacing, field stop and distortion." +
    (o.a !== 1 && o.r !== 1
      ? " Amplifier and reducer combined mathematically; optical compatibility is not guaranteed."
      : "");
  return o;
}

const labelMeasure = document.createElement("canvas").getContext("2d");
function layoutMoonLabels(points, cx, cy, R, photoWidth, photoHeight) {
  const matrix = $("fieldPlot").getScreenCTM(),
    ratio = matrix ? Math.hypot(matrix.a, matrix.b) : 1,
    expanded = $("eyepiecePanel").classList.contains("eyepiece-expanded");
  const fs = clamp((expanded ? 14 : 12) / Math.max(.1, ratio), 6, 17),
    pad = 2,
    gap = 4,
    pointPad = Math.max(2.2, 3 / Math.max(.1, ratio));
  labelMeasure.font = `${fs}px Atkinson, Arial, sans-serif`;
  const box = (x, y, w, h) => ({
    l: x - w / 2,
    r: x + w / 2,
    t: y - h / 2,
    b: y + h / 2,
  });
  const overlaps = (a, b, p = 0) =>
    a.l < b.r + p && a.r > b.l - p && a.t < b.b + p && a.b > b.t - p;
  const within = (b) =>
    [[b.l, b.t], [b.l, b.b], [b.r, b.t], [b.r, b.b]].every(([x, y]) =>
      Math.hypot(x - cx, y - cy) <= R - 3
    );
  const intersects = (a, b, r) => {
    let lo = 0, hi = 1;
    for (
      const [v, d, mn, mx] of [[a.x, b.x - a.x, r.l, r.r], [
        a.y,
        b.y - a.y,
        r.t,
        r.b,
      ]]
    ) {
      if (Math.abs(d) < 1e-8) {
        if (v < mn || v > mx) return false;
        continue;
      }
      let t1 = (mn - v) / d, t2 = (mx - v) / d;
      if (t1 > t2) [t1, t2] = [t2, t1];
      lo = Math.max(lo, t1);
      hi = Math.min(hi, t2);
      if (lo > hi) return false;
    }
    return true;
  };
  const segCross = (a, b, c, d) => {
    const cross = (p, q, r) =>
      (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x);
    return cross(a, b, c) * cross(a, b, d) < 0 &&
      cross(c, d, a) * cross(c, d, b) < 0;
  };
  const globe = box(cx, cy, photoWidth + gap, photoHeight + gap),
    moons = points.slice(1),
    obstacles = moons.map((p) => box(p.x, p.y, 2 * pointPad, 2 * pointPad)),
    placed = [],
    hidden = [];
  // Place crowded points first; stable name order resolves equal distances.
  const nearest = (p) =>
    Math.min(
      Math.hypot(p.x - cx, p.y - cy),
      ...moons.filter((q) => q !== p).map((q) =>
        Math.hypot(p.x - q.x, p.y - q.y)
      ),
    );
  const ordered = [...moons].sort((a, b) =>
    nearest(a) - nearest(b) || a.n.localeCompare(b.n)
  );
  for (const p of ordered) {
    const w = labelMeasure.measureText(p.n).width + 2 * pad,
      h = fs * 1.22 + 2 * pad,
      side = p.x > cx ? -1 : 1;
    let best = null;
    const candidates = [];
    candidates.push({ x: p.x + side * (w / 2 + 5), y: p.y - h / 2 - 3 });
    for (let d = 0; d <= R * 1.35; d += Math.max(4, fs * .55)) {
      for (let i = 0; i < 16; i++) {
        const a = (i / 16) * Math.PI * 2,
          ux = Math.cos(a),
          uy = Math.sin(a),
          clear = 5 + Math.abs(ux) * w / 2 + Math.abs(uy) * h / 2;
        candidates.push({
          x: p.x + ux * (clear + d),
          y: p.y + uy * (clear + d),
        });
      }
    }
    for (const c of candidates) {
      const b = box(c.x, c.y, w, h);
      if (
        !within(b) || overlaps(b, globe, 2) || obstacles.some((q) =>
          overlaps(b, q, 1)
        ) || placed.some((q) => overlaps(b, q.b, 3))
      ) continue;
      const end = { x: clamp(p.x, b.l, b.r), y: clamp(p.y, b.t, b.b) },
        dist = Math.hypot(end.x - p.x, end.y - p.y);
      if (
        placed.some((q) => intersects(p, end, q.b) || intersects(q.p, q.end, b))
      ) continue;
      let cost = dist + (c.y > p.y ? 1.5 : 0) +
        (Math.sign(c.x - p.x) !== side ? 1 : 0) + placed.filter((q) =>
            segCross(p, end, q.p, q.end)
          ).length * 60;
      if (
        intersects(p, end, globe) && !overlaps(box(p.x, p.y, 1, 1), globe)
      ) cost += 80;
      if (!best || cost < best.cost) best = { p, b, end, c, cost, dist };
    }
    if (best) placed.push(best);
    else hidden.push(p.n);
  }
  let svg = "";
  for (const q of placed) {
    if (q.dist > 5) {
      svg +=
        `<line class="field-label-leader" x1="${q.p.x}" y1="${q.p.y}" x2="${q.end.x}" y2="${q.end.y}" stroke="${
          colors[q.p.n]
        }" stroke-width="${
          Math.max(.55, .85 / Math.max(.1, ratio))
        }" opacity=".65"/>`;
    }
  }
  for (const q of placed) {
    const { b, c, p } = q;
    svg +=
      `<g class="field-label" data-label-object="${p.n}" aria-hidden="true"><rect x="${b.l}" y="${b.t}" width="${
        b.r - b.l
      }" height="${b.b - b.t}" fill="transparent"/>${
        svgText(c.x, c.y + fs * .34, p.n, "middle", fs, colors[p.n])
      }</g>`;
  }
  return { svg, hidden };
}

function renderSatellite() {
  if (!night) return;
  const t = satMinute,
    [sx, sy] = signs(),
    l = 56,
    r = 660,
    top = 24,
    b = 341,
    x = (v) => (l + r) / 2 + sx * v / trackExtent * (r - l) / 2,
    y = top + (t - minutes[0]) / (minutes.at(-1) - minutes[0]) * (b - top);
  $("satTime").value = t;
  $("timeLabel").textContent = displayTime(epochAt(t));
  $("fullTime").min = minutes[0];
  $("fullTime").max = minutes.at(-1);
  $("fullTime").value = t;
  $("fullTimeLabel").textContent = $("timeLabel").textContent;
  $("fullSystem").textContent = current;
  $("fullOrientation").value = $("orientation").value;
  let ts = line(l, y, r, y, "#f1ece0", .95, "4 3");
  for (const n of Object.keys(night.moons)) {
    let p = position(n, t);
    ts += `<circle cx="${
      x(p[0])
    }" cy="${y}" r="4" stroke="#121b24" stroke-width="1" fill="${colors[n]}"/>`;
  }
  if ($("trackSelection")) $("trackSelection").innerHTML = ts;
  const o = updateOptics(),
    fit = $("fieldMode").value === "system",
    ex = fit
      ? Math.max(
        ...Object.keys(night.moons).flatMap((n) =>
          night.moons[n].map((v) => Math.hypot(...v))
        ),
      ) * 1.12
      : o.tf * 1800,
    cx = 340,
    cy = 184,
    R = 158,
    scale = R / ex;
  let s =
    `<defs><clipPath id="fieldClip"><circle cx="${cx}" cy="${cy}" r="${R}"/></clipPath></defs><circle cx="${cx}" cy="${cy}" r="${
      R + 3
    }" fill="#25282c" stroke="#757b7b" stroke-width="1"/><circle cx="${cx}" cy="${cy}" r="${R}" fill="#070b10"/><g clip-path="url(#fieldClip)">`;
  // The shared portrait and eyepiece use the same geometry and textures.
  const pg = geometryAt(t),
    photoWidth = (pg.equatorial_diameter_arcsec || 0) * portraitWidth(current) *
      scale,
    photoHeight = photoWidth,
    textureHref = getPortrait(current, pg),
    pxFlip = -sx,
    pyFlip = -sy;
  const portrait = $("parentPhoto");
  if (portrait.getAttribute("src") !== textureHref) {
    portrait.src = textureHref;
  }
  portrait.alt = current +
    (textureHref.startsWith("data:")
      ? ", simulated view at the selected time"
      : ", archival image");
  portrait.style.transform = `scale(${pxFlip},${pyFlip})`;
  updateCircumstances(t, pg);
  let points = [{
    n: current,
    x: cx,
    y: cy,
    r: Math.max(12, photoWidth / 2),
  }];
  s +=
    `<g class="field-object" data-object="${current}" role="button" tabindex="0" aria-label="Information about ${current}" aria-pressed="${
      activeObject === current
    }"><g transform="translate(${cx} ${cy}) scale(${pxFlip} ${pyFlip})"><image href="${textureHref}" x="${
      -photoWidth / 2
    }" y="${
      -photoHeight / 2
    }" width="${photoWidth}" height="${photoHeight}" preserveAspectRatio="xMidYMid meet" pointer-events="none"/></g><circle class="object-hit" cx="${cx}" cy="${cy}" r="${
      Math.max(12, photoWidth / 2)
    }" fill="transparent"/></g>`;
  let off = [];
  for (const n of Object.keys(night.moons)) {
    const [a, b] = position(n, t);
    if (a === null || b === null) continue;
    const dx = sx * a * scale,
      dy = sy * b * scale,
      px = cx + dx,
      py = cy + dy;
    if (Math.hypot(dx, dy) > R) {
      off.push(n);
      continue;
    }
    const state = moonState(n, t), m = moonValue(n, t, "magnitude");
    if (
      state.includes("total_eclipse") ||
      state.includes("occultation")
    ) continue;
    const opacity = m == null ? .85 : clamp(.98 - (m - 5) * .085, .28, 1);
    points.push({ n, x: px, y: py, r: 12 });
    s +=
      `<g class="field-object" data-object="${n}" role="button" tabindex="0" aria-label="Information about ${n}" aria-pressed="${
        activeObject === n
      }"><circle class="object-hit" cx="${px}" cy="${py}" r="12" fill="transparent"/><circle class="object-point" cx="${px}" cy="${py}" r="1.2" fill="#f4f1e8" opacity="${opacity}"/></g>`;
  }
  if ($("showMoonLabels").checked) {
    const labels = layoutMoonLabels(
      points,
      cx,
      cy,
      R,
      photoWidth,
      photoHeight,
    );
    s += labels.svg;
    $("labelStatus").hidden = !labels.hidden.length;
    $("labelStatus").textContent = labels.hidden.length
      ? "Labels omitted to avoid overlap: " + labels.hidden.join(", ") +
        ". Select their points for identification."
      : "";
  } else $("labelStatus").hidden = true;
  fieldPoints = points;
  s += "</g>" +
    svgText(
      cx,
      cy - R - 10,
      sy === -1 ? "N" : "S",
      "middle",
      13,
      "currentColor",
    ) +
    svgText(
      cx,
      cy + R + 17,
      sy === -1 ? "S" : "N",
      "middle",
      13,
      "currentColor",
    ) +
    svgText(
      cx - R - 13,
      cy + 4,
      sx === -1 ? "E" : "W",
      "end",
      13,
      "currentColor",
    ) +
    svgText(
      cx + R + 13,
      cy + 4,
      sx === -1 ? "W" : "E",
      "start",
      13,
      "currentColor",
    );
  const target = ex * .42,
    power = 10 ** Math.floor(Math.log10(target)),
    unit =
      [1, 2, 5, 10].map((n) => n * power).filter((n) => n <= target).at(-1) ||
      power,
    bar = unit * scale;
  s += line(145, cy + R + 29, 145 + bar, cy + R + 29, "currentColor", .9) +
    line(145, cy + R + 25, 145, cy + R + 33, "currentColor", .9) +
    line(145 + bar, cy + R + 25, 145 + bar, cy + R + 33, "currentColor", .9) +
    svgText(
      145 + bar / 2,
      cy + R + 18,
      `${unit}\u2033`,
      "middle",
      11,
      "currentColor",
    );
  const focusedObject = $("fieldPlot").contains(document.activeElement)
    ? document.activeElement.dataset.object
    : null;
  $("fieldPlot").innerHTML = s;
  refreshObjectPop();
  if (focusedObject) {
    $("fieldPlot").querySelector(`[data-object="${focusedObject}"]`)?.focus({
      preventScroll: true,
    });
  }
  $("fieldScale").textContent = `${
    fit ? "Illustrative full-system field" : "Optical field diameter"
  }: ${(2 * ex).toFixed(1)}\u2033 (${(2 * ex / 60).toFixed(2)}\u2032)`;
  $("fieldOutside").textContent = off.length
    ? "Outside field: " + off.join(", ")
    : "All plotted moons within field";
  const fmtOffset = (v, p, n) =>
    v === null
      ? "—"
      : Math.abs(v) < .005
      ? "0.00\u2033"
      : `${Math.abs(v).toFixed(2)}\u2033 ${v > 0 ? p : n}`;
  $("moonTable").innerHTML = Object.keys(night.moons).map((n) => {
    const [a, b] = position(n, t);
    return `<tr><td><button type="button" class="moon-name" data-reference="${n}" aria-label="Information about ${n}"><i style="--moon-colour:${
      colors[n]
    }"></i>${moonThumb(n)}<span>${n}</span></button></td><td>${
      fmtOffset(a, "E", "W")
    }</td><td>${fmtOffset(b, "N", "S")}</td><td>${
      esc(moonState(n, t).map((event) => eventLabel(event, current)).join(", ") || "—")
    }</td></tr>`;
  }).join("");
  $("satState").textContent = displayTime(epochAt(t), true);
  $("satSkyLink").href = skyLink(edition, epochAt(t), current);
  renderGRS();
}
function renderGRS() {
  if (!night || current !== "Jupiter") return;
  const l = 20,
    r = 660,
    top = 27,
    b = 65,
    xx = (t) => l + (t - 720) / (minutes.at(-1) - 720) * (r - l);
  let s = `<rect x="${l}" y="${top}" width="${r - l}" height="${
    b - top
  }" fill="#121b24"/>`;
  for (const t of scaleTicks(minutes.at(-1), 120)) {
    s += line(xx(t), top, xx(t), b, "#80919f", .3) +
      svgText(xx(t), b + 19, time(t), "middle", 10, "currentColor");
  }
  const g = grsAt(satMinute);
  if ($("grsDemo").checked && grs) {
    for (
      const type of [
        "earth_facing",
        "near_meridian",
        "near_meridian_meets_altitude_criteria",
      ]
    ) {
      for (const q of grsIntervals(type)) {
        const a = xx(toNightMinute(q.start_utc)),
          z = xx(toNightMinute(q.end_utc));
        s += `<rect x="${a}" y="${top + 2}" width="${z - a}" height="${
          b - top - 4
        }" fill="${
          type === "earth_facing"
            ? "#513e3d"
            : type === "near_meridian"
            ? "#81534a"
            : "#ae6656"
        }"/>`;
      }
    }
    for (
      const q of grs.events.filter((q) => q.observing_date === night.day)
    ) {
      const m = toNightMinute(q.timestamp_utc);
      s += line(xx(m), top - 8, xx(m), b, "#f3c6aa", 1) +
        svgText(xx(m), 15, time(m), "middle", 11, "currentColor");
    }
  }
  const expiry = grs?.model?.valid_until_utc;
  $("grsValidity").textContent = expiry
    ? `Great Red Spot predictions are available until ${
      fmtDate(new Date(expiry), true)
    } (UTC). Its appearance is approximate.`
    : "No Great Red Spot forecast is available.";
  $("grsState").textContent = !g.valid
    ? "Forecast unavailable"
    : !g.facing
    ? "Far side of Jupiter"
    : g.near
    ? "Near central meridian"
    : "Earth-facing";
  $("grsText").textContent = g.valid
    ? "System II model · " + (g.near
      ? "The Great Red Spot is near Jupiter’s central meridian."
      : "The Great Red Spot is away from Jupiter’s central meridian.") +
      " Shading shows when the spot faces Earth, nears the meridian or meets the altitude limit."
    : "No Great Red Spot forecast at the selected instant.";
  s += line(xx(satMinute), top, xx(satMinute), b, "#f6eee1", 1, "3 3");
  $("grsPlot").innerHTML = s;
}
function scheduleSatellite(t) {
  if (!night) return;
  satMinute = clamp(Math.round(t / 5) * 5, minutes[0], minutes.at(-1));
  if (frame) return;
  frame = requestAnimationFrame(() => {
    frame = 0;
    renderSatellite();
  });
}
$("satTime").addEventListener(
  "input",
  () => scheduleSatellite(Number($("satTime").value)),
);
$("night").addEventListener("change", readNight);
$("orientation").addEventListener("change", () => {
  renderTrack();
  renderSatellite();
});
for (
  const id of [
    "eyepieceFL",
    "eyepieceAF",
    "amplifier",
    "reducer",
    "fieldMode",
  ]
) {
  $(id).addEventListener("change", () => {
    syncAF();
    renderSatellite();
  });
}
$("scopeFL").addEventListener("input", () => {
  if ($("scopeFL").validity.valid && Number($("scopeFL").value) > 0) {
    renderSatellite();
  }
});
$("scopeFL").addEventListener("blur", () => {
  if (!$("scopeFL").validity.valid || !Number($("scopeFL").value)) {
    $("scopeFL").value = lastScope;
  }
  renderSatellite();
});
$("resetOptics").addEventListener("click", resetOptics);
$("openOptics").addEventListener(
  "click",
  () => $("opticsDialog").showModal(),
);
for (const id of ["closeOptics", "doneOptics"]) {
  $(id).addEventListener("click", () => $("opticsDialog").close());
}
$("opticsDialog").addEventListener(
  "close",
  () => $("openOptics").focus({ preventScroll: true }),
);
$("showMoonLabels").addEventListener("change", renderSatellite);
$("grsDemo").addEventListener("change", () => {
  renderTrack();
  renderSatellite();
});
document.querySelectorAll("[data-system]").forEach((b) =>
  b.addEventListener("click", () => setSystem(b.dataset.system))
);
let draggingTrack = false;
function trackPointer(e) {
  if (!night) return;
  const box = $("tracks").getBoundingClientRect(),
    y = (e.clientY - box.top) / box.height * 385;
  const val = minutes[0] +
    clamp((y - 24) / (341 - 24), 0, 1) * (minutes.at(-1) - minutes[0]);
  scheduleSatellite(val);
}
$("tracks").style.touchAction = "none";
$("tracks").addEventListener("pointerdown", (e) => {
  draggingTrack = true;
  $("tracks").setPointerCapture(e.pointerId);
  trackPointer(e);
});
$("tracks").addEventListener("pointermove", (e) => {
  if (draggingTrack) trackPointer(e);
});
for (const ev of ["pointerup", "pointercancel"]) {
  $("tracks").addEventListener(ev, () => {
    if (draggingTrack && ev === "pointerup") globalThis.nabhastalaUsage?.record("satellites/" + current + "/time/tracks");
    draggingTrack = false;
  });
}

let activeObject = null, fieldPoints = [], referenceReturn = null;
const objectImage = (n) => moonImages[n] || PHOTOS[n];
function setPressed() {
  document.querySelectorAll("#fieldPlot [data-object]").forEach((el) =>
    el.setAttribute(
      "aria-pressed",
      String(el.dataset.object === activeObject),
    )
  );
}
function closeObjectPop(focus = false) {
  const n = activeObject;
  activeObject = null;
  $("objectPop").hidden = true;
  setPressed();
  if (focus && n) {
    const target = [...$("fieldPlot").querySelectorAll("[data-object]")].find(
      (el) => el.dataset.object === n,
    );
    target?.focus({ preventScroll: true });
  }
}
function refreshObjectPop() {
  if (!activeObject) return;
  const n = activeObject, p = fieldPoints.find((v) => v.n === n);
  if (!p) {
    closeObjectPop();
    return;
  }
  const ref = OBJECT_REFERENCE[n];
  $("popImage").src = objectImage(n);
  $("popName").textContent = n;
  $("popKind").textContent = ref.kind;
  $("popMeta").textContent = n === current
    ? `Apparent equatorial diameter: ${
      parentValue(satMinute, "equatorial_diameter_arcsec").toFixed(2)
    }″.`
    : `Angular separation from ${current}: ${
      moonValue(n, satMinute, "separation_arcsec")?.toFixed(1) ?? "unavailable"
    }″ · magnitude ${
      moonValue(n, satMinute, "magnitude")?.toFixed(2) ?? "unavailable"
    }. ${moonState(n, satMinute).map((event) => eventLabel(event, current)).join(", ")}`;
  $("objectPop").hidden = false;
  setPressed();
  positionObjectPop(p);
}
function positionObjectPop(p) {
  if (window.matchMedia("(max-width:650px)").matches) return;
  const wrap = $("eyepieceWrap"),
    svg = $("fieldPlot"),
    pop = $("objectPop"),
    r = wrap.getBoundingClientRect(),
    matrix = svg.getScreenCTM();
  if (!matrix) return;
  const xy = new DOMPoint(p.x, p.y).matrixTransform(matrix),
    centre = new DOMPoint(340, 184).matrixTransform(matrix),
    x = xy.x - r.left,
    y = xy.y - r.top,
    w = pop.offsetWidth,
    h = pop.offsetHeight;
  const gap = 12;
  let left = x >= centre.x - r.left ? x + gap : x - w - gap;
  let top = y - h / 2;
  if (left < 0 || left + w > r.width) {
    left = Math.max(0, Math.min(r.width - w, x - w / 2));
    top = y < centre.y - r.top ? y - h - gap : y + gap;
    if (top < 0 || top + h > r.height) {
      top = y < centre.y - r.top ? 0 : r.height - h;
    }
  }
  left = Math.max(0, Math.min(r.width - w, left));
  top = Math.max(0, Math.min(r.height - h, top));
  pop.style.left = left + "px";
  pop.style.top = top + "px";
}
function selectObject(n) {
  if (!OBJECT_REFERENCE[n]) return;
  globalThis.nabhastalaUsage?.record("inspect/" + n);
  activeObject = n;
  refreshObjectPop();
}
function openReference(n, returnTo) {
  const ref = OBJECT_REFERENCE[n];
  if (!ref) return;
  const source = { popMore: "more", planetInfo: "planet", parentInfo: "parent" }[returnTo?.id]
    || (returnTo?.closest("#moonKey") ? "key" : "table");
  globalThis.nabhastalaUsage?.record("info/" + source + "/" + n);
  referenceReturn = returnTo || document.activeElement;
  $("referenceTitle").textContent = n;
  $("referenceKind").textContent = ref.kind;
  $("referenceImage").src = objectImage(n);
  $("referenceDescription").textContent = ref.description;
  $("referenceFacts").replaceChildren(...ref.facts.map(([label, value]) => {
    const row = document.createElement("div"),
      dt = document.createElement("dt"),
      dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = value;
    row.append(dt, dd);
    return row;
  }));
  $("referenceWiki").href = ref.source;
  $("referenceImageSource").href = ref.imageSource || MEDIA[n].source;
  $("referenceCredit").textContent = ": " +
    (ref.imageCredit || MEDIA[n].credit);
  $("referenceDialog").showModal();
}
$("fieldPlot").addEventListener("click", (e) => {
  const label = e.target.closest("[data-label-object]");
  if (label) {
    selectObject(label.dataset.labelObject);
    return;
  }
  const mat = $("fieldPlot").getScreenCTM();
  if (!mat) return;
  const pt = new DOMPoint(e.clientX, e.clientY).matrixTransform(
    mat.inverse(),
  );
  const candidates = fieldPoints.map((p) => ({
    ...p,
    d: Math.hypot(pt.x - p.x, pt.y - p.y),
  })).filter((p) => p.d <= p.r).sort((a, b) => a.d - b.d);
  if (candidates.length) selectObject(candidates[0].n);
  else closeObjectPop();
});
$("fieldPlot").addEventListener("keydown", (e) => {
  const el = e.target.closest("[data-object]");
  if (el && ["Enter", " "].includes(e.key)) {
    e.preventDefault();
    selectObject(el.dataset.object);
    $("popMore").focus({ preventScroll: true });
  }
});
for (const id of ["moonKey", "moonTable"]) {
  $(id).addEventListener("click", (e) => {
    const b = e.target.closest("[data-reference]");
    if (b) {
      openReference(b.dataset.reference, b);
    }
  });
}
$("popClose").addEventListener("click", () => closeObjectPop(true));
$("popMore").addEventListener("click", () => {
  if (activeObject) openReference(activeObject, $("popMore"));
});
$("referenceClose").addEventListener(
  "click",
  () => $("referenceDialog").close(),
);
$("referenceDialog").addEventListener("close", () => {
  if (referenceReturn?.isConnected) {
    referenceReturn.focus({ preventScroll: true });
  }
});
$("planetInfo").addEventListener(
  "click",
  () => openReference(planet, $("planetInfo")),
);
$("parentInfo").addEventListener(
  "click",
  () => openReference(current, $("parentInfo")),
);
document.addEventListener("pointerdown", (e) => {
  if (
    activeObject && !$("eyepieceWrap").contains(e.target) &&
    !$("referenceDialog").open
  ) closeObjectPop();
});
document.addEventListener("keydown", (e) => {
  if (
    e.key === "Escape" && activeObject &&
    !document.querySelector("dialog[open]")
  ) closeObjectPop(true);
});
let eyepieceResizeFrame = 0;
function refreshEyepieceSize() {
  if (eyepieceResizeFrame) return;
  eyepieceResizeFrame = requestAnimationFrame(() => {
    eyepieceResizeFrame = 0;
    if (night) renderSatellite();
  });
}
window.addEventListener("resize", refreshEyepieceSize);
new ResizeObserver(refreshEyepieceSize).observe($("eyepieceWrap"));

let eyepieceExpanded = false,
  previousOverflow = "",
  previousFocus = null,
  blockedSiblings = [],
  dialogHomes = [];
function setEyepieceExpanded(on) {
  if (on === eyepieceExpanded) return;
  const panel = $("eyepiecePanel"), trigger = $("expandEyepiece");
  globalThis.nabhastalaUsage?.record("satellites/" + current + "/expanded/" + (on ? "on" : "off"));
  eyepieceExpanded = on;
  if (on) {
    previousFocus = document.activeElement;
    previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    for (const id of ["opticsDialog", "referenceDialog"]) {
      const d = $(id), marker = document.createComment("dialog home " + id);
      d.before(marker);
      panel.append(d);
      dialogHomes.push([d, marker]);
    }
    for (let el = panel; el && el !== document.body; el = el.parentElement) {
      for (const sibling of el.parentElement.children) {
        if (sibling !== el && !sibling.inert) {
          sibling.inert = true;
          blockedSiblings.push(sibling);
        }
      }
    }
    panel.classList.add("eyepiece-expanded");
    $("fullEyepieceControls").hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    trigger.setAttribute("aria-label", "Exit fullscreen eyepiece");
    trigger.title = "Exit fullscreen";
    $("expandText").textContent = "Exit fullscreen";
    $("expandPath").setAttribute(
      "d",
      "M4 9h5V4m11 5h-5V4M9 20v-5H4m11 5v-5h5",
    );
    trigger.focus({ preventScroll: true });
  } else {
    for (const [d, marker] of dialogHomes) marker.replaceWith(d);
    dialogHomes = [];
    for (const el of blockedSiblings) el.inert = false;
    blockedSiblings = [];
    document.body.style.overflow = previousOverflow;
    panel.classList.remove("eyepiece-expanded");
    $("fullEyepieceControls").hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-label", "Expand eyepiece to fullscreen");
    trigger.title = "Expand eyepiece";
    $("expandText").textContent = "Fullscreen";
    $("expandPath").setAttribute("d", "M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5");
    if (previousFocus?.isConnected) {
      previousFocus.focus({ preventScroll: true });
    }
  }
  refreshEyepieceSize();
}
function exitEyepiece() {
  if (
    document.fullscreenElement === $("eyepiecePanel") &&
    document.exitFullscreen
  ) document.exitFullscreen().catch(() => setEyepieceExpanded(false));
  else setEyepieceExpanded(false);
}
$("expandEyepiece").addEventListener("click", () => {
  if (eyepieceExpanded) {
    exitEyepiece();
    return;
  }
  setEyepieceExpanded(true);
  const panel = $("eyepiecePanel");
  if (panel.requestFullscreen && document.fullscreenEnabled) {
    panel.requestFullscreen().catch(
      () => {/* viewport fallback stays active */},
    );
  }
});
document.addEventListener("fullscreenchange", () => {
  if (!document.fullscreenElement && eyepieceExpanded) {
    setEyepieceExpanded(false);
  } else refreshEyepieceSize();
});
$("fullTime").addEventListener(
  "input",
  () => scheduleSatellite(Number($("fullTime").value)),
);
$("fullOrientation").addEventListener("change", () => {
  $("orientation").value = $("fullOrientation").value;
  renderTrack();
  renderSatellite();
});
document.addEventListener("keydown", (e) => {
  if (
    e.key === "Escape" && eyepieceExpanded && !document.fullscreenElement &&
    !document.querySelector("dialog[open]") && !activeObject
  ) {
    e.preventDefault();
    exitEyepiece();
  }
}, true);

async function loadEdition({ reload = false } = {}) {
  const ticket = ++editionTicket;
  ++nightTicket;
  ++planetTicket;
  ready = false;
  night = null;
  $("retryData").hidden = true;
  $("visibility").hidden = true;
  $("satellites").hidden = true;
  $("loadState").hidden = false;
  $("loadState").textContent = "Loading ephemerides…";
  try {
    index = assertEdition(
      await readData(edition, "planetary-nights-index.json.gz", { reload }),
      edition,
    );
    if (ticket !== editionTicket) return;
    if (!Number.isFinite(index.criteria?.sun_limit_deg)) {
      throw new Error("Missing solar criterion");
    }
    $("planetSolarLimit").textContent = Math.abs(index.criteria.sun_limit_deg);
    const lookup = new Map(index.summaries.map((row) => {
      const item = record(row, index.summary_fields);
      return [item.planet + "|" + item.observing_date, item];
    }));
    data = Object.fromEntries(names.map((name) => [
      name,
      days.map((day) => {
        const row = lookup.get(name.toLowerCase() + "|" + iso(dateOf(day)));
        if (!row) throw new Error(`Missing annual row for ${name}`);
        const utc = row.criteria_seconds > 0
          ? Date.parse(row.best_time_utc)
          : NaN;
        const local = Number.isFinite(utc) ? clock(utc) : null;
        return {
          utc,
          alt: local ? row.best_altitude_deg : null,
          local: row.best_time_local && local ? row.best_time_local : null,
          time: local
            ? Number(local.time.slice(0, 2)) * 60 + Number(local.time.slice(3))
            : null,
          elong: row.solar_elongation_deg,
          twilight: row.twilight,
          mag: row.magnitude,
          maximum: row.maximum_altitude_deg,
          duration: row.criteria_seconds,
          aboveHorizon: row.above_horizon_seconds,
        };
      }),
    ]));
    ready = true;
    $("visibility").hidden = false;
    $("loadState").hidden = true;
    renderAnnual();
  } catch (error) {
    if (ticket !== editionTicket) return;
    $("loadState").textContent =
      `Planetary ephemerides unavailable. ${observingError(error)}`;
    $("retryData").hidden = false;
    return;
  }
  // Independent loads keep annual tracks usable when a satellite or texture file fails.
  const satellites = (async () => {
    satIndex = assertEdition(await getData("satellite-systems.json"), edition);
    $("satellites").hidden = false;
    setSystem(current);
  })().catch((error) => {
    $("satellites").hidden = false;
    $("satelliteContent").hidden = true;
    $("satNote").textContent =
      `Satellite ephemerides unavailable. ${observingError(error)}`;
  });
  const eventsRequest = getData("satellite-events.json.gz").then((file) => {
    events = file.events.map((row) => record(row, file.fields));
  }).catch(() => {
    events = null;
  });
  await Promise.all([
    satellites,
    eventsRequest,
    readGrs(edition).then((value) => {
      grs = value;
    }).catch(() => {
      grs = null;
    }),
    getProfiles().then((value) => {
      profiles = value;
    }).catch(() => {
      profiles = null;
    }),
  ]);
  if (ticket === editionTicket && night) {
    renderTrack();
    renderSatellite();
  }
}
$("retryData").addEventListener("click", () => loadEdition({ reload: true }));
function queuePlanetNight() {
  clearTimeout(planetTimer);
  const ticket = ++planetTicket;
  planetTimer = setTimeout(() => loadPlanetNight(ticket), 80);
}
async function loadPlanetNight(ticket) {
  const day = iso(dateOf(selected)), name = planet;
  $("planetNightTitle").textContent = name + " · " +
    fmtDate(dateOf(selected), true);
  $("planetNightStatus").textContent = "Loading nightly track…";
  $("planetNightPlot").innerHTML = "";
  $("planetNightEvents").textContent = "";
  try {
    const d = await getData(
      listedMonth(index.months, day, "planetary-nights"),
    );
    if (ticket !== planetTicket || !ready) return;
    const ti = d.time_fields.indexOf("observing_date"),
      ai = d.planet_fields.indexOf("altitude_deg"),
      si = d.common_fields.indexOf("sun_altitude_deg"),
      ui = d.time_fields.indexOf("timestamp_utc"),
      [start, stop] = nightBounds(day, zone),
      duration = stop - start,
      indices = d.times.map((t, i) => t[ti] === day ? i : -1).filter((i) =>
        i >= 0
      );
    if (
      [ti, ai, si, ui].some((value) => value < 0) || !indices.length ||
      Date.parse(d.times[indices[0]][ui]) !== start ||
      indices.length * d.step_seconds * 1000 !== duration
    ) {
      throw Error("Incomplete nightly track");
    }
    const l = 42,
      r = 666,
      top = 10,
      b = 174,
      x = (t) => l + (t - start) / duration * (r - l),
      y = (a) => top + (90 - a) / 180 * (b - top);
    let svg = `<rect x="${l}" y="${top}" width="${r - l}" height="${
      b - top
    }" fill="#121b24"/>`;
    for (const i of indices) {
      const t = Date.parse(d.times[i][ui]),
        sun = d.common[i][si],
        c = sun > 0
          ? "#7f8490"
          : sun > -6
          ? "#596472"
          : sun > -12
          ? "#3f4d60"
          : sun > -18
          ? "#28394d"
          : "#111922";
      svg += `<rect x="${x(t)}" y="${top}" width="${
        (r - l) * d.step_seconds * 1000 / duration
      }" height="${b - top}" fill="${c}"/>`;
    }
    for (const a of [-90, -45, 0, 45, 90]) {
      svg += line(l, y(a), r, y(a), "#aab5bd", a === 0 ? .8 : .22) +
        svgText(l - 5, y(a) + 4, a + "°", "end", 10, "currentColor");
    }
    for (const m of scaleTicks(720 + duration / 60000, 180)) {
      svg += svgText(
        x(start + (m - 720) * 60000),
        b + 18,
        clock(start + (m - 720) * 60000).time,
        "middle",
        10,
        "currentColor",
      );
    }
    svg += `<polyline fill="none" stroke="#e0aabd" stroke-width="2.1" points="${
      indices.map((i) =>
        `${x(Date.parse(d.times[i][ui]))},${
          y(d.planets[name.toLowerCase()][i][ai])
        }`
      ).join(" ")
    }"/>`;
    $("planetNightPlot").innerHTML = svg;
    $("planetNightStatus").textContent =
      "Five-minute altitude · local noon to noon";
    const e = d.events.filter((q) =>
      q.observing_date === day && q.planet === name.toLowerCase()
    );
    $("planetNightEvents").textContent = e.map((q) =>
      q.event.replaceAll("_", " ") + " " +
      displayTime(Date.parse(q.timestamp_utc))
    ).join(" · ") ||
      "No geometric horizon or transit event in this interval.";
  } catch (e) {
    if (ticket === planetTicket) {
      $("planetNightStatus").textContent = "Nightly track unavailable. " +
        observingError(e);
    }
  }
}
function parentValue(t, key, wrap = false) {
  return interpolate(
    night.parent,
    night.pf,
    key,
    (t - 720) * 60 / night.step,
    wrap,
  );
}
function moonValue(n, t, key) {
  return interpolate(
    night.moonRows[n],
    night.mf,
    key,
    (t - 720) * 60 / night.step,
  );
}
function activeInterval(q, t) {
  const u = epochAt(t);
  return u >= Date.parse(q.start_utc) && u < Date.parse(q.end_utc);
}
function moonState(n, t) {
  return (events ?? []).filter((q) =>
    q.system.toLowerCase() === current.toLowerCase() && q.moon === n &&
    activeInterval(q, t)
  ).map((q) => q.event);
}
function eventLabel(n, system) {
  return ({
    transit: "Transit",
    occultation: `Occultation · behind ${system}`,
    umbral_eclipse: "Umbral eclipse",
    total_eclipse: "Total eclipse",
    shadow_axis_transit: "Shadow-axis transit",
  })[n] || n;
}
function grsIntervals(type) {
  return grs
    ? grs.intervals.filter((q) =>
      q.type === type && q.observing_date === night.day
    )
    : [];
}
function grsAt(t) {
  return forecastAt(grs, epochAt(t), night.day);
}
function geometryAt(t) {
  return planetGeometry(
    night,
    epochAt(t),
    current === "Jupiter" ? grs : null,
    $("grsDemo").checked,
  );
}
function getPortrait(system, geometry) {
  try {
    if (profiles) return planetTextureURL(system, geometry, profiles);
  } catch {
    // Keep the archival photograph when geometry or canvas rendering fails.
  }
  return PHOTOS[system];
}
function updateCircumstances(t, g) {
  const alt = parentValue(t, "altitude_deg"),
    sun = parentValue(t, "sun_altitude_deg");
  $("satCircumstances").textContent = `${current} altitude ${
    alt?.toFixed(1) ?? "—"
  }° · Sun ${sun?.toFixed(1) ?? "—"}° · ${
    alt <= 0
      ? "Below horizon"
      : sun > index.criteria.sun_limit_deg
      ? "Sky too bright"
      : "Above horizon at night"
  }.`;
  $("ringGeometryText").textContent = current === "Saturn"
    ? `Ring opening ${(g.observer_planetocentric_lat_deg?.toFixed(2) ??
      "—")}° · major-axis position angle ${
      (((g.pole_position_angle_deg + 90) % 180 + 180) % 180).toFixed(1)
    }° · ${
      ringFace(g) === "lit"
        ? "illuminated"
        : ringFace(g) === "unlit"
        ? "unilluminated"
        : "edge-on or unlit"
    } face.`
    : "";
  const filtered = (events ?? []).filter((q) =>
    q.system.toLowerCase() === current.toLowerCase() &&
    Date.parse(q.end_utc) > night.startUtc &&
    Date.parse(q.start_utc) < night.stopUtc
  );
  $("satEventList").innerHTML = events === null
    ? '<p class="small muted">Satellite event data unavailable.</p>'
    : filtered.length
    ? `<table class="moon-table"><thead><tr><th>Moon</th><th>Event</th><th>Start (local)</th><th>End (local)</th></tr></thead><tbody>${
      filtered.map((q) =>
        `<tr><td>${esc(q.moon)}</td><td>${esc(eventLabel(q.event, q.system))}${
          activeInterval(q, t) ? " · active" : ""
        }</td><td>${displayTime(Date.parse(q.start_utc))}</td><td>${
          displayTime(Date.parse(q.end_utc))
        }</td></tr>`
      ).join("")
    }</tbody></table><p class="small muted">Times include daylight and events below the horizon. Shadow times follow the centre of the shadow.</p>`
    : '<p class="small muted">No satellite events this night.</p>';
}

$("jupIcon").src = PHOTOS.Jupiter;
$("satIcon").src = PHOTOS.Saturn;
for (const id of ["topSources", "sourcesLink"]) {
  $(id).addEventListener("click", (e) => {
    e.preventDefault();
    $("sources-disclaimers").showModal();
  });
}
$("closeSources").addEventListener(
  "click",
  () => $("sources-disclaimers").close(),
);
Promise.all([
  fetch(new URL("object-reference.json", import.meta.url)).then((r) => {
    if (!r.ok) throw new Error("Object facts unavailable");
    return r.json();
  }),
  fetch(new URL("../sky/media.json", import.meta.url)).then((r) => {
    if (!r.ok) throw new Error("Object credits unavailable");
    return r.json();
  }),
]).then(([reference, media]) => {
  OBJECT_REFERENCE = reference.objects;
  MEDIA = media;
  $("photoCredits").innerHTML = names.map((name) =>
    `<p><a href="${esc(media[name].source)}">${name}</a>: ${
      esc(media[name].credit)
    }.</p>`
  ).join("");
}).catch(() => {
  $("photoCredits").textContent = "Archival photo credits unavailable.";
});
renderNames();
renderLegend();
new ResizeObserver(() => renderAnnual()).observe($("annual"));
loadEdition();
