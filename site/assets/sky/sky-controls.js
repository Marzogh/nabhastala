const $ = (id) => document.getElementById(id);

export function createChartControls({ chooseDate }) {
  const portrait = matchMedia("(max-width: 800px) and (orientation: portrait), (max-width: 700px) and (orientation: landscape)");
  const narrowHeader = matchMedia("(max-width: 950px)");
  const root = document.documentElement;
  const instrument = $("instrument");
  const sheet = $("tool-sheet");
  const host = $("panelHost");
  const readout = $("timeReadout");
  const triggers = [...document.querySelectorAll("#sky-instrument [data-panel]")];
  const panels = new Map(["find", "layers", "object", "more", "time"].map((name) => [name, $("panel-" + name)]));
  const titles = { find: "Find", layers: "Layers", object: "Selected object", more: "More", time: "Location & time" };
  const menu = $("sky-menu-toggle");
  const header = document.querySelector(".site-header__inner");
  const nav = header.querySelector(".site-nav");
  const theme = nav.querySelector("[data-theme-toggle]");
  const themeSlot = document.createComment("");
  theme.before(themeSlot);
  header.append(menu);
  const date = $("date");
  const dateLabel = new Intl.DateTimeFormat("en-AU", {
    day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
  });
  let current;
  let opener;
  let lastObject;

  function setMenu(open) {
    menu.setAttribute("aria-expanded", String(open));
    nav.toggleAttribute("data-sky-open", open);
  }

  function headerLayout() {
    const compact = narrowHeader.matches;
    menu.hidden = !compact;
    if (compact) menu.before(theme);
    else themeSlot.after(theme);
    setMenu(false);
  }

  function showPanel(name, trigger) {
    const mobile = portrait.matches;
    if (name === current && (!mobile || sheet.open)) return;
    current = name;
    for (const [id, panel] of panels) panel.hidden = name !== id;
    for (const button of triggers) button.setAttribute("aria-expanded", String(button.dataset.panel === name));
    $("panel-title").textContent = titles[name];
    host.scrollTop = 0;
    sheet.scrollTop = 0;
    if (mobile && !sheet.open) {
      opener = trigger;
      sheet.showModal();
    }
    if (name === "find" && trigger) {
      $("search").focus({ preventScroll: true });
      $("search").select();
    }
  }

  function layout() {
    if (sheet.open) sheet.close();
    if (portrait.matches) {
      sheet.append(host);
      panels.get("time").append(readout);
      for (const panel of panels.values()) panel.hidden = true;
      for (const trigger of triggers) trigger.setAttribute("aria-expanded", "false");
      current = null;
    } else {
      $("desktop-panel").append(host);
      $("desktop-time").append(readout);
      showPanel("object");
    }
  }

  for (const trigger of triggers) {
    trigger.addEventListener("click", () => showPanel(trigger.dataset.panel, trigger));
  }
  $("close-panel").addEventListener("click", () => sheet.close());
  sheet.addEventListener("close", () => {
    if (sheet.open || !portrait.matches) return;
    current = null;
    for (const trigger of triggers) trigger.setAttribute("aria-expanded", "false");
    opener?.focus({ preventScroll: true });
  });
  sheet.addEventListener("click", (event) => {
    if (event.target === sheet && event.clientY < sheet.getBoundingClientRect().top) sheet.close();
  });
  panels.get("more").addEventListener("click", (event) => {
    if (event.target.closest("#share, #print, #full") && sheet.open) sheet.close();
  }, { capture: true });

  date.addEventListener("change", () => {
    if (date.value) chooseDate(date.value);
  });
  for (const input of [date, $("time")]) {
    input.addEventListener("click", () => {
      if (typeof input.showPicker === "function") {
        try { input.showPicker(); } catch { /* Keep the focused native input usable. */ }
      }
    });
  }
  menu.addEventListener("click", () => setMenu(menu.getAttribute("aria-expanded") !== "true"));
  nav.addEventListener("click", (event) => {
    if (event.target.closest("a")) setMenu(false);
  });
  document.addEventListener("click", (event) => {
    if (narrowHeader.matches && !event.target.closest(".site-header")) setMenu(false);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented || document.querySelector("dialog:modal")) return;
    if (menu.getAttribute("aria-expanded") === "true") {
      setMenu(false);
      menu.focus({ preventScroll: true });
    } else if (root.classList.contains("sky-expanded")) {
      root.classList.remove("sky-expanded");
      updateFullscreen();
    }
  });

  let wasFullscreen = false;
  function updateFullscreen() {
    const active = Boolean(document.fullscreenElement) || root.classList.contains("sky-expanded");
    if (active !== wasFullscreen) globalThis.nabhastalaUsage?.record(active ? "fullscreen/enter" : "fullscreen/exit");
    wasFullscreen = active;
    const button = $("full");
    const label = active ? "Exit fullscreen" : "Fullscreen";
    button.setAttribute("aria-label", label);
    button.querySelector("span").textContent = label;
  }

  function sizeWorkspace() {
    const origin = $("sky-instrument");
    const top = document.fullscreenElement || root.classList.contains("sky-expanded")
      ? 0 : instrument.getBoundingClientRect().top + scrollY;
    origin.style.setProperty("--workspace-top", `${top}px`);
  }
  const sizeObserver = new ResizeObserver(sizeWorkspace);
  for (const element of [header, document.querySelector(".page-title"), document.querySelector(".mobile-context")]) sizeObserver.observe(element);
  window.addEventListener("resize", sizeWorkspace);
  portrait.addEventListener("change", layout);
  narrowHeader.addEventListener("change", headerLayout);
  headerLayout();
  layout();

  return {
    clock({ location, localDate, localClock, timezone, live, limits }) {
      const mode = $("clock-mode");
      mode.textContent = live ? "Live" : "Fixed time";
      mode.classList.toggle("is-live", live);
      const renderedDate = dateLabel.format(new Date(localDate + "T00:00:00Z"));
      $("date-display").textContent = renderedDate;
      $("clock-display").textContent = localClock;
      $("time-zone").textContent = `Local time (${timezone})`;
      $("context-place").textContent = location;
      $("context-date").textContent = renderedDate;
      $("context-clock").textContent = `${mode.textContent} · ${localClock} ${timezone}`;
      if (limits) {
        [date.min, date.max] = limits;
        date.disabled = false;
      }
      date.value = localDate;
    },
    fullscreen() {
      if (root.classList.contains("sky-expanded")) {
        root.classList.remove("sky-expanded");
        updateFullscreen();
        return true;
      }
      return false;
    },
    expand() {
      root.classList.add("sky-expanded");
      updateFullscreen();
    },
    updateFullscreen,
    object({ id, name, type, visibility, photo }) {
      $("mobileObject").hidden = false;
      $("mobile-object-name").textContent = name;
      $("mobile-object-status").textContent = [type, visibility].filter(Boolean).join(" · ");
      if (id === lastObject) return;
      lastObject = id;
      const thumbnail = $("mobile-thumbnail");
      if (photo) {
        const img = document.createElement("img");
        img.alt = "";
        img.src = new URL(photo, import.meta.url);
        thumbnail.replaceChildren(img);
      } else {
        const icon = $("mediaFallback").cloneNode(true);
        icon.removeAttribute("id");
        icon.removeAttribute("role");
        icon.setAttribute("aria-hidden", "true");
        icon.removeAttribute("hidden");
        thumbnail.replaceChildren(icon);
      }
    },
    select() {
      if (!portrait.matches) showPanel("object");
      else if (current === "find" && sheet.open) sheet.close();
    },
    unavailable() {
      $("mobileObject").hidden = true;
    },
  };
}
