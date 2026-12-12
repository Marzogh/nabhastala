import { observingDate } from "./planetary/data.js";
import {
  bodies,
  direction,
  getSkyResources,
  loadSkyEdition,
  searchCatalogue,
} from "./sky/resources.js";
import {
  drawChart,
  loadMilky,
  planetColors,
  skyCondition,
} from "./sky/sky-canvas.js";
import {
  clearPlanetPortrait,
  listMediaCredits,
  showObjectMedia,
} from "./sky/sky-media.js";
import { localTime } from "./sky/sky-time.js";

const $ = (id) => document.getElementById(id);
const options = {
  compact: true,
  lines: true,
  planets: true,
  names: true,
  stars: true,
  grid: true,
  milky: true,
  magnitude: 5.5,
  deepMagnitude: 8.5,
};

export function createTodaySky({ site, zone, base, editions, changed }) {
  let resources, active, selected = "Moon", instant, loaded, hits = [], frame;
  let matches = [], current = -1, outside = false;
  const canvas = $("sky");
  const search = $("search");
  const results = $("results");
  const pathOf = (entry) => new URL("./", new URL(entry.annual, base));
  const covers = (entry, time, padding = false) =>
    entry?.sky &&
    time >= Date.parse(entry.sky.start) &&
    (time < Date.parse(entry.sky.stop) ||
      padding && time <= Date.parse(entry.sky.paddingStop));
  function coverage(time, year) {
    const native = editions.get(Number(localTime(time, zone).date.slice(0, 4)));
    if (covers(native, time)) return native;
    const fallback = editions.get(year);
    if (covers(fallback, time, true)) return fallback;
  }

  function link(time, id = selected, live = false, year) {
    const entry = coverage(time, year) ||
      (live && [...editions.values()].find((e) => e.sky));
    if (!entry) return null;
    const url = new URL(entry.sky.url, base);
    if (live) {
      url.searchParams.set("now", "1");
    } else {
      const { date, time: wall, offset } = localTime(time, zone);
      const seconds = new Date(time).toISOString().slice(17, 23);
      url.searchParams.set("date", date);
      url.searchParams.set("time", time % 60_000 ? `${wall}:${seconds}` : wall);
      url.searchParams.set("offset", offset);
      if (entry.year !== Number(date.slice(0, 4))) {
        url.searchParams.set("edition", entry.year);
      }
    }
    url.searchParams.set("object", id);
    return url;
  }

  function select(id, source = "search") {
    if (!resources?.catalogue.has(id)) return;
    globalThis.nabhastalaUsage?.object(source, resources.catalogue.get(id));
    selected = id;
    search.value = "";
    showSearch();
    changed();
    schedule();
  }

  function showSearch() {
    matches = resources
      ? searchCatalogue(resources.catalogue, search.value)
      : [];
    current = -1;
    search.removeAttribute("aria-activedescendant");
    results.replaceChildren(...matches.map((object, index) => {
      const node = document.createElement("button");
      node.type = "button";
      node.tabIndex = -1;
      node.id = `today-result-${index}`;
      node.textContent = object.name === object.id
        ? object.name
        : `${object.name} · ${object.id}`;
      node.setAttribute("role", "option");
      node.setAttribute("aria-selected", "false");
      node.addEventListener("click", () => {
        select(object.id);
        search.focus({ preventScroll: true });
      });
      return node;
    }));
    results.hidden = !matches.length;
    search.setAttribute("aria-expanded", String(!results.hidden));
  }

  function closeSearch() {
    results.hidden = true;
    search.setAttribute("aria-expanded", "false");
    search.removeAttribute("aria-activedescendant");
  }

  search.addEventListener("input", showSearch);
  search.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeSearch();
      return;
    }
    if (event.key === "Enter") {
      if (matches.length) select(matches[Math.max(0, current)].id);
      else globalThis.nabhastalaUsage?.record("search/no-match");
      event.preventDefault();
    }
    if (!matches.length || !["ArrowDown", "ArrowUp"].includes(event.key)) {
      return;
    }
    event.preventDefault();
    if (results.hidden) showSearch();
    current =
      (current + (event.key === "ArrowDown" ? 1 : current < 0 ? 0 : -1) +
        matches.length) % matches.length;
    for (const [index, node] of [...results.children].entries()) {
      node.setAttribute("aria-selected", String(index === current));
    }
    const node = results.children[current];
    node.scrollIntoView({ block: "nearest" });
    search.setAttribute("aria-activedescendant", node.id);
  });
  $("find").addEventListener("click", () => {
    if (matches.length) select(matches[Math.max(0, current)].id);
    else globalThis.nabhastalaUsage?.record("search/no-match");
    search.focus();
  });
  document.addEventListener("pointerdown", (event) => {
    if (!event.target.closest("#regionalSky .searchfield")) closeSearch();
  });

  function unavailable(message) {
    hits = [];
    $("skyState").textContent = message;
    ["alt", "az", "vis"].forEach((id) => $(id).textContent = "–");
    $("bodyList").replaceChildren();
    canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    clearPlanetPortrait();
  }

  function updateReadout(model, time) {
    const object = resources.catalogue.get(selected);
    const position = model.position(object, time);
    $("objName").textContent = object.name;
    $("objType").textContent = [
      object.type,
      object.name !== object.id ? object.id : null,
      Number.isFinite(position.mag)
        ? `Magnitude ${position.mag.toFixed(1)}`
        : null,
    ].filter(Boolean).join(" · ");
    $("alt").textContent = `${position.alt.toFixed(1)}°`;
    $("az").textContent = `${position.az.toFixed(1)}° ${
      direction(position.az)
    }`;
    $("vis").textContent = position.alt >= 0
      ? "Above horizon"
      : "Below horizon";
    const planetEdition = editions.get(
      Number(observingDate(time, zone).slice(0, 4)),
    );
    showObjectMedia(
      object,
      resources.media,
      resources.colourIndex,
      planetEdition?.planetary
        ? {
          instant: time,
          edition: {
            site,
            year: planetEdition.year,
            zone,
            path: pathOf(planetEdition),
          },
          isCurrent: () =>
            time === instant && selected === object.id && !outside,
        }
        : undefined,
    );

    const positions = bodies.map((body) => [body, model.position(body, time)])
      .filter(([, p]) => p.alt >= 0).sort((a, b) => b[1].alt - a[1].alt);
    const focused = document.activeElement?.dataset.body;
    $("bodyList").replaceChildren(...positions.map(([body, p]) => {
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
      detail.textContent = `${p.alt.toFixed(0)}° high, ${direction(p.az)}`;
      button.append(name, detail);
      button.addEventListener("click", () => select(body.id, "list"));
      return button;
    }));
    if (!positions.length) {
      $("bodyList").textContent = "No solar system objects above the horizon.";
    }
    if (focused) {
      $("bodyList").querySelector(`[data-body="${CSS.escape(focused)}"]`)
        ?.focus({ preventScroll: true });
    }
  }

  function draw() {
    frame = 0;
    if (!active || !resources || outside || active.year !== editionYear) return;
    const { hits: markers, sun } = drawChart({
      ...resources,
      canvas,
      options,
      skyModel: active.model,
      site,
      time: instant,
      objects: bodies,
      selected,
      colourIndex: resources.chartColours,
    });
    hits = markers;
    $("skyState").textContent = skyCondition(sun);
    $("status").textContent = $("nightTime").hidden
      ? "Live sky"
      : $("sliderLabel").textContent;
    updateReadout(active.model, instant);
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(draw);
  }

  const tables = new Map();
  function tablesFor(entry) {
    if (!tables.has(entry.year)) {
      tables.set(
        entry.year,
        loadSkyEdition(pathOf(entry), entry.year, zone).catch((error) => {
          tables.delete(entry.year);
          throw error;
        }),
      );
    }
    return tables.get(entry.year);
  }

  let pending = 0, editionYear;
  async function update(time, year) {
    const request = ++pending;
    instant = time;
    const entry = Number.isFinite(time) ? coverage(time, year) : null;
    outside = !entry;
    editionYear = entry?.year;
    if (!entry) {
      unavailable("Sky data unavailable for this time");
      return;
    }
    if (active?.year !== entry.year || !resources) {
      unavailable("Loading sky…");
      try {
        loaded ??= getSkyResources().catch((error) => {
          loaded = null;
          throw error;
        });
        const [model, catalogues] = await Promise.all([
          tablesFor(entry),
          loaded,
        ]);
        if (request !== pending) return;
        active = model;
        if (!resources) listMediaCredits(catalogues.media);
        resources = catalogues;
        loadMilky().then(schedule).catch(schedule);
      } catch {
        if (request === pending) {
          unavailable("Sky data unavailable for this time");
        }
        return;
      }
    }
    schedule();
  }

  canvas.addEventListener("click", (event) => {
    const rect = canvas.getBoundingClientRect();
    const x = 800 * (event.clientX - rect.left) / rect.width;
    const y = 800 * (event.clientY - rect.top) / rect.height;
    const hit = hits.map((h) => [h, Math.hypot(x - h.x, y - h.y)])
      .filter(([h, distance]) => distance < Math.max(9, h.r + 5))
      .sort((a, b) => a[1] - b[1])[0];
    if (hit) select(hit[0].o.id, "chart");
  });
  new ResizeObserver(schedule).observe(canvas.parentElement);
  new MutationObserver(schedule).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener(
    "change",
    schedule,
  );
  return {
    update,
    link,
    async currentConditions(time) {
      const entry = coverage(time);
      if (!entry) return null;
      const { model } = await tablesFor(entry);
      const altitude = (name) =>
        model.position(bodies.find((body) => body.id === name), time).alt;
      return {
        condition: skyCondition(altitude("Sun")),
        moon: altitude("Moon"),
      };
    },
  };
}
