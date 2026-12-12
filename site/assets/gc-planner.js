import { updatePlannerLinks } from "./edition-nav.js";
import {
  astronomicalDarkness,
  compareWindows,
  GC,
  GC_AZ,
  ILLUM,
  maximumWithin,
  MINUTE,
  MOON,
  observingWindows,
  sample,
  SEP,
} from "./gc-data.js";
import { buildHeatmap, legends, paintAnnual, paintNight } from "./gc-plots.js";
import { createSky, starObject } from "./sky/astronomy.js";
import { drawChart, loadMilky, planets } from "./sky/sky-canvas.js";
import { localInstants, localTime } from "./sky/sky-time.js";

const $ = (id) => document.getElementById(id);
const root = $("gc-planner");
const site = root.dataset.site;
const year = Number(root.dataset.year);
const annualCanvas = $("heat"), nightCanvas = $("night");
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const julianDate = (text) => Date.parse(text + "T12:00:00Z");
const capitalize = (text) => text[0].toUpperCase() + text.slice(1);
const daysInMonth = Array.from(
  { length: 12 },
  (_, i) =>
    new Intl.DateTimeFormat("en-AU", { month: "long", timeZone: "UTC" }).format(
      Date.UTC(year, i, 1),
    ),
);
const compass = [
  "N",
  "NNE",
  "NE",
  "ENE",
  "E",
  "ESE",
  "SE",
  "SSE",
  "S",
  "SSW",
  "SW",
  "WSW",
  "W",
  "WNW",
  "NW",
  "NNW",
];

async function getJson(path) {
  const result = await fetch(path);
  if (!result.ok) {
    throw new Error(`Planner data unavailable (${result.status})`);
  }
  return result.json();
}
async function getCompressed(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error("Night data unavailable");
  const bytes = new Uint8Array(await response.arrayBuffer());
  const body = new Blob([bytes]).stream();
  const stream = bytes[0] === 31 && bytes[1] === 139
    ? body.pipeThrough(new DecompressionStream("gzip"))
    : body;
  return new Response(stream).json();
}

let data, policy, windows, view, day = 0, moment, night, interval;
let mode = "alt",
  raster,
  annualBackground,
  nightBackground,
  annualBox,
  annualSelection,
  nightBox;
let requestVersion = 0,
  preferenceVersion = 0,
  frame = 0,
  printing = false,
  skyResource;
let dateText, timeText, momentText;
const monthCache = new Map();
const orientation = [];
const thumbnailOptions = {
  compact: true,
  milky: true,
  planets: true,
  magnitude: 5.5,
  deepMagnitude: 0,
};
const bodies = planets.map((id) => ({ id, name: id, kind: "body" }));

function month(key) {
  if (!monthCache.has(key)) {
    monthCache.set(
      key,
      getCompressed(`nights-${key}.json.gz`).catch((error) => {
        monthCache.delete(key);
        throw error;
      }),
    );
  }
  return monthCache.get(key);
}
function showStatus(message = "") {
  $("dataStatus").textContent = message;
  $("dataStatus").hidden = !message;
}
function wallMinute(entry, instant) {
  const local = localTime(instant, data.timezone),
    [h, m] = local.time.split(":").map(Number);
  const nextDay = local.date > entry.date ? 1440 : 0;
  return nextDay + h * 60 + m +
    ((instant % MINUTE + MINUTE) % MINUTE) / MINUTE - 960;
}
function instantAt(entry, minutes) {
  const offset = 960 + clamp(Math.round(minutes), 0, 960);
  const day = new Date(julianDate(entry.date) + (offset >= 1440 ? 86400000 : 0))
    .toISOString().slice(0, 10);
  const time = [Math.floor(offset / 60) % 24, offset % 60].map((n) =>
    String(n).padStart(2, "0")
  ).join(":");
  return localInstants(day, time, data.timezone)[0];
}
function clock(minute) {
  return String((16 + minute / 60) % 24).padStart(2, "0") + ":00";
}

