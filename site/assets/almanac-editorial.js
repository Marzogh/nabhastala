import { localInstants, localTime } from "./sky/sky-time.js";

const $ = (id) => document.getElementById(id);
const selection = () => new URL(location.href);
const duration = (minutes) => {
  if (minutes == null) return "Unavailable";
  const value = Math.round(minutes);
  return value >= 60
    ? `${Math.floor(value / 60)}h ${String(value % 60).padStart(2, "0")}m`
    : `${value}m`;
};
const clock = (stamp, night) => {
  if (!stamp) return "–";
  const date = stamp.slice(0, 10);
  return stamp.slice(11, 16) +
    (date === night ? "" : ` (${date.slice(8, 10)}/${date.slice(5, 7)})`);
};
const dateLabel = (stamp) =>
  new Intl.DateTimeFormat("en-AU", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(stamp.slice(0, 10) + "T12:00:00Z"));

function facts(node, items) {
  node.replaceChildren(...items.map(([label, value]) => {
    const div = document.createElement("div");
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = value;
    div.append(dt, dd);
    return div;
  }));
}

function urlState(key, value) {
  const current = selection();
  current.searchParams.set(key, value);
  history.replaceState(null, "", current);
}

function annual(root) {
  const rows = JSON.parse($("annual-measures").textContent);
  const buttons = [...root.querySelectorAll("button[data-month]")];
  function show(row, record = false) {
    const { month, name, means, best_dark: dark, best_core: gc } = row;
    const prefix = `${root.dataset.year}-${String(month).padStart(2, "0")}`;
    for (const button of buttons) {
      button.setAttribute(
        "aria-pressed",
        button.dataset.month === String(month),
      );
    }
    $("selectedMonth").textContent = name;
    $("meanDark").textContent = duration(means[0]);
    facts($("monthFacts"), [
      ["Low-Moon average", duration(means[1])],
      ["Galactic Centre average", duration(means[2])],
      [
        "Longest low-Moon window",
        dark.date
          ? `${dateLabel(dark.date)} · ${
            duration(Number(dark.duration_minutes))
          }`
          : means[1] === null
          ? "Unavailable"
          : "No window",
      ],
      [
        "Longest Galactic Centre window",
        gc.date
          ? `${dateLabel(gc.date)} · ${duration(Number(gc.duration_minutes))}`
          : means[2] === null
          ? "Unavailable"
          : "No window",
      ],
      ["Nights with Galactic Centre windows", row.core_nights ?? "Unavailable"],
      [
        "Moon at its thinnest",
        row.darkest ? dateLabel(row.darkest) : "Unavailable",
      ],
      [
        "Moon at its fullest",
        row.brightest ? dateLabel(row.brightest) : "Unavailable",
      ],
    ]);
    $("openMonth").textContent = `Open ${name} guide →`;
    $("openMonth").href = `months/${prefix.slice(5)}.html`;
    $("skyMonth").href = `sky/index.html?date=${prefix}-15&time=22:00`;
    if ($("gcMonth")) {
      $("gcMonth").href = `galactic-centre/index.html?date=${
        gc.date || prefix + "-01"
      }`;
    }
    if (record) urlState("month", month);
  }
  buttons.forEach((button, i) =>
    button.addEventListener("click", () => show(rows[i], true))
  );
  const params = selection().searchParams;
  const requested = Number(
    params.get("month") || params.get("date")?.slice(5, 7),
  );
  const local = localTime(Date.now(), root.dataset.zone).date;
  const month = Number.isInteger(requested) && requested >= 1 && requested <= 12
    ? requested
    : Number(local.slice(5, 7));
  show(rows[month - 1]);
}

const total = (windows) =>
  windows == null ? null : windows.reduce(
    (sum, { start, end }) =>
      sum + Math.max(0, Date.parse(end) - Date.parse(start)) / 60_000,
    0,
  );
const bar = (minutes, max) => `${Math.min(100, (minutes ?? 0) / max * 100)}%`;

