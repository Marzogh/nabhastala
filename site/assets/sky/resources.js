import { createSky, starObject, vector } from "./astronomy.js";
import { planets } from "./sky-canvas.js";

export async function getJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Sky data unavailable: ${response.status}`);
  return response.json();
}

export const bodies = planets.map((id) => ({
  id,
  name: id,
  kind: "body",
  type: id === "Sun" ? "Star" : id === "Moon" ? "Natural satellite" : "Planet",
}));
export const direction = (az) =>
  ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(az / 45) % 8];

export function searchCatalogue(catalogue, query) {
  query = query.trim().toLowerCase();
  if (!query) return [];
  const matches = [];
  for (const object of catalogue.values()) {
    const names = [object.id, object.name, object.alias].filter(Boolean)
      .map((value) => value.toLowerCase());
    if (!names.some((name) => name.includes(query))) continue;
    const rank = names.includes(query)
      ? 0
      : names.some((name) => name.startsWith(query))
      ? 1
      : 2;
    matches.push({ object, rank });
  }
  return matches.sort((a, b) => a.rank - b.rank).slice(0, 10)
    .map(({ object }) => object);
}

export async function getSkyResources() {
  const [stellar, deepRows, media] = await Promise.all(
    ["stars.json", "deep-sky.json", "media.json"].map((path) =>
      getJson(new URL(path, import.meta.url))
    ),
  );
  const stars = stellar.stars.map(starObject);
  const deep = deepRows.map(([id, name, type, ra, dec, mag, alias]) => ({
    id,
    name,
    type,
    vector: vector(ra, dec),
    mag,
    alias,
    kind: "deep",
  }));
  return {
    stars,
    deep,
    media,
    figureStars: stellar.figureStars.map(starObject),
    constellations: stellar.constellations,
    chartColours: stellar.colourIndex,
    colourIndex: { ...stellar.additionalColourIndex, ...stellar.colourIndex },
    catalogue: new Map([...bodies, ...stars, ...deep].map((o) => [o.id, o])),
  };
}

export async function loadSkyEdition(path, year, zone) {
  const [ephemeris, orientation] = await Promise.all([
    getJson(new URL("assets/data/sky-data.json", path)),
    getJson(new URL(`orientation-${year}.json`, import.meta.url)),
  ]);
  if (
    !ephemeris.start || ephemeris.year !== year || ephemeris.timezone !== zone
  ) {
    throw new Error("Incomplete sky data");
  }
  return {
    year,
    path,
    events: null,
    localStop: Date.parse(ephemeris.localStop),
    model: createSky(ephemeris, orientation),
  };
}