function duration(minutes) {
  const value = Math.round(minutes);
  return value < 60 ? `${value}m` : `${Math.floor(value / 60)}h ${value % 60}m`;
}
function skyURL(instant) {
  const local = localTime(instant, data.timezone);
  const suffix = instant % MINUTE
    ? ":" + new Date(instant).toISOString().slice(17, 23)
    : "";
  const query = new URLSearchParams({
    date: local.date,
    time: local.time + suffix,
    offset: local.offset,
  });
  if (Number(local.date.slice(0, 4)) !== year) {
    query.set("edition", String(year));
  }
  return "../sky/index.html?" + query;
}
function writePlannerURL(method = "replaceState") {
  if (!night) return;
  const url = new URL(location.href);
  url.searchParams.set("date", data.nights[day].date);
  url.searchParams.set("at", new Date(moment).toISOString());
  if (url.href !== location.href) history[method](null, "", url);
}
function loadPlannerURL() {
  const query = new URLSearchParams(location.search);
  const index = data.nights.findIndex((entry) =>
    entry.date === query.get("date")
  );
  if (index >= 0) {
    const stamp = query.get("at");
    const time =
      stamp && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(stamp)
        ? Date.parse(stamp)
        : NaN;
    const instant =
      Number.isFinite(time) && new Date(time).toISOString() === stamp
        ? time
        : undefined;
    return selectDay(index, instant, false);
  }
  let initial = 0, best;
  windows.forEach((list, i) => {
    if (list[0] && (!best || compareWindows(list[0], best) < 0)) {
      best = list[0];
      initial = i;
    }
  });
  return selectDay(initial, undefined, false);
}
function syncZoom() {
  const fullYear = view.days === data.nights.length;
  $("zoomOut").disabled = $("zoomReset").disabled = fullYear;
  $("zoomIn").disabled = view.days <= 14;
  const first = data.nights[Math.floor(view.start)].date;
  const last = data
    .nights[
      Math.min(data.nights.length - 1, Math.ceil(view.start + view.days) - 1)
    ].date;
  $("zoomLabel").textContent = fullYear
    ? "Full year"
    : `${dateText(first)} – ${dateText(last)}`;
}
function setView(start, days) {
  view.days = clamp(Math.round(days), 14, data.nights.length);
  view.start = clamp(Math.round(start), 0, data.nights.length - view.days);
  annualBackground = null;
  syncZoom();
  schedule();
}
function zoom(factor, anchor = .5, wheel = false) {
  const span = clamp(Math.round(view.days * factor), 14, data.nights.length);
  if (span !== view.days) {
    const direction = span < view.days ? "in" : "out";
    if (wheel) globalThis.nabhastalaUsage?.wheel(direction);
    else globalThis.nabhastalaUsage?.record("view/zoom-" + direction);
  }
  setView(view.start + anchor * (view.days - span), span);
}
function updateMap() {
  raster = null;
  annualBackground = null;
  legends(
    $("heatLegend"),
    $("nightLegend"),
    mode,
    $("moonToggle").checked,
    $("transitToggle").checked,
  );
  schedule();
}

