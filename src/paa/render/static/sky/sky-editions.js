import { minute, nextFixedObjectEvents } from "./astronomy.js";
import {
  drawChart,
  loadMilky,
  planetColors,
  skyCondition,
} from "./sky-canvas.js?v=instrument-v2";
import { createChartView } from "./sky-view.js";
import {
  clearPlanetPortrait,
  listMediaCredits,
  showObjectMedia,
} from "./sky-media.js";
import { readEditions, setOptions } from "../edition-nav.js";
import { createDatePicker } from "./sky-date.js?v=mobile-observing";
import { createChartControls } from "./sky-controls.js";
import { localInstants, localTime, watchVisibleMinutes } from "./sky-time.js";

import {
  bodies,
  direction,
  getJson,
  getSkyResources,
  loadSkyEdition,
  searchCatalogue,
} from "./resources.js";
import { observingDate } from "../planetary/data.js";

const $ = (id) => document.getElementById(id);
const instrument = $("sky-instrument");
const siteInput = $("site");
const sites = new Map(Array.from(siteInput.options, (option) => [option.value, {
  name: option.textContent,
  shortName: option.dataset.shortName,
  zone: option.dataset.timezone,
  slug: option.dataset.slug,
}]));
const catalogueURL = new URL(instrument.dataset.editionCatalog, location.href);
const homeYear = Number(instrument.dataset.year);
const homeSite = instrument.dataset.site;
const publicPaths = new URL("../", location.href).pathname.split("/").at(-3) ===
  sites.get(homeSite).slug;
const toggles = [
  "lines",
  "planets",
  "names",
  "ecliptic",
  "stars",
  "equator",
  "deep",
  "grid",
  "milky",
];
const missing = "—";
const editions = new Map();
const editionRoutes = new Map();
const planetaryEditions = new Set();
let datePicker,
  stars,
  figureStars,
  deep,
  constellations,
  chartColours,
  colourIndex,
  media,
  catalogue;
let site = homeSite, instant = Date.now(), live = true, selected = "Neptune";
let active,
  targetEdition,
  unavailable = false,
  loadVersion = 0,
  frame = 0,
  printing = false,
  hits = [];
let boundaryYear;
let playback, noticeTimer, recording = false, fixedEvents, searchIndex = -1;

function nameLocations() {
  for (const option of siteInput.options) {
    const optionSite = sites.get(option.value);
    option.textContent = optionSite.shortName;
  }
}

const controls = createChartControls({
  chooseDate: (date) => manualInput(date),
});
const chartView = createChartView($("sky"), schedule);

function format(time, short = false) {
  return new Intl.DateTimeFormat("en-AU", {
    timeZone: sites.get(site).zone,
    day: "numeric",
    month: short ? "short" : "long",
    ...(!short && { year: "numeric" }),
    hour: "numeric",
    minute: "2-digit",
  }).format(time);
}

function editionPath(id, year) {
  const directory = publicPaths ? sites.get(id).slug : id;
  return new URL(`../../../${directory}/${year}/`, location.href);
}

function getEdition(id, year) {
  const key = `${id}/${year}`;
  if (!editions.has(key)) {
    editions.set(
      key,
      loadSkyEdition(editionPath(id, year), year, sites.get(id).zone)
        .then((edition) => ({ ...edition, key }))
        .catch((error) => {
          editions.delete(key);
          throw error;
        }),
    );
  }
  return editions.get(key);
}

function toast(message) {
  $("toast").textContent = message;
  $("toast").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => {
    $("toast").hidden = true;
  }, 4500);
}

function showOffset(choices) {
  const picker = $("offset");
  picker.replaceChildren();
  for (const choice of choices) {
    const offset = localTime(choice, sites.get(site).zone).offset;
    picker.add(
      new Option(
        "UTC" + offset,
        String(choice),
        false,
        Math.abs(choice - instant) < minute,
      ),
    );
  }
  $("offsetField").hidden = choices.length < 2;
}

