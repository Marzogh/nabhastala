import { readEditions, setOptions } from "./edition-nav.js";
import { createTodaySky } from "./today-sky.js";
import { getJson } from "./sky/resources.js";
import { localTime, watchVisibleMinutes } from "./sky/sky-time.js";

const $ = (id) => document.getElementById(id);
const { region: site, zone, root } = $("today").dataset;
const base = new URL(root + "edition-catalog.json", location.href);
const format = (options, timeZone = zone) =>
  new Intl.DateTimeFormat("en-AU", {
    ...options,
    timeZone,
  });
const longDate = format({
  weekday: "long",
  day: "numeric",
  month: "long",
  year: "numeric",
}, "UTC");
const nightRange = format(
  { day: "numeric", month: "long", year: "numeric" },
  "UTC",
);
const abbrev = format({ hour: "numeric", timeZoneName: "short" });
const months = format({ month: "short" }, "UTC");
const monthLong = format({ month: "long" }, "UTC");
const dayMs = 86_400_000;
const minute = 60_000;
const parseDate = (date) => new Date(date + "T00:00:00Z");
const shiftDate = (date, days) =>
  new Date(+parseDate(date) + days * dayMs).toISOString().slice(0, 10);
const yearOf = (date) => Number(date.slice(0, 4));
const text = (id, value) => $(id).textContent = value;
const planets = [
  "Mercury",
  "Venus",
  "Mars",
  "Jupiter",
  "Saturn",
  "Uranus",
  "Neptune",
];
const number = (value, digits, unit = "") =>
  Number.isFinite(value) ? value.toFixed(digits) + unit : "–";

function link(node, href, params) {
  if (!node) return;
  node.hidden = !href;
  if (!href) {
    node.removeAttribute("href");
    return;
  }
  const url = new URL(href, base);
  if (params) url.search = new URLSearchParams(params);
  node.href = url;
}

function wallLabel(time, night, repeated = false) {
  if (!Number.isFinite(time)) return "–";
  const local = localTime(time, zone);
  return local.time + (repeated ? ` (UTC${local.offset})` : "") +
    (night && night !== local.date ? " (+1)" : "");
}

const years = new Map();
const nightCache = new Map();
let mode = "now", evening, manualNight = false, night, chartTime, liveTime;
let nightRequest = 0, fullSky;
function editionAt(date) {
  return years.get(yearOf(date));
}

function nightFor(date) {
  const entry = editionAt(date);
  const month = date.slice(0, 7);
  if (!entry?.nights?.includes(month)) return Promise.resolve(null);
  if (!nightCache.has(month)) {
    nightCache.set(
      month,
      getJson(new URL(`data/today/${month}.json`, new URL(entry.annual, base)))
        .catch((reason) => {
          nightCache.delete(month);
          throw reason;
        }),
    );
    if (nightCache.size > 8) nightCache.delete(nightCache.keys().next().value);
  }
  return nightCache.get(month).then((table) => table[date] || null);
}

function drawClock(now) {
  const local = localTime(now, zone);
  const name =
    abbrev.formatToParts(now).find((part) => part.type === "timeZoneName")
      .value;
  text("todayDate", longDate.format(parseDate(local.date)));
  text("regionOffset", `· ${name} (UTC${local.offset})`);
  text("clock", local.time);
  text("zone", name);
}

function refreshLink() {
  link(
    $("expand"),
    mode === "now"
      ? fullSky.link(liveTime, undefined, true)
      : Number.isFinite(chartTime)
      ? fullSky.link(chartTime, undefined, false, yearOf(evening))
      : null,
  );
}

function drawSelectedTime() {
  const slider = $("slider");
  chartTime = mode === "now"
    ? liveTime
    : night
    ? Number(slider.value)
    : undefined;
  slider.disabled = !night;
  $("nightTime").hidden = mode === "now";
  $("modeNow").setAttribute("aria-pressed", String(mode === "now"));
  $("modeNight").setAttribute("aria-pressed", String(mode === "night"));
  text("sliderLabel", wallLabel(chartTime, evening, true));
  slider.setAttribute("aria-valuetext", $("sliderLabel").textContent);
  text("status", mode === "now" ? "" : wallLabel(chartTime, evening));
  refreshLink();
  fullSky.update(chartTime, mode === "night" ? yearOf(evening) : undefined);
}