function makeOrientation() {
  for (let i = 0; i < 3; i++) {
    const anchor = document.createElement("a");
    const canvas = document.createElement("canvas");
    const label = document.createElement("span");
    label.className = "small";
    const date = document.createElement("time");
    const emphasized = document.createElement("strong");
    emphasized.append(date);
    canvas.setAttribute("aria-hidden", "true");
    anchor.append(canvas, emphasized, document.createElement("br"), label);
    $("orientation").append(anchor);
    orientation.push({ anchor, canvas, label, date, key: "" });
  }
}
function initSky() {
  Promise.all([
    getJson("../assets/data/sky-data.json"),
    getJson(new URL(`sky/orientation-${year}.json`, import.meta.url)),
    getJson(new URL("sky/stars.json", import.meta.url)),
    loadMilky(),
  ]).then(([ephemeris, rotation, catalogue]) => {
    if (!ephemeris.start) throw new Error("Sky charts unavailable");
    skyResource = {
      skyModel: createSky(ephemeris, rotation),
      stars: catalogue.stars.map(starObject),
      figureStars: [],
      deep: [],
      constellations: [],
      colourIndex: catalogue.colourIndex,
      objects: bodies,
      site,
    };
    schedule();
  }).catch(() => {
    $("skyTextureStatus").textContent =
      "Sky previews are unavailable. Open the full sky chart at the time shown.";
  });
}
function showOrientation() {
  const best = windows[day][0];
  const darkness = astronomicalDarkness(night, data.policy);
  const darkest = darkness.sort((a, b) => (b[1] - b[0]) - (a[1] - a[0]))[0];
  const bounds = best || darkest;
  for (const [i, card] of orientation.entries()) {
    card.anchor.hidden = !bounds;
    if (!bounds) continue;
    const labels = best
      ? [
        "Best observing time begins",
        "Selected time",
        "Best observing time ends",
      ]
      : [
        "Astronomical darkness begins",
        "Selected time",
        "Astronomical darkness ends",
      ];
    const instant = [bounds[0], moment, bounds[1]][i];
    card.anchor.href = skyURL(instant);
    card.label.textContent = labels[i];
    card.date.textContent = timeText.format(instant);
    card.date.dateTime = new Date(instant).toISOString();
    const width = Math.round(card.canvas.getBoundingClientRect().width);
    const key = [
      instant,
      width,
      printing,
      document.documentElement.dataset.theme ||
      matchMedia("(prefers-color-scheme: dark)").matches,
    ].join("/");
    card.canvas.hidden = !skyResource;
    if (width && skyResource && key !== card.key) {
      drawChart({
        ...skyResource,
        canvas: card.canvas,
        time: instant,
        printing,
        options: { ...thumbnailOptions, width },
      });
      card.key = key;
    }
  }
}
function range(from, to) {
  return `${timeText.format(from)}–${timeText.format(to)}`;
}
function updateNightDetails() {
  const suitable = windows[day], best = suitable[0];
  const darkness = astronomicalDarkness(night, data.policy);
  const holder = $("windows");
  holder.replaceChildren();
  $("windowHeading").textContent = best
    ? "Best observing time"
    : "Tonight’s conditions";
  function paragraph(text, cls = "night-summary") {
    const p = document.createElement("p");
    p.className = cls;
    p.textContent = text;
    holder.append(p);
  }
  $("nightSub").textContent = "Evening to following morning";
  if (best) {
    for (const [start, end, , maximum, grade] of suitable) {
      const group = document.createElement("div");
      const session = document.createElement("strong");
      const summary = document.createElement("span");
      session.className = "session";
      session.textContent = range(start, end);
      summary.className = "small";
      summary.textContent = `${
        duration((end - start) / MINUTE)
      } · highest altitude ${Math.round(maximum)}° · ${capitalize(grade)}`;
      group.append(session, summary);
      holder.append(group);
    }
  } else {
    paragraph(
      "No suitable Galactic Centre viewing window tonight.",
      "no-window",
    );
    if (darkness.length) {
      const peak = maximumWithin(night, darkness);
      paragraph(
        "Astronomical darkness · " +
          darkness.map(([start, end]) => range(start, end)).join(", "),
      );
      paragraph(
        "Highest Galactic Centre altitude during darkness · " +
          peak[1].toFixed(1) + "°",
      );
    } else {
      paragraph("Astronomical darkness is unavailable tonight.");
    }
  }
  $("skyTextureStatus").hidden = !best && !darkness.length;
}
function updateReadout() {
  const stamp = momentText.format(moment),
    alt = sample(night, moment, GC),
    az = sample(night, moment, GC_AZ);
  const moon = sample(night, moment, MOON);
  $("selectedTime").textContent = stamp;
  $("gcAlt").textContent = alt.toFixed(1) + "°";
  $("gcAz").textContent = az.toFixed(1) + "° " +
    compass[Math.round(az / 22.5) % 16];
  $("moonAlt").textContent = moon <= data.policy.moon_horizon
    ? "Below horizon"
    : moon.toFixed(1) + "°";
  $("illum").textContent = (100 * sample(night, moment, ILLUM)).toFixed(1) +
    "%";
  $("separation").textContent = sample(night, moment, SEP).toFixed(1) + "°";
  $("skyLink").href = skyURL(moment);
  $("time").setAttribute("aria-valuetext", stamp);
  $("annualRead").textContent = `${stamp} · Galactic Centre ${
    alt.toFixed(1)
  }° · Moon ${$("moonAlt").textContent.toLowerCase()}`;
}
function draw() {
  if (!data) return;
  if (!raster) {
    raster = buildHeatmap(
      data,
      mode,
      $("moonToggle").checked,
      policy,
      windows,
      wallMinute,
    );
  }
  const selected = data.nights[day];
  const result = paintAnnual(
    annualCanvas,
    data,
    raster,
    view,
    annualSelection?.day ?? day,
    annualSelection?.minute ?? wallMinute(selected, moment ?? selected.start),
    $("transitToggle").checked,
    clock,
    dateText,
    wallMinute,
    annualBackground,
  );
  annualBackground = result.background;
  annualBox = result.box;
  if (!night) return;
  const nightly = paintNight(
    nightCanvas,
    night,
    interval,
    windows[day],
    policy.useful_altitude,
    moment,
    (time) => timeText.format(time),
    nightBackground,
  );
  nightBackground = nightly.background;
  nightBox = nightly.box;
  updateReadout();
  showOrientation();
}
function schedule() {
  if (!frame) {
    frame = requestAnimationFrame(() => {
      frame = 0;
      draw();
    });
  }
}
function setMoment(instant) {
  if (!night) return;
  moment = clamp(instant, interval.start, interval.end);
  $("time").value = Math.round((moment - interval.start) / MINUTE);
  schedule();
}
function updateTable() {
  const bestByMonth = Array.from({ length: 12 }, () => []);
  data.nights.forEach((entry, i) => {
    for (const window of windows[i]) {
      bestByMonth[Number(entry.date.slice(5, 7)) - 1].push({ window, i });
    }
  });
  const table = $("months");
  table.replaceChildren();
  bestByMonth.forEach((choices, month) => {
    choices.sort((a, b) => compareWindows(a.window, b.window));
    const row = table.insertRow();
    row.insertCell().textContent = daysInMonth[month];
    if (!choices.length) {
      const cell = row.insertCell();
      cell.colSpan = 5;
      cell.textContent = "No suitable observing time";
      return;
    }
    const { window: [start, stop, , altitude, rating], i } = choices[0];
    const date = document.createElement("button");
    date.type = "button";
    date.className = "date-link";
    date.textContent = dateText(data.nights[i].date);
    date.addEventListener("click", () => selectDay(i));
    row.insertCell().append(date);
    row.insertCell().textContent = range(start, stop);
    row.insertCell().textContent = duration((stop - start) / MINUTE);
    row.insertCell().textContent = Math.round(altitude) + "°";
    const condition = row.insertCell();
    condition.className = "rating r" +
      ["limited", "fair", "good", "excellent"].indexOf(rating);
    condition.textContent = capitalize(rating);
  });
}
async function selectDay(index, selectedInstant, record = true) {
  const version = ++requestVersion;
  day = clamp(index, 0, data.nights.length - 1);
  const entry = data.nights[day];
  night = undefined;
  nightBox = null;
  moment = selectedInstant;
  nightBackground = null;
  $("date").value = entry.date;
  updatePlannerLinks(entry.date);
  $("prev").disabled = day === 0;
  $("next").disabled = day === data.nights.length - 1;
  $("nightTitle").textContent = dateText(entry.date, false, true);
  $("selectedNightLabel").textContent = "Selected night: " +
    $("nightTitle").textContent;
  $("nightSub").textContent = "Loading night data…";
  $("time").disabled = true;
  for (
    const id of [
      "selectedTime",
      "gcAlt",
      "gcAz",
      "moonAlt",
      "illum",
      "separation",
      "windows",
    ]
  ) $(id).textContent = "";
  $("skyLink").removeAttribute("href");
  for (const card of orientation) card.anchor.hidden = true;
  nightCanvas.getContext("2d").clearRect(
    0,
    0,
    nightCanvas.width,
    nightCanvas.height,
  );
  if (day < view.start || day >= view.start + view.days) {
    setView(day - view.days / 2, view.days);
  }
  schedule();
  try {
    const days = await month(entry.date.slice(0, 7));
    if (version !== requestVersion) return;
    if (!days[entry.date]) throw new Error("Missing observing date");
    night = days[entry.date];
    const dark = astronomicalDarkness(night, data.policy);
    const [start, end] = dark[0] || [entry.start, entry.end];
    const published = windows[day];
    interval = {
      start: Math.min(entry.start, start, ...published.map((a) => a[0])),
      end: Math.max(entry.end, end, ...published.map((a) => a[1])),
    };
    $("time").max = Math.ceil((interval.end - interval.start) / MINUTE);
    $("time").disabled = false;
    const recommendation = published[0]?.[2] ??
      maximumWithin(night, dark)?.[0] ?? (interval.start + interval.end) / 2;
    setMoment(
      selectedInstant >= interval.start && selectedInstant <= interval.end
        ? selectedInstant
        : recommendation,
    );
    if (record) writePlannerURL("pushState");
    updateNightDetails();
  } catch {
    if (version === requestVersion) {
      $("nightSub").textContent = "Night data unavailable for this date.";
      $("annualRead").textContent = "Night data unavailable for this date.";
    }
  }
}