function updateClock(syncInputs = true) {
  const { name, shortName, zone } = sites.get(site);
  const local = localTime(instant, zone);
  const timezone = new Intl.DateTimeFormat("en-AU", {
    timeZone: zone,
    timeZoneName: "short",
  }).formatToParts(instant).find((part) => part.type === "timeZoneName").value;
  if (syncInputs) {
    datePicker.show(site, local.date, isBoundaryInstant(instant));
    $("time").value = local.time;
    $("time").setCustomValidity("");
    showOffset(localInstants(local.date, local.time, zone));
  }
  $("printStatus").textContent = `${name} · ${format(instant)} ${timezone}`;
  const mode = live ? "Live · " : "";
  $("status").textContent = mode + format(instant) + " " + timezone;
  const canUseNow = datePicker.supports(site, Date.now());
  $("now").disabled = !canUseNow;
  controls.clock({
    location: shortName,
    localDate: local.date,
    localClock: local.time,
    timezone,
    live,
    limits: datePicker.limits(site),
  });
  $("now").setAttribute("aria-pressed", String(live));
  return local;
}

function updateSite() {
  const locations = [...sites].filter(([id]) => datePicker.hasSite(id));
  setOptions(siteInput, locations.map(([id, entry]) => [id, entry.name]), site);
  siteInput.disabled = locations.length < 2;
  nameLocations();
  const location = sites.get(site);
  $("footerSite").textContent = location.name;
  const back = $("backLink");
  back.textContent = `‹ ${location.shortName} Today`;
  back.href = new URL("../index.html", editionPath(site, homeYear));
}

function updateLinks(year, date) {
  const path = editionPath(site, year);
  const entry = editionRoutes.get(`${site}/${year}`);
  if (!entry) return;
  const annual = new URL(entry.annual, catalogueURL);
  const month = Number(date.slice(0, 4)) === year
    ? entry.months[date.slice(5, 7)]
    : null;
  const night = observingDate(instant, sites.get(site).zone);
  const observingEdition = editionRoutes.get(`${site}/${night.slice(0, 4)}`);
  const today = new URL(
    entry.today || "../index.html",
    entry.today ? catalogueURL : path,
  );
  $("backLink").href = today;
  for (
    const [view, target] of Object.entries({
      annual,
      months: month ? new URL(month, catalogueURL) : new URL("#months", annual),
      sky: entry.sky?.url,
      data: entry.data,
      today,
      galacticCentre: observingEdition?.galacticCentre,
      planetary: observingEdition?.planetary,
    })
  ) {
    let anchor = document.querySelector(`.site-nav [data-view-link="${view}"]`);
    if (!anchor && target && ["galacticCentre", "planetary"].includes(view)) {
      anchor = document.createElement("a");
      anchor.dataset.viewLink = view;
      anchor.textContent = view === "planetary" ? "Planets" : "Galactic Centre";
      document.querySelector("[data-theme-toggle]").before(anchor);
    }
    if (!anchor) continue;
    anchor.hidden = !target;
    if (!target) {
      anchor.removeAttribute("href");
      continue;
    }
    const url = new URL(target, catalogueURL);
    if (["galacticCentre", "planetary"].includes(view)) {
      url.searchParams.set("date", night);
    }
    anchor.href = url;
  }
  document.querySelectorAll(".static-sky-fallback li a").forEach((link, i) => {
    link.href = new URL(
      `charts/sky/month-${String(i + 1).padStart(2, "0")}.svg`,
      path,
    );
  });
  $("footerYear").textContent = year;
}

function stateParams(fixed = !live) {
  const query = new URLSearchParams();
  if (site !== homeSite) query.set("site", site);
  if (
    !fixed &&
    Number(localTime(instant, sites.get(site).zone).date.slice(0, 4)) !==
      homeYear
  ) {
    query.set("now", "1");
  }
  if (fixed) {
    const { date, time, offset } = localTime(instant, sites.get(site).zone);
    query.set("date", date);
    const seconds = new Date(instant).toISOString().slice(17, 23);
    query.set("time", instant % minute ? `${time}:${seconds}` : time);
    query.set("offset", offset);
    if (isBoundaryInstant(instant)) query.set("edition", String(boundaryYear));
  }
  if (selected !== "Neptune") query.set("object", selected);
  for (const id of ["mag", "dsoMag", "step"]) {
    if ($(id).value !== $(id).dataset.default) query.set(id, $(id).value);
  }
  for (const id of toggles) {
    if ($(id).checked !== $(id).defaultChecked) {
      query.set(id, $(id).checked ? "1" : "0");
    }
  }
  return query;
}

