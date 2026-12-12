import { localInstants, localTime } from "../sky/sky-time.js";

const minute = 60000;
const day = 86400000;
const cache = new Map();
const inFlight = new Map();
const CACHE_SIZE = 16;

export function record(row, fields) {
  if (
    !Array.isArray(row) || !Array.isArray(fields) ||
    row.length !== fields.length
  ) {
    throw new Error("Invalid observing data record");
  }
  return Object.fromEntries(fields.map((field, index) => [field, row[index]]));
}

export function readData(edition, filename, { reload = false } = {}) {
  if (!/^[a-z0-9.-]+$/.test(filename)) {
    throw new Error("Invalid observing data filename");
  }
  const url = new URL("data/" + filename, edition.path).href;
  if (reload) cache.delete(url);
  if (cache.has(url)) {
    const value = cache.get(url);
    cache.delete(url);
    cache.set(url, value);
    return Promise.resolve(value);
  }
  if (inFlight.has(url)) return inFlight.get(url);
  const request = (async () => {
    const response = await fetch(url, { cache: reload ? "reload" : "default" });
    if (!response.ok) {
      throw new Error(`${filename} unavailable (HTTP ${response.status})`);
    }
    let bytes = await response.arrayBuffer();
    const header = new Uint8Array(bytes, 0, Math.min(2, bytes.byteLength));
    if (header[0] === 0x1f && header[1] === 0x8b) {
      const decoded = new Blob([bytes]).stream().pipeThrough(
        new DecompressionStream("gzip"),
      );
      bytes = await new Response(decoded).arrayBuffer();
    }
    const value = JSON.parse(new TextDecoder().decode(bytes));
    cache.set(url, value);
    if (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value);
    return value;
  })().finally(() => inFlight.delete(url));
  inFlight.set(url, request);
  return request;
}

export function assertEdition(data, edition) {
  if (
    data?.schema !== 1 || data.site !== edition.site ||
    data.year !== edition.year ||
    data.timezone !== edition.zone
  ) {
    throw new Error(
      "Observing data do not match the selected location, year or schema",
    );
  }
  return data;
}

function nextDate(date, delta) {
  return new Date(Date.parse(date + "T00:00:00Z") + delta * day).toISOString()
    .slice(0, 10);
}

export function observingDate(instant, zone) {
  const local = localTime(instant, zone);
  return local.time < "12:00" ? nextDate(local.date, -1) : local.date;
}

export function nightBounds(date, zone) {
  return [
    localInstants(date, "12:00", zone)[0],
    localInstants(nextDate(date, 1), "12:00", zone)[0],
  ];
}

export function skyLink(edition, instant, object) {
  const url = new URL("sky/index.html", edition.path);
  const time = localTime(instant, edition.zone);
  const second = new Date(instant).toISOString().slice(17, 23);
  url.search = new URLSearchParams({
    date: time.date,
    time: instant % minute ? `${time.time}:${second}` : time.time,
    offset: time.offset,
    object,
    ...(Number(time.date.slice(0, 4)) !== edition.year
      ? { edition: edition.year }
      : {}),
  });
  return url.href;
}

export function listedMonth(months, day, prefix) {
  const filename = `${prefix}-${day.slice(5, 7)}.json.gz`;
  if (!Array.isArray(months) || !months.includes(filename)) {
    throw new Error("No ephemeris file for the selected month");
  }
  return filename;
}

export function interpolate(rows, fields, key, index, wrapped = false) {
  const column = fields.indexOf(key);
  if (
    !Number.isFinite(index) || index < 0 || index > rows.length - 1 ||
    column < 0
  ) return null;
  const start = Math.floor(index);
  const a = rows[start]?.[column], b = rows[Math.ceil(index)]?.[column];
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  const difference = wrapped ? ((b - a + 540) % 360) - 180 : b - a;
  return a + difference * (index - start);
}