const rules = {
  faint: "moon_below_or_faint",
  down: "moon_below_horizon",
  any: "any",
};
function preferenceInputs(value) {
  $("minAlt").value = value.useful_altitude;
  $("minDuration").value = value.minimum_dark_minutes;
  $("maxIllumination").value = value.maximum_illumination * 100;
  $("lunarRule").value = Object.keys(rules).find((key) =>
    rules[key] === value.lunar_policy
  );
  labelPreferences();
}
function labelPreferences() {
  $("altValue").textContent = $("minAlt").value + "°";
  $("durValue").textContent = $("minDuration").value + " min";
  $("illumValue").textContent = $("maxIllumination").value + "%";
  $("illuminationPreference").hidden = $("lunarRule").value !== "faint";
}
async function updatePreferences() {
  const version = ++preferenceVersion;
  labelPreferences();
  const revised = {
    ...data.policy,
    lunar_policy: rules[$("lunarRule").value],
    useful_altitude: Number($("minAlt").value),
    minimum_dark_minutes: Number($("minDuration").value),
    maximum_illumination: Number($("maxIllumination").value) / 100,
  };
  try {
    let results = data.nights.map((entry) => entry.windows);
    const customized = Object.keys(revised).some((key) =>
      revised[key] !== data.policy[key]
    );
    if (customized) {
      showStatus("Updating observing times…");
      const keys = [
        ...new Set(data.nights.map((entry) => entry.date.slice(0, 7))),
      ];
      const available = await Promise.all(keys.map(month));
      if (version !== preferenceVersion) return;
      results = [];
      for (const group of available) {
        if (version !== preferenceVersion) return;
        results.push(
          ...Object.values(group).map((night) =>
            observingWindows(night, revised)
          ),
        );
        await new Promise(requestAnimationFrame);
      }
    }
    policy = revised;
    windows = results;
    showStatus();
    updateMap();
    updateTable();
    await selectDay(day, moment, false);
  } catch {
    if (version === preferenceVersion) {
      preferenceInputs(policy);
      showStatus(
        "Couldn’t apply your preferences because this night’s data didn’t load.",
      );
    }
  }
}