function writeURL(method = "replaceState") {
  if (!recording) return;
  const next = new URL(location.href);
  next.search = stateParams().toString();
  if (next.href !== location.href) history[method](null, "", next);
}

function showUnavailable() {
  lastReadout = undefined;
  stopPlayback();
  controls.unavailable();
  $("status").textContent += ". Sky data unavailable for this date.";
  $("skyState").textContent = "Sky data unavailable";
  for (const id of ["alt", "az", "vis", "rise", "transit", "set"]) {
    $(id).textContent = missing;
  }
  $("bodyList").replaceChildren();
  const canvas = $("sky");
  canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
  hits = [];
}

function isBoundaryInstant(time) {
  if (live || !boundaryYear || !Number.isFinite(time)) return false;
  const { date, time: wallTime } = localTime(time, sites.get(site).zone);
  const previous = datePicker.range(site, boundaryYear);
  return Boolean(
    previous && date === `${boundaryYear + 1}-01-01` &&
      wallTime < "12:00" && time >= previous.stop &&
      time < previous.paddingStop,
  );
}

async function setTime(time, historyMethod, action) {
  const boundary = isBoundaryInstant(time);
  if (!boundary && !datePicker.supports(site, time)) {
    live = false;
    stopPlayback();
    updateClock();
    toast("End of available sky data.");
    return;
  }
  instant = time;
  const date = updateClock().date;
  const year = Number(date.slice(0, 4));
  if (action === "date") globalThis.nabhastalaUsage?.record("date/" + year);
  globalThis.nabhastalaUsage?.sky(sites.get(site).slug, year, action === "switch");
  const key = `${site}/${year}/${boundary}`;
  writeURL(historyMethod);
  if (targetEdition === key) {
    if (active) {
      updateLinks(active.year, date);
      loadEvents(active);
      schedule();
    } else if (unavailable) {
      showUnavailable();
    }
    return;
  }
  targetEdition = key;
  unavailable = false;
  const version = ++loadVersion;
  active = null;
  clearPlanetPortrait();
  hits = [];
  $("sky").getContext("2d").clearRect(0, 0, $("sky").width, $("sky").height);
  $("skyState").textContent = "Loading sky data…";
  try {
    const edition = await getEdition(site, boundary ? boundaryYear : year);
    if (version !== loadVersion) return;
    active = edition;
    updateLinks(edition.year, localTime(instant, sites.get(site).zone).date);
    loadEvents(edition);
    schedule();
  } catch {
    if (version === loadVersion) {
      unavailable = true;
      showUnavailable();
    }
  }
}

function loadEvents(edition) {
  if (!edition.eventRequest) {
    edition.eventRequest = getJson(
      new URL("assets/data/sky-events.json", edition.path),
    )
      .then((events) => {
        edition.events = events;
        schedule();
      })
      .catch(() => {});
  }
  if (
    edition.localStop - instant < 48 * 60 * minute &&
    !edition.nextEventRequest &&
    datePicker.range(site, edition.year + 1)
  ) {
    const next = editionPath(site, edition.year + 1);
    edition.nextEventRequest = getJson(
      new URL("assets/data/sky-events.json", next),
    )
      .then((events) => {
        edition.nextEvents = events;
        schedule();
      })
      .catch(() => {});
  }
}