function segment(track, plot, [start, end], colour, label) {
  if (!Number.isFinite(start) || !Number.isFinite(end)) return;
  const first = Math.max(plot[0], start);
  const last = Math.min(plot[1], end);
  if (first >= last) return;
  const span = document.createElement("span");
  span.className = "segment";
  span.style.left = `${100 * (first - plot[0]) / (plot[1] - plot[0])}%`;
  span.style.width = `${100 * (last - first) / (plot[1] - plot[0])}%`;
  span.style.background = colour;
  span.title = `${label}, ${wallLabel(start, evening)}–${
    wallLabel(end, evening)
  }`;
  track.append(span);
}

function drawTimeline() {
  const axis = $("nightAxis"),
    twilight = $("twilightTrack"),
    moon = $("moonTrack"),
    gc = $("gcTrack");
  [axis, twilight, moon, gc].forEach((node) => node.replaceChildren());
  $("nightTimeline").hidden = !night;
  if (!night) return;
  const { plot, dusk, dawn, dark, moonFree, gc: windows } = night;
  for (let i = 0; i <= 6; i++) {
    const elt = document.createElement("span");
    elt.textContent = wallLabel(plot[0] + (plot[1] - plot[0]) * i / 6);
    axis.append(elt);
  }
  const bands = [
    ["#847b6d", "Outside twilight"],
    ["#4b566c", "Nautical twilight"],
    ["#263b56", "Astronomical twilight"],
  ];
  const left = [plot[0], ...dusk], right = [...dawn, plot[1]];
  for (const [i, [colour, label]] of bands.entries()) {
    segment(twilight, plot, [left[i], left[i + 1]], colour, label);
    segment(twilight, plot, [right[2 - i], right[3 - i]], colour, label);
  }
  dark.forEach((w) =>
    segment(twilight, plot, w, "#0b1422", "Astronomical darkness")
  );
  moonFree?.forEach((w) =>
    segment(moon, plot, w, "#8caa80", "Moon-free darkness")
  );
  windows.forEach((w) => segment(gc, plot, w, "#bf875d", "Galactic Centre"));
  if (!windows.length) {
    const label = document.createElement("span");
    label.className = "inline-label";
    label.textContent = night.gcAvailable
      ? "No observing window"
      : "Unavailable";
    gc.append(label);
  }
  $("nightTimeline").setAttribute(
    "aria-label",
    [
      "Night observing timeline",
      ...[twilight, moon, gc].flatMap((node) =>
        [...node.children].map((elt) => elt.title).filter(Boolean)
      ),
    ].join(". "),
  );
}

function moonDiagram(fraction, index) {
  const diagram = $("moonDisc");
  diagram.replaceChildren();
  if (!Number.isFinite(fraction) || !Number.isFinite(index)) return;
  function svg(tag, attributes) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attributes)) {
      node.setAttribute(key, value);
    }
    diagram.append(node);
  }
  const waxing = index < 14.765;
  const phase = [
    "New Moon",
    "Waxing crescent",
    "First quarter",
    "Waxing gibbous",
    "Full Moon",
    "Waning gibbous",
    "Last quarter",
    "Waning crescent",
  ];
  const name = phase[Math.round(index / 29.53 * 8) % 8];
  svg("circle", { cx: 50, cy: 50, r: 44, fill: "#202a3a", stroke: "#677084" });
  if (fraction > 0.001) {
    const radius = Math.max(.001, Math.abs(fraction * 2 - 1) * 44);
    const side = waxing ? 1 : 0;
    svg("path", {
      d: `M50 6 A44 44 0 0 ${side} 50 94 A${radius} 44 0 0 ${
        fraction > .5 ? side : 1 - side
      } 50 6Z`,
      fill: "#e4d4ac",
    });
  }
  diagram.setAttribute("aria-label", `Schematic phase, ${name}`);
  return name;
}

