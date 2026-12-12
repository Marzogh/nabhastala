// Only the published site should contact GoatCounter.
(() => {
  const root = "/nabhastala/";
  if (location.origin !== "https://chipsncode.com" || !location.pathname.startsWith(root)) return;
  const page = location.pathname.replace(/\/index\.html$/, "/");
  const $ = id => document.getElementById(id);
  const pad = n => String(n).padStart(2, "0");
  const slug = value => value.toLowerCase().replace(/[^a-z0-9.]+/g, "-").replace(/^-|-$/g, "");
  const state = enabled => enabled ? "on" : "off";

  function route(path) {
    const [, region, year, tool, file] = path.slice(root.length).replace(/index\.html$/, "").split("/");
    if (!region) return "home";
    if (!year) return region + "/today";
    let name = tool || "annual";
    if (tool === "months") name += "/" + file.slice(0, 2);
    if (tool === "field-editions") {
      const variant = file.match(/-field-edition-([a-z-]+)\.html$/)?.[1];
      name += "/" + (variant || "standard");
    }
    return [region, year, name].join("/");
  }

  let context = route(page);
  const tool = context.split("/")[2] || context.split("/").at(-1);
  const pending = [];
  let ready = false, failed = false;
  function send(hit) {
    try {
      window.goatcounter.count(hit);
    } catch {
      // A blocked counter or unavailable storage must never interrupt the tools.
    }
  }
  function record(action) {
    if (failed) return;
    const path = (context + "/" + action).toLowerCase();
    const hit = { path, event: true, title: path.replaceAll("/", " · ").replaceAll("-", " ") };
    if (ready) send(hit);
    else if (pending.length < 32) pending.push(hit);
  }

  // For actions that require application state, call from the committing handler.
  let wheelTimer;
  window.nabhastalaUsage = {
    record,
    sky(region, year, switched) {
      if (switched) record("switch/" + region + "/" + year);
      context = [region, year, "sky"].join("/");
    },
    object(source, object) {
      record("object/" + source + "/" + slug(object.kind === "body" ? object.id : object.kind || "star"));
    },
    wheel(direction) {
      clearTimeout(wheelTimer);
      wheelTimer = setTimeout(() => record("view/zoom-" + direction), 300);
    },
  };

  const counter = window.goatcounter = { no_onload: true };
  const script = document.createElement("script");
  script.async = true;
  script.dataset.goatcounter = "https://nabhastala.goatcounter.com/count";
  script.src = "https://gc.zgo.at/count.js";
  script.onerror = () => {
    failed = true;
    pending.length = 0;
  };
  script.onload = () => {
    // count.js adds location.search separately even when path is explicit.
    const getData = counter.get_data;
    counter.get_data = vars => {
      const data = getData(vars);
      delete data.q;
      if (data.r) data.r = data.r.split(/[?#]/)[0];
      return data;
    };
    send({ path: page });
    ready = true;
    pending.splice(0).forEach(send);
  };
  document.head.append(script);

  function link(a) {
    const url = new URL(a.href);
    const file = url.pathname.split("/").pop();
    if (a.hash === "#main-content" || a.hash === "#privacy-link") return;
    if (a.hash === "#sources-disclaimers") return record("open/sources");
    if (a.hash === "#privacy" || a.hash.startsWith("#identity-")) return record("open/" + a.hash.slice(1));
    if (a.id === "satJump") return record("satellites/jump/" + $("planetTitle").textContent.trim());
    if (url.origin !== location.origin || !url.pathname.startsWith(root) || file.endsWith(".txt")) {
      return record("reference/" + slug(url.hostname + url.pathname));
    }
    if (file.endsWith(".pdf")) return record(a.hasAttribute("download") ? "download-pdf" : "open-pdf");
    if (/\.(csv|json)(\.gz)?$/.test(file)) return record("download/" + file);
    if (tool === "field-editions") return record("go/annual/downloads");

    const destination = route(url.pathname);
    const month = file.slice(0, 2);
    if (a.closest("[data-region-choice]")) {
      const part = a.matches(".art") ? "art" : a.matches(".open") ? "button" : "title";
      return record("today/" + destination.split("/")[0] + "/" + part);
    }
    if (a.matches(".ledger-row")) return record("calendar/" + month);
    if (a.matches(".pcell")) return record("planet-month/" + a.getAttribute("aria-label").split(",")[0] + "/" + month);
    const highlight = a.closest(".event-row");
    if (highlight) {
      const date = highlight.querySelector("time").dateTime;
      return record("highlight/" + month + "/" + date + "-" + slug(highlight.querySelector("h3").textContent));
    }
    if (a.dataset.adjacentMonth) {
      const direction = Number(a.dataset.adjacentMonth) < 0 ? "prev" : "next";
      return record(["month", direction, destination.split("/")[1], month].join("/"));
    }
    if (a.closest(".static-sky-fallback")) return record("go/static-chart/" + month);
    if (["openMonth", "skyMonth", "gcMonth"].includes(a.id)) {
      const selected = document.querySelector('[data-month][aria-pressed="true"]');
      return record("go/comparison/" + destination.split("/")[2] + "/" + pad(selected.dataset.month));
    }
    const placement = a.closest("header") ? "header" : a.closest("footer") ? "footer" :
      a.closest("#tools") ? "tools" : a.id || a.closest("section[id]")?.id || "section";
    const body = a.getAttribute("aria-label")?.match(/^View (\w+) in the sky chart$/)?.[1];
    record("go/" + placement + "/" + destination + (body ? "/" + body : "") + a.hash.replace("#", "/"));
  }

  const openings = new Map([
    ["Planet visibility for this night", "night-planets"], ["Current conditions", "conditions"],
    ["Show static monthly chart", "static-chart"], ["Above the horizon", "above-horizon"],
    ["Static monthly charts", "monthly-charts"], ["Observing preferences", "preferences"],
    ["Moon image credits", "moon-credits"], ["Planet image credits", "planet-credits"],
    ["Planetary texture credits", "texture-credits"], ["Optical field calculation", "optical-calculation"],
  ]);
  const dataset = node => slug(node.closest(".data-row").querySelector("h4").textContent);
  document.addEventListener("click", event => {
    if (event.target.closest("[data-theme-toggle]")) {
      record("theme/" + (document.documentElement.dataset.theme || "system"));
    }
  });
  const buttons = {
    modeNow: "mode/now", modeNight: "mode/night", resetNight: "night/reset",
    now: "time/now", print: "print-request", retryData: "retry-data",
    altMode: "mode/altitude", timeMode: "mode/time", openOptics: "optics/open",
    resetOptics: "optics/reset", zoomReset: "view/reset",
  };
  document.addEventListener("click", event => {
    const node = event.target.closest("a[href],button,summary");
    if (!node || node.disabled) return;
    if (node.matches("a")) return link(node);
    if (node.matches("summary")) {
      if (node.parentElement.open) return;
      if (node.closest(".data-row")) return record("details/" + dataset(node));
      const section = openings.get(node.textContent.trim());
      if (section) record("open/" + section);
      return;
    }
    const { id, dataset: d } = node;
    const pressed = node.getAttribute("aria-pressed") === "true";
    if (node.matches(".annual-events-disclosure")) {
      return record("highlights/" + (node.getAttribute("aria-expanded") === "true" ? "collapse" : "expand"));
    }
    if (id === "play") return record("playback/" + (pressed ? "pause" : "start"));
    if (pressed) return;
    if (d.month) return record("compare/" + pad(d.month));
    if (d.night) return record("night/calendar");
    if (d.group) return record("category/" + d.group);
    if (d.mode) return record("mode/" + d.mode);
    if (d.panel && node.getAttribute("aria-expanded") !== "true") return record("panel/" + d.panel);
    if (d.planet) return record("planet/" + d.planet);
    if (d.system) return record("satellites/system/" + d.system);
    if (node.matches(".date-link")) return record("night/best-month/" + pad(node.closest("tr").sectionRowIndex + 1));
    if (id === "prev" || id === "next") return record((tool === "sky" ? "step/" : "night/") + id);
    if (id === "reset") return record(tool === "data" ? "reset" : "preference/reset");
    if (id === "full" && tool === "planetary-observing") return record("view/reset");
    if (tool === "sky" && (id === "zoomIn" || id === "zoomOut")) {
      return record(id === "zoomIn" ? "view/zoom-in" : "view/zoom-out");
    }
    if (buttons[id]) record(buttons[id]);
  }, true);

  const optics = { eyepieceFL: "eyepiece-fl", eyepieceAF: "eyepiece-af", amplifier: "amplifier",
    reducer: "reducer", fieldMode: "field-mode" };
  const preferences = { minAlt: "min-alt", minDuration: "min-duration", maxIllumination: "max-illumination" };
  const changes = { year: "archive/", step: "step-minutes/", lunarRule: "preference/lunar-rule/",
    mag: "magnitude/stars/", dsoMag: "magnitude/deep/" };
  document.addEventListener("change", ({ target: node }) => {
    const { id, value } = node;
    if (!node.validity?.valid || !value) return;
    if (node.closest("[data-region-choice]")) {
      const target = new URL(node.selectedOptions[0].dataset.href, location.href);
      return record("annual/" + route(target.pathname).split("/").slice(0, 2).join("/"));
    }
    if (node.matches("[data-shard]")) return record("file-month/" + dataset(node) + "/" + pad(node.selectedIndex + 1));
    if (id === "search" && tool === "data") return record("search/" + ($("empty").hidden ? "matches" : "empty"));
    if (node.name === "format" && tool === "data") return record("format/" + slug(value));
    if (changes[id]) return record(changes[id] + slug(value));
    if (preferences[id]) return record("preference/" + preferences[id]);
    if (optics[id]) return record("optics/" + optics[id] + "/" + slug(value));
    if (id === "scopeFL") return record("optics/scope-fl");
    if (id === "nightInput" || (tool === "galactic-centre" && id === "date")) return record("night/picker");
    if (id === "slider" || (tool === "galactic-centre" && id === "time")) return record("time/slider");
    if (id === "moonToggle" || id === "transitToggle") return record("overlay/" + id.replace("Toggle", "") + "/" + state(node.checked));
    if (tool === "sky" && node.type === "checkbox") return record("layer/" + id + "/" + state(node.checked));
    if (id === "annualDate") return record("date/picker");
    if (tool === "planetary-observing") {
      const system = document.querySelector('[data-system][aria-pressed="true"]')?.dataset.system;
      const actions = { night: "night", satTime: "time/slider", fullTime: "time/expanded",
        orientation: "orientation/" + slug(value), fullOrientation: "orientation/" + slug(value),
        showMoonLabels: "labels/" + state(node.checked), grsDemo: "grs-demo/" + state(node.checked) };
      if (system && actions[id]) record("satellites/" + system + "/" + actions[id]);
    }
  }, true);
})();