function eventTimes(object) {
  if (!active.events) return {};
  const data = active.events.objects[object.id] ||
    active.events.objects[object.id.toLowerCase()];
  if (data) {
    const lookup = (...types) => {
      for (const series of [active.events, active.nextEvents].filter(Boolean)) {
        const origin = Date.UTC(series.year, 0, 1);
        const codes = types.map((type) => series.event_types[type]);
        const target = series.objects[object.id] ||
          series.objects[object.id.toLowerCase()];
        const event = target?.events.find((row) =>
          codes.includes(row[0]) && origin + row[1] * minute >= instant
        );
        if (event) {
          return { time: origin + event[1] * minute, altitude: event[3] };
        }
      }
      return null;
    };
    return {
      rise: lookup("rise", "sunrise"),
      transit: lookup("upper_transit"),
      set: lookup("set", "sunset"),
      state: data.state === "circumpolar"
        ? "Circumpolar"
        : data.state === "never_rises"
        ? "Never rises"
        : "",
    };
  }
  if (object.kind === "body") return {};
  if (
    fixedEvents?.key === active.key && fixedEvents.object === object &&
    fixedEvents.from <= instant && instant < fixedEvents.until
  ) return fixedEvents.result;
  const result = nextFixedObjectEvents(active.model, object, instant);
  const next = ["rise", "transit", "set"].map((key) =>
    result[key]?.time ?? Infinity
  );
  fixedEvents = {
    key: active.key,
    object,
    from: instant,
    until: Math.min(instant + 30 * minute, ...next),
    result,
  };
  return result;
}

function renderReadout(sun) {
  const object = catalogue.get(selected);
  const position = active.model.position(object, instant);
  const events = eventTimes(object);
  $("objName").textContent = object.name;
  const selectionTime = instant,
    selectionSite = site,
    selectionObject = object.id;
  let context;
  if (["Jupiter", "Saturn"].includes(object.id)) {
    const zone = sites.get(site).zone;
    const year = Number(observingDate(instant, zone).slice(0, 4));
    if (planetaryEditions.has(`${site}/${year}`)) {
      context = {
        instant,
        edition: {
          site,
          year,
          zone,
          path: year === active.year ? active.path : editionPath(site, year),
        },
        isCurrent: () =>
          instant === selectionTime && site === selectionSite &&
          selected === selectionObject,
      };
    }
  }
  showObjectMedia(object, media, colourIndex, context);
  $("objType").textContent = [
    object.type,
    object.name !== object.id && object.kind !== "body" ? object.id : null,
    object.alias,
    Number.isFinite(position.mag)
      ? "Magnitude " + position.mag.toFixed(1)
      : null,
  ].filter(Boolean).join(" · ");
  $("alt").textContent = position.alt.toFixed(1) + "°";
  $("az").textContent = position.az.toFixed(1) + "° " + direction(position.az);
  $("vis").textContent = events.state ||
    (position.alt >= 0 ? "Above horizon" : "Below horizon");
  for (const kind of ["rise", "transit", "set"]) {
    const event = events[kind];
    $(kind).textContent = event
      ? format(event.time, true) +
        (kind === "transit" ? " · " + event.altitude.toFixed(1) + "°" : "")
      : missing;
  }
  const visible = bodies.map(
    (body) => [body, active.model.position(body, instant)],
  )
    .filter(([, p]) => p.alt >= 0).sort((a, b) => b[1].alt - a[1].alt);
  const list = $("bodyList");
  const focused = document.activeElement?.dataset.body;
  list.replaceChildren();
  if (!visible.length) {
    list.textContent = "No solar system objects above the horizon.";
  }
  for (const [body, p] of visible) {
    const button = document.createElement("button");
    const name = document.createElement("span");
    const dot = document.createElement("i");
    const detail = document.createElement("span");
    button.type = "button";
    button.className = "body-row" + (body.id === selected ? " active" : "");
    button.setAttribute("aria-pressed", String(body.id === selected));
    button.dataset.body = body.id;
    dot.className = "dot";
    dot.style.setProperty("--planet", planetColors[body.id]);
    name.append(dot, body.name);
    detail.textContent = p.alt.toFixed(0) + "° high, " + direction(p.az);
    button.append(name, detail);
    button.addEventListener("click", () => select(body, "list"));
    list.append(button);
    if (body.id === focused) button.focus({ preventScroll: true });
  }
  $("skyState").textContent = skyCondition(sun);
  controls.object({
    id: object.id,
    name: object.name,
    type: Number.isFinite(position.mag) ? `${object.type} · Magnitude ${position.mag.toFixed(1)}` : object.type,
    visibility: $("vis").textContent,
    photo: media[object.id]?.local,
  });
}