function plotPoint(event, canvas, box) {
  const rect = canvas.getBoundingClientRect();
  return {
    x: clamp((event.clientX - rect.left - box.x) / box.pw, 0, .999999),
    y: clamp((event.clientY - rect.top - box.y) / box.ph, 0, 1),
  };
}
function plotPreview(id, canvas, label, x) {
  const note = $(id);
  note.hidden = !label;
  if (!label) return;
  note.textContent = label;
  const width = note.offsetWidth;
  note.style.left = clamp(x - width / 2, 0, canvas.clientWidth - width) + "px";
}

function wireControls() {
  let drag, scrub = false;
  const markerX = (index) =>
    annualBox.x + (index + .5 - view.start) / view.days * annualBox.pw;
  const annualPoint = (event) => {
    const { x, y } = plotPoint(event, annualCanvas, annualBox);
    return { day: Math.floor(view.start + x * view.days), minute: y * 960 };
  };
  const onMarker = (event) => {
    if (day < view.start || day >= view.start + view.days) return false;
    const rect = annualCanvas.getBoundingClientRect();
    const y = event.clientY - rect.top;
    return y >= annualBox.y && y <= annualBox.y + annualBox.ph &&
      Math.abs(event.clientX - rect.left - markerX(day)) <= 12;
  };
  const annualNote = (index) => plotPreview(
    "annualPreview", annualCanvas, dateText(data.nights[index].date, false, true),
    markerX(index),
  );
  const clearAnnualNote = () => {
    $("annualPreview").hidden = true;
    delete annualCanvas.dataset.marker;
  };
  const selectAnnual = ({ day: index, minute }) => {
    const instant = instantAt(data.nights[index], minute);
    showStatus(instant === undefined ? "That local time is skipped by daylight saving." : "");
    selectDay(index, instant);
  };
  annualCanvas.addEventListener("pointerdown", (event) => {
    if (!event.isPrimary || event.button !== 0 || !annualBox) return;
    drag = {
      id: event.pointerId,
      x: event.clientX,
      start: view.start,
      marker: onMarker(event),
      minute: wallMinute(data.nights[day], moment ?? data.nights[day].start),
      moved: false,
    };
    annualCanvas.setPointerCapture(event.pointerId);
    if (drag.marker) annualNote(day);
  });
  annualCanvas.addEventListener("pointermove", (event) => {
    if (!annualBox || !event.isPrimary) return;
    if (!drag) {
      const marker = onMarker(event);
      annualCanvas.toggleAttribute("data-marker", marker);
      if (marker) annualNote(day);
      else clearAnnualNote();
      return;
    }
    if (event.pointerId !== drag.id) return;
    const delta = event.clientX - drag.x;
    if (!drag.moved && Math.abs(delta) <= 4) return;
    drag.moved = true;
    if (drag.marker) {
      annualSelection = { day: annualPoint(event).day, minute: drag.minute };
      annualNote(annualSelection.day);
      schedule();
    } else if (view.days < data.nights.length) {
      setView(drag.start - delta * view.days / annualBox.pw, view.days);
    }
  });
  const endAnnualDrag = (event, commit) => {
    if (event.pointerId !== drag?.id) return;
    const selection = annualSelection;
    const click = !drag.moved && !drag.marker;
    if (commit && selection && selection.day !== day) globalThis.nabhastalaUsage?.record("night/marker");
    else if (commit && click) globalThis.nabhastalaUsage?.record("night/chart");
    else if (commit && view.start !== drag.start) globalThis.nabhastalaUsage?.record("view/pan");
    drag = annualSelection = null;
    clearAnnualNote();
    if (commit && selection && selection.day !== day) selectAnnual(selection);
    else if (commit && click) selectAnnual(annualPoint(event));
    else schedule();
  };
  annualCanvas.addEventListener("pointerup", (event) => endAnnualDrag(event, true));
  annualCanvas.addEventListener("pointerleave", () => {
    if (!drag) clearAnnualNote();
  });
  for (const name of ["pointercancel", "lostpointercapture"]) {
    annualCanvas.addEventListener(name, (event) => endAnnualDrag(event, false));
    nightCanvas.addEventListener(name, () => {
      scrub = false;
      $("nightPreview").hidden = true;
    });
  }
  annualCanvas.addEventListener("wheel", (event) => {
    if (!annualBox || (!event.ctrlKey && !event.metaKey)) return;
    event.preventDefault();
    zoom(
      event.deltaY > 0 ? 1.25 : .8,
      plotPoint(event, annualCanvas, annualBox).x, true,
    );
  }, { passive: false });
  annualCanvas.addEventListener("keydown", (event) => {
    const action = {
      ArrowLeft: () => selectDay(day - 1),
      ArrowRight: () => selectDay(day + 1),
      "+": () => zoom(.8),
      "-": () => zoom(1.25),
      Home: () => setView(0, data.nights.length),
    }[event.key];
    if (action) {
      event.preventDefault();
      if (event.key === "ArrowLeft" && day > 0) globalThis.nabhastalaUsage?.record("night/prev");
      if (event.key === "ArrowRight" && day < data.nights.length - 1) globalThis.nabhastalaUsage?.record("night/next");
      if (event.key === "Home" && view.days < data.nights.length) globalThis.nabhastalaUsage?.record("view/reset");
      action();
    }
  });
  const timeAtPointer = (event, changed = false) => {
    if (!nightBox || !night) return;
    const { x } = plotPoint(event, nightCanvas, nightBox);
    const instant = clamp(
      interval.start + Math.round(x * (interval.end - interval.start) / MINUTE) * MINUTE,
      interval.start,
      interval.end,
    );
    if (changed) setMoment(instant);
    plotPreview("nightPreview", nightCanvas, momentText.format(instant),
      nightBox.x + x * nightBox.pw);
  };
  nightCanvas.addEventListener("pointerdown", (event) => {
    if (!event.isPrimary || event.button !== 0 || !night) return;
    scrub = true;
    nightCanvas.setPointerCapture(event.pointerId);
    timeAtPointer(event, true);
  });
  nightCanvas.addEventListener("pointermove", (event) => {
    if (event.isPrimary) timeAtPointer(event, scrub);
  });
  nightCanvas.addEventListener("pointerleave", () => {
    if (!scrub) $("nightPreview").hidden = true;
  });
  nightCanvas.addEventListener("pointerup", (event) => {
    if (!scrub || !event.isPrimary) return;
    timeAtPointer(event, true);
    globalThis.nabhastalaUsage?.record("time/chart");
    writePlannerURL();
    $("nightPreview").hidden = true;
    scrub = false;
  });
  nightCanvas.addEventListener("keydown", (event) => {
    if (!night) return;
    const instant = {
      ArrowLeft: moment - MINUTE,
      ArrowRight: moment + MINUTE,
      Home: interval.start,
      End: interval.end,
    }[event.key];
    if (instant === undefined) return;
    event.preventDefault();
    if (instant !== moment) globalThis.nabhastalaUsage?.record("time/chart");
    setMoment(instant);
    writePlannerURL();
  });
  $("time").addEventListener("input", () =>
    setMoment(interval.start + Number($("time").value) * MINUTE));
  $("time").addEventListener("change", () => writePlannerURL());
  $("zoomIn").onclick = () => zoom(.8);
  $("zoomOut").onclick = () => zoom(1.25);
  $("zoomReset").onclick = () => setView(0, data.nights.length);
  $("date").addEventListener("change", () => {
    const selected = data.nights.findIndex((entry) =>
      entry.date === $("date").value
    );
    if (selected >= 0) selectDay(selected);
  });
  $("prev").onclick = () => selectDay(day - 1);
  $("next").onclick = () => selectDay(day + 1);
  for (const button of root.querySelectorAll("[data-mode]")) {
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    button.onclick = () => {
      mode = button.dataset.mode;
      for (const peer of root.querySelectorAll("[data-mode]")) {
        peer.classList.toggle("active", peer === button);
        peer.setAttribute("aria-pressed", String(peer === button));
      }
      updateMap();
    };
  }
  for (const id of ["moonToggle", "transitToggle"]) $(id).onchange = updateMap;
  for (const id of ["minAlt", "minDuration", "lunarRule", "maxIllumination"]) {
    $(id).oninput = labelPreferences;
    $(id).onchange = updatePreferences;
  }
  $("reset").onclick = () => {
    preferenceInputs(data.policy);
    updatePreferences();
  };
  $("print").onclick = () => globalThis.print();
  $("sourcesLink").onclick = (event) => {
    event.preventDefault();
    $("sources-disclaimers").showModal();
  };
  globalThis.addEventListener("popstate", loadPlannerURL);
  globalThis.addEventListener("beforeprint", () => {
    printing = true;
    draw();
  });
  globalThis.addEventListener("afterprint", () => {
    printing = false;
    schedule();
  });
  const resized = () => {
    annualBackground = nightBackground = null;
    schedule();
  };
  new ResizeObserver(resized).observe(root);
  new MutationObserver(resized).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener(
    "change",
    resized,
  );
}

