export async function readEditions(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("Edition catalogue unavailable");
  return response.json();
}

export function setOptions(select, choices, selected) {
  const values = choices.map((
    [value, label],
  ) => [String(value), String(label)]);
  if (
    select.options.length !== values.length ||
    values.some(([value, label], i) =>
      select.options[i].value !== value || select.options[i].text !== label
    )
  ) {
    select.replaceChildren(
      ...values.map(([value, label]) => new Option(label, value)),
    );
  }
  select.value = String(selected);
}

async function enableNavigation(controls) {
  const { site, month, view, editionCatalog } = controls.dataset;
  const year = Number(controls.dataset.year);
  const url = new URL(editionCatalog, location.href);
  const editions = await readEditions(url);
  const resolve = (entry) =>
    month ? entry.months[month] : view === "sky" ? entry.sky?.url : entry[view];
  const years = editions.filter((entry) =>
    entry.site === site && resolve(entry)
  );
  const locations = editions.filter((entry) =>
    entry.year === year && resolve(entry)
  );
  if (!years.length || !locations.length) return;

  const yearSelect = controls.querySelector("[data-edition-year]");
  const siteSelect = controls.querySelector("[data-edition-site]");
  function open(edition) {
    const path = edition && resolve(edition);
    if (!path) return;
    const here = new URL(location.href);
    const target = new URL(path, url);
    if (controls.dataset.selectedDate) {
      here.searchParams.set("date", controls.dataset.selectedDate);
    }
    for (const [key, value] of here.searchParams) {
      if (key === "at" && (edition.site !== site || edition.year !== year)) {
        continue;
      }
      if (
        key === "date" && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
        edition.year !== year
      ) {
        const only = value.slice(5, 7);
        const last = new Date(Date.UTC(edition.year, Number(only), 0))
          .getUTCDate();
        const day = Math.min(Number(value.slice(-2)), last);
        target.searchParams.set(
          key,
          `${edition.year}-${only}-${String(day).padStart(2, "0")}`,
        );
      } else target.searchParams.set(key, value);
    }
    target.hash = here.hash;
    globalThis.nabhastalaUsage?.record("switch/" + edition.site.replaceAll("_", "-") + "/" + edition.year);
    location.assign(target);
  }

  if (month) {
    for (const anchor of controls.querySelectorAll("[data-adjacent-month]")) {
      const adjacent = new Date(
        Date.UTC(
          year,
          Number(month) - 1 + Number(anchor.dataset.adjacentMonth),
          1,
        ),
      );
      const match = editions.find((entry) =>
        entry.site === site && entry.year === adjacent.getUTCFullYear()
      );
      const path = match
        ?.months[String(adjacent.getUTCMonth() + 1).padStart(2, "0")];
      if (path) {
        anchor.href = new URL(path, url);
      }
      anchor.hidden = !path;
    }
  }

  const picker = controls.querySelector("details");
  if (picker) {
    const summary = picker.querySelector("summary");
    function addChoices(container, entries, key, current) {
      for (const entry of entries) {
        const choice = document.createElement("button");
        choice.type = "button";
        choice.textContent = key === "site" ? entry.name : entry.year;
        choice.value = entry[key];
        const selected = entry[key] === current;
        choice.setAttribute("aria-pressed", String(selected));
        choice.addEventListener("click", () => {
          picker.open = false;
          summary.focus();
          if (!selected) open(entry);
        });
        container.append(choice);
      }
    }
    addChoices(picker.querySelector("[data-location-options]"), locations, "site", site);
    addChoices(picker.querySelector("[data-year-options]"), years, "year", year);
    picker.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && picker.open) {
        picker.open = false;
        summary.focus();
      }
    });
    const dismiss = (event) => {
      if (!picker.contains(event.target)) picker.open = false;
    };
    document.addEventListener("click", dismiss);
    document.addEventListener("focusin", dismiss);
    controls.querySelector(".edition-fallback").hidden = true;
    picker.hidden = false;
    return;
  }

  setOptions(yearSelect, years.map((entry) => [entry.year, entry.year]), year);
  setOptions(
    siteSelect,
    locations.map((entry) => [entry.site, entry.name]),
    site,
  );
  yearSelect.disabled = years.length < 2;
  siteSelect.disabled = locations.length < 2;
  yearSelect.addEventListener(
    "change",
    () => open(years.find((entry) => entry.year === Number(yearSelect.value))),
  );
  siteSelect.addEventListener(
    "change",
    () => open(locations.find((entry) => entry.site === siteSelect.value)),
  );
  controls.querySelector(".edition-fallback").hidden = years.length > 1 ||
    locations.length > 1;
}

// Planner views keep their edition in the URL and choose a local observing
// evening within it. Feed the date to the adjacent planner and month links.
export function updatePlannerLinks(date) {
  const controls = document.querySelector(".edition-controls");
  const year = controls.dataset.year;
  const monthLink = document.querySelector(
    '.site-nav [data-view-link="months"]',
  );
  if (date.slice(0, 4) === year && monthLink) {
    monthLink.href = new URL(
      `../months/${date.slice(5, 7)}.html`,
      location.href,
    );
  }
  for (const view of ["planetary", "galacticCentre"]) {
    const anchor = document.querySelector(
      `.site-nav [data-view-link="${view}"][href]`,
    );
    if (!anchor || anchor.getAttribute("aria-current") === "page") continue;
    const target = new URL(anchor.href);
    target.searchParams.set("date", date);
    anchor.href = target;
  }
  // The edition chooser uses this date even before the planner writes its URL.
  controls.dataset.selectedDate = date;
}

const controls = document.querySelector(".edition-controls");
if (controls) enableNavigation(controls).catch(console.error);