let lastReadout;

function draw() {
  if (!active || !catalogue) return;
  const { hits: markers, sun } = drawChart({
    canvas: $("sky"),
    options: {
      compact: true,
      ...Object.fromEntries(toggles.map((id) => [id, $(id).checked])),
      magnitude: Number($("mag").value),
      deepMagnitude: Number($("dsoMag").value),
    },
    skyModel: active.model,
    site,
    time: instant,
    objects: bodies,
    stars,
    deep,
    constellations,
    figureStars,
    selected,
    printing,
    colourIndex: chartColours,
    view: chartView.transform(),
  });
  hits = markers;
  const changed = lastReadout?.active !== active || lastReadout.instant !== instant ||
    lastReadout.selected !== selected || lastReadout.events !== active.events ||
    lastReadout.nextEvents !== active.nextEvents;
  if (changed) {
    renderReadout(sun);
    lastReadout = { active, instant, selected, events: active.events, nextEvents: active.nextEvents };
  }
}

function schedule() {
  if (!frame) {
    frame = requestAnimationFrame(() => {
      frame = 0;
      draw();
    });
  }
}

function select(object, source = "search") {
  globalThis.nabhastalaUsage?.object(source, object);
  selected = object.id;
  $("search").value = object.name;
  if (object.kind === "deep") $("deep").checked = true;
  closeSearch();
  controls.select();
  writeURL();
  schedule();
}

function closeSearch() {
  $("results").hidden = true;
  $("search").setAttribute("aria-expanded", "false");
  $("search").removeAttribute("aria-activedescendant");
  searchIndex = -1;
}

function search() {
  return catalogue ? searchCatalogue(catalogue, $("search").value) : [];
}

function showSearch() {
  const matches = search();
  const list = $("results");
  list.replaceChildren();
  searchIndex = -1;
  $("search").removeAttribute("aria-activedescendant");
  for (const [i, object] of matches.entries()) {
    const button = document.createElement("button");
    button.id = "sky-result-" + i;
    button.type = "button";
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", "false");
    button.tabIndex = -1;
    button.textContent = object.name +
      (object.name !== object.id && object.kind !== "body"
        ? " · " + object.id
        : "");
    button.addEventListener("click", () => select(object));
    list.append(button);
  }
  list.hidden = !matches.length;
  $("search").setAttribute("aria-expanded", String(!list.hidden));
}

function stopPlayback() {
  clearInterval(playback);
  playback = null;
  $("play").setAttribute("aria-pressed", "false");
  $("play").setAttribute("aria-label", "Play animation");
}

function step(direction, method) {
  live = false;
  setTime(instant + direction * Number($("step").value) * minute, method);
}

function resumeLive() {
  stopPlayback();
  live = true;
  boundaryYear = undefined;
  setTime(Date.now(), "pushState");
}

function manualInput(date = datePicker.value(), action = "date") {
  const zone = sites.get(site).zone;
  const choices = localInstants(date, $("time").value, zone);
  stopPlayback();
  live = false;
  if (!choices.length) {
    const invalid =
      "Choose a valid local date and time. This time may be skipped by daylight saving.";
    $("time").setCustomValidity(invalid);
    $("time").reportValidity();
    updateClock(false);
    toast(invalid);
    writeURL("pushState");
    return;
  }
  $("time").setCustomValidity("");
  const oldOffset = localTime(instant, zone).offset;
  const next =
    choices.find((value) => localTime(value, zone).offset === oldOffset) ??
      choices[0];
  if (action === "clock") globalThis.nabhastalaUsage?.record("time/clock");
  setTime(next, "pushState", action);
}