function renderNight() {
  const entry = editionAt(evening);
  const [dusk, dawn] = night ? [night.dusk[2], night.dawn[2]] : [];
  const duration = night?.moonFree?.reduce((sum, [a, b]) => sum + b - a, 0);
  const minutes = Math.round((duration ?? 0) / minute);
  const rise = night?.moonEvents.find(([, rising]) => rising);
  const set = night?.moonEvents.find(([, rising]) => !rising);
  const moonEnd = night?.moonFree?.at(-1)?.[1];
  const pair = night?.phase || [];
  const phase = moonDiagram(...pair);
  text(
    "nightLabel",
    evening === localTime(liveTime, zone).date ? "Tonight" : "Observing night",
  );
  text(
    "nightDate",
    nightRange.formatRange(
      parseDate(evening),
      parseDate(shiftDate(evening, 1)),
    ),
  );
  text(
    "darkDuration",
    duration == null
      ? "Unavailable"
      : `${Math.floor(minutes / 60)}h ${
        String(minutes % 60).padStart(2, "0")
      }m`,
  );
  text(
    "darkDetail",
    duration == null
      ? "Moon-free darkness"
      : "of astronomical darkness with the Moon below the horizon",
  );
  text("dusk", wallLabel(dusk, evening));
  text("dawn", wallLabel(dawn, evening));
  text("lunarCrossingLabel", rise || !set ? "Moon rises" : "Moon sets");
  text("moonrise", wallLabel((rise || set)?.[0], evening));
  text("moonfree", wallLabel(moonEnd, evening));
  text("moonPhase", number(pair[0] == null ? null : pair[0] * 100, 0, "%"));
  text(
    "moonSet",
    [phase, set ? `Sets ${wallLabel(set[0], evening)}` : null].filter(Boolean)
      .join(" · "),
  );
  text(
    "moonNote",
    !night
      ? "Lunar data unavailable."
      : rise
      ? `Moon rises at ${wallLabel(rise[0], evening)}.`
      : set
      ? ""
      : "No moonrise or moonset during this observing night.",
  );
  const best = night?.gc.reduce(
    (chosen, w) => !chosen || (w[3] ?? -90) > (chosen[3] ?? -90) ? w : chosen,
    null,
  );
  text(
    "gcTitle",
    !night?.gcAvailable
      ? "Unavailable"
      : best
      ? "Observing window"
      : "No observing window",
  );
  text(
    "gcSummary",
    best
      ? `${wallLabel(best[0], evening)}–${wallLabel(best[1], evening)}`
      : night?.gcAvailable
      ? "No suitable Galactic Centre observing window."
      : "",
  );
  text(
    "gcNote",
    best
      ? `Maximum ${number(best[3], 1, "°")} at ${wallLabel(best[2], evening)}`
      : night?.gcAvailable
      ? "Explore other nights in the Galactic Centre planner."
      : "",
  );
  const start = dusk ?? night?.plot[0];
  link(
    $("nightSky"),
    Number.isFinite(start)
      ? fullSky.link(start, undefined, false, entry?.year)
      : null,
  );
  const whenMoon = rise?.[0] ?? set?.[0] ?? start;
  link(
    $("moonLink"),
    Number.isFinite(whenMoon)
      ? fullSky.link(whenMoon, "Moon", false, entry?.year)
      : null,
  );
  link($("monthNight"), entry?.months[evening.slice(5, 7)]);
  text(
    "monthNight",
    `${monthLong.format(parseDate(evening))} observing guide →`,
  );
  link($("gcLink"), entry?.galacticCentre, { date: evening });
  link($("planetPlanner"), entry?.planetary, { date: evening });
  const groups = [[], [], []];
  for (const name of planets) {
    const [, time, altitude, mag] = night?.planets.find((p) =>
      p[0] === name.toLowerCase()
    ) || [];
    const row = document.createElement("tr");
    const label = document.createElement("th");
    label.scope = "row";
    const object = document.createElement("span");
    const photo = document.createElement("img");
    photo.src = new URL(
      `sky/bodies/${name.toLowerCase()}.webp`,
      import.meta.url,
    );
    photo.alt = "";
    photo.loading = "lazy";
    object.className = "object";
    object.append(photo, name);
    label.append(object);
    row.append(label);
    for (
      const [heading, value] of [
        ["Best time", wallLabel(time, evening)],
        ["Altitude", number(altitude, 1, "°")],
        ["Magnitude", number(mag, 1)],
        ["Sky chart", "–"],
      ]
    ) {
      const td = row.insertCell();
      td.dataset.label = heading;
      td.textContent = value;
    }
    if (Number.isFinite(altitude)) {
      const bar = document.createElement("span");
      const fill = document.createElement("i");
      bar.className = "bar";
      bar.setAttribute("aria-hidden", "true");
      fill.style.width = `${Math.max(0, altitude) / 90 * 100}%`;
      bar.append(fill);
      const reading = document.createElement("span");
      reading.className = "altitude";
      reading.append(row.cells[2].textContent, bar);
      row.cells[2].replaceChildren(reading);
    }
    const href = Number.isFinite(time)
      ? fullSky.link(time, name, false, entry?.year)
      : null;
    if (href) {
      const anchor = document.createElement("a");
      anchor.textContent = "View →";
      anchor.href = href;
      anchor.setAttribute("aria-label", `View ${name} in the sky chart`);
      row.cells[4].replaceChildren(anchor);
    }
    const group = !Number.isFinite(time)
      ? 2
      : localTime(time, zone).time < "12:00" &&
          localTime(time, zone).time >= "03:00"
      ? 1
      : 0;
    groups[group].push({ row, time });
  }
  const table = $("planetRows");
  table.replaceChildren();
  for (
    const [i, caption] of [
      "Evening and overnight",
      "Before dawn · following morning",
      "No suitable time listed",
    ].entries()
  ) {
    if (!groups[i].length) continue;
    const section = table.insertRow();
    section.className = "group";
    const cell = section.insertCell();
    cell.colSpan = 5;
    cell.textContent = caption;
    groups[i].sort((a, b) => a.time - b.time).forEach(({ row }) =>
      table.append(row)
    );
  }
  drawTimeline();
}

