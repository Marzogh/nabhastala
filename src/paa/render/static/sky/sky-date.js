import { setOptions } from "../edition-nav.js";
import { localTime } from "./sky-time.js";

const monthNames = Array.from({ length: 12 }, (_, index) =>
  new Intl.DateTimeFormat("en", { month: "short", timeZone: "UTC" })
    .format(Date.UTC(2000, index, 1))
);

const pad = (number) => String(number).padStart(2, "0");
const sequence = (first, last) => Array.from({ length: last - first + 1 }, (_, i) => i + first);
const clamp = (value, first, last) => Math.min(last, Math.max(first, value));

export function createDatePicker(inputs, editions, sites) {
  const bySite = new Map();
  for (const { site, year, sky } of editions) {
    if (!sky || !sites.has(site)) continue;
    const zone = sites.get(site).zone;
    const start = Date.parse(sky.start);
    const stop = Date.parse(sky.stop);
    if (!(start < stop)) continue;
    if (!bySite.has(site)) bySite.set(site, new Map());
    bySite.get(site).set(year, {
      year, start, stop, paddingStop: Date.parse(sky.paddingStop),
      first: localTime(start, zone).date,
      last: localTime(stop - 1, zone).date,
    });
  }

  let currentSite;
  let day = 1;
  const range = (site, year) => bySite.get(site)?.get(year);
  const value = () => [inputs.year.value, inputs.month.value, inputs.day.value].join("-");

  function show(site, date, boundary = false) {
    currentSite = site;
    const [year, month, dateDay] = date.split("-").map(Number);
    const bounds = range(site, year) ?? (boundary ? { first: date, last: date } : null);
    if (!bounds) return;
    const [, firstMonth, firstDay] = bounds.first.split("-").map(Number);
    const [, lastMonth, lastDay] = bounds.last.split("-").map(Number);
    const selectedMonth = clamp(month, firstMonth, lastMonth);
    const first = selectedMonth === firstMonth ? firstDay : 1;
    const last = selectedMonth === lastMonth
      ? lastDay : new Date(Date.UTC(year, selectedMonth, 0)).getUTCDate();
    day = clamp(dateDay, first, last);
    const years = [...new Set([...bySite.get(site).keys(), year])].sort((a, b) => a - b);
    setOptions(inputs.year, years.map((year) => [year, year]), year);
    setOptions(inputs.month, sequence(firstMonth, lastMonth).map((month) =>
      [pad(month), monthNames[month - 1]]), pad(selectedMonth));
    setOptions(inputs.day, sequence(first, last).map((day) => [pad(day), day]), pad(day));
    for (const input of Object.values(inputs)) input.disabled = input.options.length < 2;
  }

  function onChange(callback) {
    for (const [unit, input] of Object.entries(inputs)) {
      input.addEventListener("change", () => {
        if (unit === "day") day = Number(input.value);
        show(currentSite, [inputs.year.value, inputs.month.value, pad(day)].join("-"));
        callback();
      });
    }
  }

  function supports(site, time) {
    if (!Number.isFinite(time) || !bySite.has(site)) return false;
    const year = Number(localTime(time, sites.get(site).zone).date.slice(0, 4));
    const bounds = range(site, year);
    return Boolean(bounds && time >= bounds.start && time < bounds.stop);
  }

  function closest(site, year, time) {
    const bounds = range(site, year) ?? [...bySite.get(site).values()].reduce((a, b) =>
      Math.abs(a.year - year) <= Math.abs(b.year - year) ? a : b
    );
    return clamp(time, bounds.start, bounds.stop - 1);
  }

  function limits(site) {
    const available = [...(bySite.get(site)?.values() ?? [])].sort((a, b) => a.year - b.year);
    return available.length ? [available[0].first, available.at(-1).last] : null;
  }

  return { show, onChange, value, supports, closest, range, limits, hasSite: (site) => bySite.has(site) };
}