function monthly(root) {
  const nights = JSON.parse($("month-nights").textContent);
  const days = Object.keys(nights);
  const buttons = [...root.querySelectorAll("button[data-night]")];
  let selected;
  function display(index, record = false) {
    selected = index;
    const date = days[index];
    const night = nights[date];
    buttons.forEach((button, i) =>
      button.setAttribute("aria-pressed", i === index)
    );
    $("prev").disabled = index === 0;
    $("next").disabled = index === days.length - 1;
    $("nightTitle").textContent = dateLabel(date);
    $("nightduration").textContent = duration(total(night.dark));
    const astronomy = night.dusk && night.dawn
      ? [{ start: night.dusk, end: night.dawn }]
      : [];
    const rows = { astronomy, dark: night.dark, gc: night.milky };
    const times = Object.values(rows).flatMap((windows) =>
      (windows || []).flatMap((
        { start, end },
      ) => [Date.parse(start), Date.parse(end)])
    ).filter(Number.isFinite);
    const axis = $("night-axis");
    if (times.length && Math.min(...times) < Math.max(...times)) {
      const following = new Date(Date.parse(date + "T00:00:00Z") + 86_400_000)
        .toISOString().slice(0, 10);
      const evening = localInstants(date, "18:00", root.dataset.zone)[0];
      const morning = localInstants(following, "06:00", root.dataset.zone)[0];
      const begin = evening +
        Math.floor((Math.min(...times, evening) - evening) / 3600000) * 3600000;
      const end = morning +
        Math.ceil((Math.max(...times, morning) - morning) / 3600000) * 3600000;
      axis.replaceChildren(...Array.from({ length: 5 }, (_, i) => {
        const span = document.createElement("span");
        span.textContent =
          localTime(begin + (end - begin) * i / 4, root.dataset.zone).time;
        return span;
      }));
      for (const [id, windows] of Object.entries(rows)) {
        const track = $(id);
        track.replaceChildren();
        const labels = [];
        for (const { start, end: stop } of windows || []) {
          const left = Date.parse(start), right = Date.parse(stop);
          if (
            !Number.isFinite(left) || !Number.isFinite(right) || right <= left
          ) continue;
          const mark = document.createElement("i");
          mark.style.left = `${100 * (left - begin) / (end - begin)}%`;
          mark.style.width = `${100 * (right - left) / (end - begin)}%`;
          mark.title = `${clock(start, date)}–${clock(stop, date)}`;
          labels.push(mark.title);
          track.append(mark);
        }
        if (!labels.length) {
          track.textContent = windows == null || id === "astronomy"
            ? "Unavailable"
            : "No window";
        }
        track.setAttribute(
          "aria-label",
          labels.join(", ") || track.textContent,
        );
      }
    } else {
      axis.replaceChildren();
      for (const id of Object.keys(rows)) {
        $(id).textContent = "Unavailable";
        $(id).classList.add("empty-track");
        $(id).removeAttribute("aria-label");
      }
    }
    facts($("facts"), [
      ["Astronomical dusk", clock(night.dusk, date)],
      ["Following dawn", clock(night.dawn, date)],
      ["Moonrise", night.moonrise_label || "–"],
      ["Moonset", night.moonset_label || "–"],
      [
        "Moon illumination",
        night.illumination == null
          ? "–"
          : `${Math.round(night.illumination * 100)}%`,
      ],
      ["Galactic Centre", duration(total(night.milky))],
      ...(night.planets?.length
        ? [[
          "Highest planet",
          `${night.planets[0].planet} · ${
            Math.round(night.planets[0].altitude)
          }° at ${clock(night.planets[0].time, date)}`,
        ]]
        : []),
    ]);
    const planetDetails = $("night-planets");
    const planets = night.planets || [];
    planetDetails.hidden = !planets.length;
    planetDetails.querySelector("tbody").replaceChildren(
      ...planets.map((planet) => {
        const row = document.createElement("tr");
        for (
          const text of [
            planet.planet,
            clock(planet.time, date),
            `${Math.round(planet.altitude)}°`,
            planet.rating,
          ]
        ) row.insertCell().textContent = text;
        return row;
      }),
    );
    const sky = $("nightSky");
    const start = night.dark?.[0]?.start || night.dusk;
    const params = new URLSearchParams({ date, time: "22:00" });
    if (start) {
      const local = localTime(Date.parse(start), root.dataset.zone);
      const parts = start.match(/T(\d\d:\d\d:\d\d)(?:\.(\d+))?/);
      params.set("date", local.date);
      params.set(
        "time",
        parts[1] + (parts[2] ? "." + parts[2].padEnd(3, "0").slice(0, 3) : ""),
      );
      params.set("offset", local.offset);
      if (local.date.slice(0, 4) !== date.slice(0, 4)) {
        params.set("edition", date.slice(0, 4));
      }
    }
    sky.href = "../sky/index.html?" + params;
    sky.textContent = start
      ? "Explore this night’s sky →"
      : "10 pm reference sky →";
    if ($("nightGC")) {
      $("nightGC").href = `../galactic-centre/index.html?date=${date}`;
    }
    if ($("nightPlanetary")) {
      $("nightPlanetary").href =
        `../planetary-observing/index.html?date=${date}`;
    }
    if (record) urlState("date", date);
  }
  for (const [index, button] of buttons.entries()) {
    const record = nights[days[index]];
    const dark = total(record.dark), core = total(record.milky);
    button.querySelector(".duration").textContent = dark == null
      ? "–"
      : duration(dark);
    button.querySelector(".daybar i").style.width = bar(dark, 480);
    button.querySelector(".gcmark i").style.width = bar(core, 60);
    button.setAttribute(
      "aria-label",
      button.getAttribute("aria-label") +
        `, low-Moon darkness ${duration(dark)}, Galactic Centre ${
          duration(core)
        }`,
    );
    button.addEventListener("click", () => display(index, true));
    button.addEventListener("keydown", (event) => {
      const delta =
        { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
      if (delta !== undefined && buttons[index + delta]) {
        event.preventDefault();
        buttons[index + delta].focus();
      }
    });
  }
  $("prev").addEventListener("click", () => display(selected - 1, true));
  $("next").addEventListener("click", () => display(selected + 1, true));
  const date = selection().searchParams.get("date"),
    today = localTime(Date.now(), root.dataset.zone).date;
  display(
    Math.max(
      0,
      days.indexOf(
        [date, today, root.dataset.defaultNight].find((value) => nights[value]),
      ),
    ),
  );
}

function library(root) {
  const buttons = [...root.querySelectorAll("button[data-group]")];
  const sections = [...root.querySelectorAll("section[data-category]")];
  const search = $("search"), format = $("format");
  let category = "all";
  const rows = sections.map((
    section,
  ) => [...section.querySelectorAll(".data-row")]);
  const indexed = new Map();
  const count = new Intl.NumberFormat("en-AU");
  const bytes = (size) =>
    size >= 1_000_000
      ? `${(size / 1_000_000).toFixed(1)} MB`
      : size >= 1000
      ? `${(size / 1000).toFixed(1)} kB`
      : `${size} Bytes`;
  for (const row of rows.flat()) {
    const select = row.querySelector("[data-shard]");
    const title = row.querySelector("h4").textContent;
    const shard = select
      ? JSON.parse(
        row.querySelector('script[type="application/json"]').textContent,
      )
      : [];
    indexed.set(
      row,
      (row.querySelector(".dataset-copy").textContent + " " +
        shard.map((file) => [file.filename, ...file.fields].join(" ")).join(
          " ",
        )).toLowerCase(),
    );
    if (!select) continue;
    select.disabled = false;
    select.addEventListener("change", () => {
      const file = shard[Number(select.value)];
      const link = row.querySelector(".file-link");
      link.href = file.filename;
      link.setAttribute(
        "aria-label",
        `Download ${title}, ${file.month} (${file.format})`,
      );
      row.querySelector("[data-filename]").textContent = file.filename;
      row.querySelector("[data-fields]").textContent = file.fields.join(", ") ||
        "Unavailable";
      row.querySelector("[data-records]").textContent = file.count == null
        ? "–"
        : count.format(file.count);
      row.querySelector(".bytes").textContent = bytes(file.bytes);
    });
  }
  function filter() {
    const fileFormat = format.elements.format.value;
    const terms = search.value.trim().toLowerCase().split(/\s+/);
    let visible = 0;
    for (const [index, section] of sections.entries()) {
      const subject = category === "all" ||
        category === section.dataset.category;
      let matches = 0;
      for (const row of rows[index]) {
        const show = subject &&
          (fileFormat === "all" || fileFormat === row.dataset.format) &&
          terms.every((term) => indexed.get(row).includes(term));
        row.hidden = !show;
        if (show) matches++;
      }
      section.hidden = !matches;
      visible += matches;
    }
    $("empty").hidden = visible > 0;
    $("resultCount").textContent = `${visible} ${
      visible === 1 ? "dataset" : "datasets"
    }`;
    for (const button of buttons) {
      button.setAttribute("aria-pressed", button.dataset.group === category);
    }
  }
  for (const anchor of root.querySelectorAll(".category-fallback")) {
    anchor.hidden = true;
  }
  for (const button of buttons) {
    button.hidden = false;
    button.addEventListener("click", () => {
      category = button.dataset.group;
      filter();
    });
  }
  root.querySelector(".filters").hidden = false;
  search.addEventListener("input", filter);
  format.addEventListener("change", filter);
  $("reset").addEventListener("click", () => {
    search.value = "";
    format.reset();
    category = "all";
    filter();
    search.focus();
  });
  filter();
}

function annualHighlights(button) {
  const remaining = $(button.getAttribute("aria-controls"));
  remaining.hidden = true;
  button.hidden = false;

  button.addEventListener("click", (event) => {
    const expand = remaining.hidden;
    remaining.hidden = !expand;
    button.setAttribute("aria-expanded", String(expand));
    button.setAttribute("aria-label", expand ? "Collapse observing highlights" : "Expand observing highlights");

    if (expand) {
      if (event.detail === 0) remaining.querySelector("a")?.focus();
      return;
    }

    button.focus({ preventScroll: true });
    const bounds = button.getBoundingClientRect();
    const headerBottom = document.querySelector(".site-header").getBoundingClientRect().bottom;
    if (bounds.top < Math.max(0, headerBottom) || bounds.bottom > window.innerHeight) {
      button.scrollIntoView({ block: "center", behavior: "instant" });
    }
  });
}

const highlightsToggle = document.querySelector(".annual-events-disclosure");
if (highlightsToggle) annualHighlights(highlightsToggle);

const dialog = $("sources-disclaimers");
for (
  const trigger of document.querySelectorAll('a[href="#sources-disclaimers"]')
) {
  trigger.addEventListener("click", (event) => {
    event.preventDefault();
    dialog.showModal();
  });
}
for (
  const [selector, init] of [["[data-year-overview]", annual], [
    "[data-month-overview]",
    monthly,
  ], ["[data-library]", library]]
) {
  const root = document.querySelector(selector);
  if (root) init(root);
}