function loadURL() {
  const query = new URLSearchParams(location.search);
  site = datePicker.hasSite(query.get("site")) ? query.get("site") : homeSite;
  if (!datePicker.hasSite(site)) {
    throw new Error("No sky data for this location");
  }
  selected = catalogue.has(query.get("object"))
    ? query.get("object")
    : "Neptune";
  $("search").value = catalogue.get(selected).name;
  for (const id of ["mag", "dsoMag", "step"]) {
    const input = $(id);
    input.value = query.get(id) || input.dataset.default;
    if (!input.value) input.value = input.dataset.default;
  }
  for (const id of toggles) {
    $(id).checked = ["0", "1"].includes(query.get(id))
      ? query.get(id) === "1"
      : $(id).defaultChecked;
  }
  const { zone } = sites.get(site);
  const choices = localInstants(
    query.get("date") || "",
    query.get("time") || "",
    zone,
  );
  const offset = query.get("offset");
  const requested = offset === null
    ? choices[0]
    : choices.find((choice) => localTime(choice, zone).offset === offset);
  const now = Date.now();
  const explicit = query.has("date") || query.has("time") ||
    query.has("offset");
  live = !explicit && (query.has("now") ||
    Number(localTime(now, zone).date.slice(0, 4)) === homeYear) &&
    datePicker.supports(site, now);
  boundaryYear = explicit && /^\d{4}$/.test(query.get("edition") || "")
    ? Number(query.get("edition"))
    : undefined;
  const available = datePicker.supports(site, requested) ||
    isBoundaryInstant(requested);
  if (explicit && !available) {
    toast(
      "That date or time is unavailable. Showing the nearest time in this edition.",
    );
  }
  updateSite();
  updateMagnitudeLabels();
  stopPlayback();
  setTime(
    live
      ? now
      : available
      ? requested
      : datePicker.closest(site, homeYear, requested ?? now),
  );
}

function updateMagnitudeLabels() {
  $("magValue").textContent = (+$("mag").value).toFixed(1);
  $("dsoMagValue").textContent = (+$("dsoMag").value).toFixed(1);
}