async function chooseNight(date, explicit) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(+parseDate(date))) {
    return;
  }
  const request = ++nightRequest;
  evening = date;
  manualNight = explicit;
  $("nightInput").value = date;
  night = null;
  renderNight();
  if (mode === "night") drawSelectedTime();
  try {
    const summary = await nightFor(date);
    if (request !== nightRequest) return;
    night = summary;
  } catch {
    if (request !== nightRequest) return;
    night = null;
  }
  if (night) {
    const slider = $("slider");
    slider.min = night.plot[0];
    slider.max = night.plot[1];
    slider.step = 5 * minute;
    const nominal = night.dusk[2] ?? night.plot[0];
    slider.value = Number(slider.min) +
      Math.round((nominal - Number(slider.min)) / Number(slider.step)) *
        Number(slider.step);
  }
  renderNight();
  if (mode === "night") drawSelectedTime();
}

async function updateCurrentSky(time) {
  const local = localTime(time, zone);
  const day = local.date;
  const beforeNoon = local.time < "12:00";
  const [previous, today] = await Promise.all([
    beforeNoon ? nightFor(shiftDate(day, -1)).catch(() => null) : null,
    nightFor(day).catch(() => null),
  ]);
  if (time !== liveTime) return;
  const native = editionAt(day)?.sky;
  if (
    !native || time < Date.parse(native.start) ||
    time >= Date.parse(native.stop)
  ) {
    text("nowState", "Current sky unavailable");
    text("nowDetail", "");
    return;
  }
  const data = beforeNoon ? previous : today;
  const state = data?.dark.some(([a, b]) => time >= a && time < b)
    ? "Astronomical night"
    : null;
  const nextDawn = data?.dawn[2];
  const nextDusk = today?.dusk[2];
  const detail = nextDawn > time && state
    ? `Astronomical dawn at ${wallLabel(nextDawn)}.`
    : nextDusk > time
    ? `Astronomical dusk at ${wallLabel(nextDusk)}.`
    : "";
  const sky = await fullSky.currentConditions(time);
  if (time !== liveTime) return;
  text("nowState", state || sky?.condition || "Current sky unavailable");
  text(
    "nowDetail",
    [
      detail,
      sky
        ? `The Moon is ${sky.moon >= 0 ? "above" : "below"} the horizon.`
        : null,
    ]
      .filter(Boolean).join(" "),
  );
}