export async function satelliteNight(edition, system, date, index = null) {
  if (Number(date.slice(0, 4)) !== edition.year) {
    throw new Error("Night outside edition");
  }
  const systems = index ??
    assertEdition(await readData(edition, "satellite-systems.json"), edition);
  const meta = systems.systems?.[system.toLowerCase()];
  if (!meta) throw new Error("Satellite system unavailable");
  const filename = listedMonth(
    meta.months,
    date,
    `satellite-${system.toLowerCase()}`,
  );
  const file = await readData(edition, filename);
  const monthStart = nightBounds(date.slice(0, 7) + "-01", edition.zone)[0];
  const [startUtc, stopUtc] = nightBounds(date, edition.zone);
  const step = file.step_seconds;
  const first = (startUtc - Date.parse(file.start_utc)) / (step * 1000);
  const count = (stopUtc - startUtc) / (step * 1000) + 1;
  if (
    Date.parse(file.start_utc) !== monthStart ||
    step !== systems.cadence_seconds ||
    !Number.isInteger(count) || count < 2 || !Number.isInteger(first) ||
    first < 0 || file.parent?.length < first + count
  ) {
    throw new Error("Satellite samples do not cover the selected night");
  }
  const slice = (rows) => rows?.slice(first, first + count);
  const moonRows = Object.fromEntries(meta.moons.map((name) => {
    const rows = slice(file.moons?.[name]);
    if (rows?.length !== count) throw new Error(`Incomplete track for ${name}`);
    return [name, rows];
  }));
  return {
    day: date,
    startUtc,
    stopUtc,
    step,
    parent: slice(file.parent),
    pf: meta.parent_fields,
    mf: meta.moon_fields,
    moonRows,
  };
}

export async function readGrs(edition) {
  const file = assertEdition(
    await readData(edition, "jupiter-grs.json.gz"),
    edition,
  );
  if (
    !Array.isArray(file.track) || !Array.isArray(file.track_fields) ||
    !Array.isArray(file.intervals) || !Array.isArray(file.events) ||
    !["spot_delta_west_deg", "east_arcsec", "north_arcsec"].every((field) =>
      file.track_fields.includes(field)
    ) || !(file.step_seconds > 0) ||
    !Number.isFinite(Date.parse(file.start_utc))
  ) {
    throw new Error("Invalid Great Red Spot track");
  }
  return file;
}

export function activeAt(interval, instant) {
  return instant >= Date.parse(interval.start_utc) &&
    instant < Date.parse(interval.end_utc);
}

export function grsAt(grs, instant, date) {
  const model = grs?.model;
  if (
    !model || instant < Date.parse(model.valid_from_utc) ||
    instant >= Date.parse(model.valid_until_utc)
  ) return { valid: false };
  const index = (instant - Date.parse(grs.start_utc)) /
    (grs.step_seconds * 1000);
  const sample = (column, angle) =>
    interpolate(grs.track, grs.track_fields, column, index, angle);
  const delta = sample("spot_delta_west_deg", true);
  const east = sample("east_arcsec");
  const north = sample("north_arcsec");
  if ([delta, east, north].some((value) => value === null)) {
    return { valid: false };
  }
  const covers = (type) =>
    grs.intervals.some((row) =>
      row.type === type && row.observing_date === date && activeAt(row, instant)
    );
  return {
    valid: true,
    delta,
    east,
    north,
    lat: model.projection_planetodetic_latitude_deg,
    facing: covers("earth_facing"),
    near: covers("near_meridian"),
  };
}

export function planetGeometry(night, instant, grs, showSpot = true) {
  const index = (instant - night.startUtc) / (night.step * 1000);
  const geometry = {};
  for (
    const field of [
      "equatorial_diameter_arcsec",
      "polar_diameter_arcsec",
      "pole_position_angle_deg",
      "observer_planetocentric_lat_deg",
      "sun_planetocentric_lat_deg",
    ]
  ) {
    geometry[field] = interpolate(
      night.parent,
      night.pf,
      field,
      index,
      field === "pole_position_angle_deg",
    );
  }
  if (grs && showSpot) {
    const spot = grsAt(grs, instant, night.day);
    if (spot.valid && spot.facing) geometry.spot = spot;
  }
  return geometry;
}