function wireControls() {
  for (const id of ["mag", "dsoMag", "step"]) {
    $(id).dataset.default = $(id).value;
  }
  for (const id of [...toggles, "mag", "dsoMag", "step"]) {
    $(id).addEventListener("input", () => {
      updateMagnitudeLabels();
      writeURL();
      schedule();
    });
  }
  siteInput.addEventListener("change", () => {
    stopPlayback();
    site = siteInput.value;
    updateSite();
    const desired = live ? Date.now() : instant;
    const year = Number(
      localTime(desired, sites.get(site).zone).date.slice(0, 4),
    );
    live = live && datePicker.supports(site, desired);
    setTime(datePicker.closest(site, year, desired), "pushState", "switch");
  });
  datePicker.onChange(() => {
    const { zone } = sites.get(site);
    const possible = localInstants(datePicker.value(), $("time").value, zone);
    if (
      possible.length &&
      !possible.some((time) => datePicker.supports(site, time))
    ) {
      live = false;
      stopPlayback();
      setTime(
        datePicker.closest(
          site,
          Number(datePicker.value().slice(0, 4)),
          possible[0],
        ),
        "pushState", "date",
      );
    } else {
      manualInput();
    }
  });
  $("time").addEventListener("change", () => manualInput(undefined, "clock"));
  $("offset").addEventListener("change", () => {
    live = false;
    globalThis.nabhastalaUsage?.record("time/offset");
    setTime(Number($("offset").value), "pushState");
  });
  $("now").addEventListener("click", resumeLive);
  $("prev").addEventListener("click", () => {
    stopPlayback();
    step(-1, "pushState");
  });
  $("next").addEventListener("click", () => {
    stopPlayback();
    step(1, "pushState");
  });
  $("play").addEventListener("click", () => {
    if (playback) {
      stopPlayback();
      return;
    }
    live = false;
    updateClock();
    writeURL("pushState");
    playback = setInterval(() => step(1), 500);
    $("play").setAttribute("aria-pressed", "true");
    $("play").setAttribute("aria-label", "Pause animation");
  });
  $("search").addEventListener("input", showSearch);
  $("search").addEventListener("keydown", (event) => {
    const options = Array.from($("results").children);
    if (event.key === "Escape") closeSearch();
    if (event.key === "Enter") {
      event.preventDefault();
      const result = search()[Math.max(0, searchIndex)];
      if (result) select(result);
      else globalThis.nabhastalaUsage?.record("search/no-match");
    }
    if (["ArrowDown", "ArrowUp"].includes(event.key) && options.length) {
      event.preventDefault();
      searchIndex =
        (searchIndex + (event.key === "ArrowDown" ? 1 : -1) + options.length) %
        options.length;
      options.forEach((option, i) =>
        option.setAttribute("aria-selected", String(i === searchIndex))
      );
      $("search").setAttribute(
        "aria-activedescendant",
        options[searchIndex].id,
      );
      options[searchIndex].scrollIntoView({ block: "nearest" });
    }
  });
  $("find").addEventListener("click", () => {
    const result = search()[0];
    if (result) select(result);
    else {
      globalThis.nabhastalaUsage?.record("search/no-match");
      toast("No matching objects.");
    }
  });
  document.addEventListener("click", (event) => {
    if (!event.target.closest(".searchfield")) closeSearch();
  });
  $("sky").addEventListener("click", (event) => {
    const point = chartView.hitPoint(event);
    if (!point) return;
    const { x, y, tolerance } = point;
    const target =
      hits.map((hit) => ({ hit, distance: Math.hypot(x - hit.x, y - hit.y) }))
        .filter(({ distance, hit }) => distance < Math.max(tolerance, hit.r + 5 / chartView.transform().scale))
        .sort((a, b) => a.distance - b.distance)[0];
    if (target) select(target.hit.o, "chart");
  });
  $("full").addEventListener("click", async () => {
    if (controls.fullscreen()) return;
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await $("instrument").requestFullscreen();
    } catch {
      controls.expand();
    }
  });
  document.addEventListener("fullscreenchange", () => {
    controls.updateFullscreen();
    schedule();
  });
  $("share").addEventListener("click", async () => {
    const url = new URL(location.href);
    url.search = stateParams(true).toString();
    try {
      await navigator.clipboard.writeText(url.href);
      globalThis.nabhastalaUsage?.record("share/copied");
      toast("Chart link copied.");
    } catch {
      $("shareLink").value = url.href;
      globalThis.nabhastalaUsage?.record("share/manual-dialog");
      $("shareDialog").showModal();
      $("shareLink").select();
    }
  });
  $("print").addEventListener("click", () => {
    stopPlayback();
    globalThis.print();
  });
  globalThis.addEventListener("beforeprint", () => {
    printing = true;
    draw();
  });
  globalThis.addEventListener("afterprint", () => {
    printing = false;
    schedule();
  });
  $("sourcesLink").addEventListener("click", (event) => {
    event.preventDefault();
    $("sources-disclaimers").showModal();
  });
  const themeChanged = schedule;
  new MutationObserver(themeChanged).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener(
    "change",
    themeChanged,
  );
  new ResizeObserver(schedule).observe($("sky").parentElement);
  globalThis.addEventListener("popstate", loadURL);
  watchVisibleMinutes((now) => {
    if (live && Math.floor(now / minute) !== Math.floor(instant / minute)) {
      setTime(now);
    }
  });
}

try {
  const [resources, availableEditions] = await Promise.all([
    getSkyResources(),
    readEditions(catalogueURL),
  ]);
  for (const entry of availableEditions) {
    editionRoutes.set(`${entry.site}/${entry.year}`, entry);
    if (entry.planetary) planetaryEditions.add(`${entry.site}/${entry.year}`);
  }
  datePicker = createDatePicker(
    { year: $("date-year"), month: $("date-month"), day: $("date-day") },
    availableEditions,
    sites,
  );
  ({
    stars,
    figureStars,
    constellations,
    chartColours,
    colourIndex,
    deep,
    media,
    catalogue,
  } = resources);
  listMediaCredits(media);
  wireControls();
  loadURL();
  recording = true;
  writeURL();
  loadMilky().then(schedule).catch(() =>
    toast("The Milky Way image couldn’t load.")
  );
} catch (error) {
  console.error(error);
  $("status").textContent =
    "The chart could not be loaded. Open a static monthly chart.";
  $("skyState").textContent = "Sky data unavailable";
  controls.unavailable();
}
