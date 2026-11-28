export async function readEditions(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("Edition catalogue unavailable");
  return response.json();
}

export function setOptions(select, choices, selected) {
  const values = choices.map(([value, label]) => [String(value), String(label)]);
  if (
    select.options.length !== values.length ||
    values.some(([value, label], i) =>
      select.options[i].value !== value || select.options[i].text !== label
    )
  ) {
    select.replaceChildren(...values.map(([value, label]) => new Option(label, value)));
  }
  select.value = String(selected);
}

async function enableNavigation(controls) {
  const { site, month, view, editionCatalog } = controls.dataset;
  const year = Number(controls.dataset.year);
  const url = new URL(editionCatalog, location.href);
  const editions = await readEditions(url);
  const years = editions.filter((entry) => entry.site === site);
  const locations = editions.filter((entry) => entry.year === year);
  if (!years.length || !locations.length) return;

  const yearSelect = controls.querySelector("[data-edition-year]");
  const siteSelect = controls.querySelector("[data-edition-site]");
  function open(edition) {
    const path = (month ? edition.months[month] : edition[view]) || edition.annual;
    location.assign(new URL(path, url));
  }

  setOptions(yearSelect, years.map((entry) => [entry.year, entry.year]), year);
  setOptions(siteSelect, locations.map((entry) => [entry.site, entry.name]), site);
  yearSelect.disabled = years.length < 2;
  siteSelect.disabled = locations.length < 2;
  yearSelect.addEventListener("change", () =>
    open(years.find((entry) => entry.year === Number(yearSelect.value)))
  );
  siteSelect.addEventListener("change", () =>
    open(locations.find((entry) => entry.site === siteSelect.value))
  );
  controls.querySelector(".edition-fallback").hidden = years.length > 1;
}

const controls = document.querySelector(".edition-controls");
if (controls) enableNavigation(controls).catch(console.error);