function archiveYear() {
  const entry = years.get(Number($("year").value));
  if (!entry) return;
  link($("annual"), entry.annual);
  link($("dataLibrary"), entry.data);
  $("months").replaceChildren(
    ...Object.entries(entry.months).sort(([a], [b]) => a.localeCompare(b)).map(
      ([month, path]) => {
        const anchor = document.createElement("a");
        link(anchor, path);
        anchor.textContent = months.format(parseDate(`2000-${month}-01`));
        anchor.dataset.month = month;
        return anchor;
      },
    ),
  );
  highlightMonth(localTime(Date.now(), zone).date);
}

function highlightMonth(date) {
  const year = String(yearOf(date));
  for (const anchor of $("months").children) {
    if ($("year").value === year && anchor.dataset.month === date.slice(5, 7)) {
      anchor.setAttribute("aria-current", "date");
    } else {
      anchor.removeAttribute("aria-current");
    }
  }
}

function tick(time) {
  liveTime = time;
  drawClock(time);
  const today = localTime(time, zone).date;
  highlightMonth(today);
  if (!manualNight && evening !== today) chooseNight(today, false);
  if (mode === "now") drawSelectedTime();
  updateCurrentSky(time).catch(() => {
    if (time === liveTime) text("nowState", "Current sky unavailable");
  });
  const current = editionAt(today);
  const closest = (key) =>
    (current?.[key] ? current : [...years.values()].find((e) => e[key]))?.[key];
  const sky = fullSky.link(time, "Moon", true);
  link(document.querySelector('[data-view-link="regional-sky"]'), sky);
  link($("toolSky"), sky);
  link($("toolGC"), closest("galacticCentre"));
  link($("toolPlanets"), closest("planetary"));
  link($("toolData"), closest("data"));
  link($("regionArt"), current?.annual || closest("annual"));
}

const sources = $("sources-disclaimers");
$("sourcesLink").addEventListener("click", (event) => {
  event.preventDefault();
  sources.showModal();
});
drawClock(Date.now());
try {
  for (
    const entry of (await readEditions(base)).filter((e) => e.site === site)
      .reverse()
  ) {
    years.set(entry.year, entry);
  }
  fullSky = createTodaySky({
    site,
    zone,
    base,
    editions: years,
    changed: refreshLink,
  });
  const defaultYear = yearOf(localTime(Date.now(), zone).date);
  setOptions(
    $("year"),
    [...years].map(([year]) => [year, year]),
    years.has(defaultYear) ? defaultYear : years.keys().next().value,
  );
  $("year").addEventListener("change", archiveYear);
  archiveYear();
  $("prev").addEventListener(
    "click",
    () => chooseNight(shiftDate(evening, -1), true),
  );
  $("next").addEventListener(
    "click",
    () => chooseNight(shiftDate(evening, 1), true),
  );
  $("nightInput").addEventListener(
    "change",
    () => chooseNight($("nightInput").value, true),
  );
  $("resetNight").addEventListener(
    "click",
    () => chooseNight(localTime(liveTime, zone).date, false),
  );
  $("modeNow").addEventListener("click", () => {
    mode = "now";
    tick(Date.now());
  });
  $("modeNight").addEventListener("click", () => {
    mode = "night";
    drawSelectedTime();
  });
  $("slider").addEventListener("input", drawSelectedTime);
  watchVisibleMinutes(tick);
} catch {
  text("status", "Could not load the edition catalogue.");
}