try {
  showStatus("Loading annual observing data…");
  data = await getCompressed(root.dataset.source);
  const zone = data.timezone;
  policy = data.policy;
  windows = data.nights.map((entry) => entry.windows);
  view = { start: 0, days: data.nights.length };
  const dayMonth = new Intl.DateTimeFormat("en-AU", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
  const monthOnly = new Intl.DateTimeFormat("en-AU", {
    month: "short",
    timeZone: "UTC",
  });
  const dateLong = new Intl.DateTimeFormat("en-AU", {
    dateStyle: "long",
    timeZone: "UTC",
  });
  dateText = (date, month = false, long = false) =>
    (long ? dateLong : month ? monthOnly : dayMonth).format(julianDate(date));
  timeText = new Intl.DateTimeFormat("en-AU", {
    hour: "2-digit",
    hourCycle: "h23",
    minute: "2-digit",
    timeZone: zone,
  });
  momentText = new Intl.DateTimeFormat("en-AU", {
    dateStyle: "long",
    timeStyle: "short",
    hourCycle: "h23",
    timeZone: zone,
  });
  $("minAlt").min = 0;
  $("minAlt").max = Math.max(75, policy.useful_altitude);
  $("minAlt").step = 5;
  $("minDuration").min = 0;
  $("minDuration").max = Math.max(240, policy.minimum_dark_minutes);
  $("minDuration").step = 15;
  preferenceInputs(policy);
  $("gc-policy").textContent =
    `Sun ${Math.abs(policy.sun_altitude)}° or more below the horizon. Galactic Centre ${policy.useful_altitude}° or more above it. At least ${policy.minimum_dark_minutes} min of low-Moon darkness. Moon horizon ${policy.moon_horizon}°.`;
  makeOrientation();
  wireControls();
  syncZoom();
  updateMap();
  updateTable();
  initSky();
  showStatus();
  await loadPlannerURL();
} catch (error) {
  console.error(error);
  showStatus("Galactic Centre observing data is unavailable for this edition.");
}
