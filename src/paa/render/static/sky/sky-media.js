import { observingDate, planetGeometry, readGrs, satelliteNight } from "../planetary/data.js";
import { getProfiles, planetTextureURL } from "../planetary/renderer.js";

const $ = (id) => document.getElementById(id);
let iconSerial = 0;
const NS = "http://www.w3.org/2000/svg";
function makeSvg(tag, attributes, parent) {
  const element = document.createElementNS(NS, tag);
  for (const [name, value] of Object.entries(attributes)) {
    element.setAttribute(name, value);
  }
  parent.append(element);
  return element;
}

function drawTypeIcon(o, svg, colourIndex) {
  const id = "icon" + (++iconSerial), defs = makeSvg("defs", {}, svg);
  const radial = (suffix, stops) => {
    let g = makeSvg("radialGradient", { id: id + suffix }, defs);
    for (let [offset, color, opacity] of stops) {
      makeSvg(
        "stop",
        { offset, "stop-color": color, "stop-opacity": opacity },
        g,
      );
    }
    return "url(#" + id + suffix + ")";
  };
  svg.setAttribute("viewBox", "0 0 120 120");
  svg.setAttribute(
    "aria-label",
    o.kind === "star"
      ? "Illustrative stellar symbol"
      : "Illustrative " + o.type + " symbol",
  );
  const circle = (cx, cy, r, fill, opacity = 1) =>
    makeSvg("circle", { cx, cy, r, fill, opacity }, svg);
  const rnd = (() => {
    let seed = 5381;
    for (let c of o.id) seed = (Math.imul(seed, 33) ^ c.charCodeAt(0)) >>> 0;
    return () => {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      return seed / 4294967296;
    };
  })();
  if (o.kind === "star") {
    let tint = colourIndex[o.hip] === undefined
      ? "#d4dbe3"
      : stellarColour(colourIndex[o.hip]);
    let glow = radial("glow", [["0%", "#fff", 1], ["30%", tint, .9], [
      "61%",
      tint,
      .22,
    ], ["100%", tint, 0]]);
    circle(60, 60, 43, glow);
    makeSvg("path", {
      d: "M60 9 Q64 48 72 53 L110 60 Q68 65 65 73 L60 111 Q55 73 48 66 L10 60 Q49 55 55 48 Z",
      fill: tint,
      opacity: .7,
    }, svg);
    circle(60, 60, 15, tint);
    circle(60, 60, 8, "#fffdf4");
  } else if (o.type.toLowerCase().includes("galaxy")) {
    let g = makeSvg("g", { transform: "rotate(-28 60 60)" }, svg);
    let core = radial("core", [["0%", "#fff4cf", 1], ["25%", "#e0c29d", .85], [
      "64%",
      "#9b9fd1",
      .42,
    ], ["100%", "#7187bd", 0]]);
    makeSvg("ellipse", { cx: 60, cy: 60, rx: 55, ry: 27, fill: core }, g);
    for (
      let j = 0;
      j <
        (o.type === "Elliptical galaxy"
          ? 0
          : o.type === "Irregular galaxy"
          ? 1
          : 2);
      j++
    ) {
      let d = "";
      for (let i = 0; i < 90; i++) {
        let t = i / 89 * 4.8, r = 4 + 9 * t, a = t + j * Math.PI;
        d += (i ? " L" : "M") + (60 + r * Math.cos(a)).toFixed(1) + " " +
          (60 + .48 * r * Math.sin(a)).toFixed(1);
      }
      makeSvg("path", {
        d,
        fill: "none",
        stroke: "#a6a9d4",
        "stroke-width": 4,
        "stroke-linecap": "round",
        opacity: .75,
      }, g);
    }
    makeSvg("ellipse", { cx: 60, cy: 60, rx: 13, ry: 7, fill: "#fff0cf" }, g);
  } else if (o.type.includes("cluster") || o.type === "Asterism") {
    let glob = o.type.startsWith("Globular"), n = glob ? 118 : 24;
    if (glob) {
      circle(
        60,
        60,
        42,
        radial("cluster", [["0%", "#f2d3a1", .55], ["100%", "#e3bc8d", 0]]),
      );
    }
    for (let i = 0; i < n; i++) {
      let a = rnd() * Math.PI * 2,
        r = (glob ? Math.pow(rnd(), 1.7) : Math.sqrt(rnd())) * 46;
      let x = 60 + Math.cos(a) * r, y = 60 + Math.sin(a) * r;
      circle(
        x,
        y,
        glob ? 0.7 + rnd() * 1.65 : 1.2 + rnd() * 2.8,
        i % 5 === 0 ? "#b8d5ff" : i % 3 === 0 ? "#e4b878" : "#fff0cd",
        .8 + rnd() * .2,
      );
    }
  } else {
    let cols = o.type === "Planetary nebula"
      ? ["#6dbdca", "#80b0ed"]
      : o.type === "Supernova remnant"
      ? ["#ec8d70", "#be9ad6"]
      : o.type === "Reflection nebula"
      ? ["#7da8df", "#b5d9ee"]
      : ["#db8caa", "#9d99d9"];
    for (let i = 0; i < 16; i++) {
      let a = rnd() * Math.PI * 2,
        r = 10 + rnd() * 27,
        rx = 12 + rnd() * 18,
        ry = 8 + rnd() * 16,
        fill = radial("cloud" + i, [["0%", cols[i % 2], .72], [
          "65%",
          cols[i % 2],
          .32,
        ], ["100%", cols[i % 2], 0]]);
      makeSvg("ellipse", {
        cx: 60 + r * Math.cos(a),
        cy: 60 + r * Math.sin(a),
        rx,
        ry,
        fill,
        transform: `rotate(${rnd() * 180} ${60 + r * Math.cos(a)} ${
          60 + r * Math.sin(a)
        })`,
      }, svg);
    }
    if (o.type === "Planetary nebula") {
      makeSvg("ellipse", {
        cx: 60,
        cy: 60,
        rx: 35,
        ry: 27,
        fill: "none",
        stroke: "#8ccdd8",
        "stroke-width": 5,
        opacity: .65,
      }, svg);
      circle(60, 60, 3, "#fff9ed");
    } else {for (let i = 0; i < 6; i++) {
        circle(
          31 + rnd() * 59,
          31 + rnd() * 59,
          .9 + rnd() * 1.3,
          "#fff5e5",
          .8,
        );
      }}
  }
}
export function stellarColour(bv) {
  if (bv < -0.1) return "#a9c9fb";
  if (bv < 0.25) return "#cbdcff";
  if (bv < 0.5) return "#fff6e5";
  if (bv < 0.85) return "#ffe2af";
  if (bv < 1.35) return "#efbc80";
  return "#e99565";
}

let displayed;
let solarTimer;

function stopSolarImage() {
  clearInterval(solarTimer);
  const live = $("solarLive");
  live.onload = live.onerror = null;
  live.hidden = true;
  live.removeAttribute("src");
  $("solarImageLabel").hidden = true;
}

function showSolarImage(archive, photo) {
  const live = $("solarLive");
  const label = $("solarImageLabel");
  const archiveDate = new Intl.DateTimeFormat("en-AU", {
    dateStyle: "long",
    timeZone: "UTC",
  }).format(new Date(photo.observedAt));
  function setCurrentImage(latest) {
    if (displayed !== "Sun") return;
    live.hidden = !latest;
    archive.hidden = latest;
    label.textContent = latest
      ? "Latest NASA SDO image"
      : `NASA SDO archive · ${archiveDate}`;
    label.hidden = false;
  }
  setCurrentImage(false);
  live.onload = () => setCurrentImage(true);
  live.onerror = () => setCurrentImage(false);
  live.src = photo.live;
  solarTimer = setInterval(() => {
    if (document.hidden) return;
    const url = new URL(photo.live);
    url.searchParams.set("refresh", Date.now());
    live.src = url;
  }, 5 * 60 * 1000);
}

let portraitVersion = 0;
let portraitKey;

export function clearPlanetPortrait() {
  portraitVersion++;
  portraitKey = null;
  const portrait = $("planetPortrait");
  portrait.hidden = true;
  portrait.removeAttribute("src");
  $("planetImageLabel").hidden = true;
  if (["Jupiter", "Saturn"].includes(displayed)) {
    $("mediaImage").hidden = false;
    $("planetImageLabel").textContent = "Archival image";
    $("planetImageLabel").hidden = false;
  }
}

async function updatePlanetPortrait(name, edition, instant, isCurrent) {
  const key = edition && `${name}/${edition.site}/${edition.year}/${instant}`;
  if (!key || key === portraitKey) return;
  clearPlanetPortrait();
  portraitKey = key;
  const version = portraitVersion;
  try {
    const day = observingDate(instant, edition.zone);
    const [night, profiles, grs] = await Promise.all([
      satelliteNight(edition, name, day),
      getProfiles(),
      name === "Jupiter" ? readGrs(edition).catch(() => null) : null,
    ]);
    if (version !== portraitVersion || !isCurrent()) return;
    const geometry = planetGeometry(night, instant, grs);
    const url = planetTextureURL(name, geometry, profiles);
    const portrait = $("planetPortrait");
    portrait.src = url;
    await portrait.decode();
    if (version !== portraitVersion || !isCurrent()) return;
    portrait.alt = name + ", simulated view at the selected time";
    portrait.hidden = false;
    $("mediaImage").hidden = true;
    $("planetImageLabel").textContent = "Simulated view at the selected time";
  } catch {
    // The existing archival photograph stays visible if the portrait cannot be calculated.
  }
}

export function showObjectMedia(object, media, colourIndex, context) {
  const dynamic = ["Jupiter", "Saturn"].includes(object.id);
  if (object.id !== displayed) {
    if (displayed === "Sun") stopSolarImage();
    displayed = object.id;
    clearPlanetPortrait();
    const vector = $("mediaFallback"), image = $("mediaImage");
    vector.replaceChildren();
    const photo = media[object.id];
    if (photo) {
      vector.setAttribute("hidden", "");
      image.src = new URL(photo.local, import.meta.url);
      image.alt = object.name + ", archival image";
      image.hidden = false;
      if (object.id === "Sun") showSolarImage(image, photo);
    } else {
      image.hidden = true;
      image.removeAttribute("src");
      vector.removeAttribute("hidden");
      drawTypeIcon(object, vector, colourIndex);
    }
  }
  if (dynamic && context?.edition) {
    updatePlanetPortrait(object.id, context.edition, context.instant, context.isCurrent);
  } else if (dynamic && portraitKey) {
    clearPlanetPortrait();
  }
}

export function listMediaCredits(media) {
  for (const [name, entry] of Object.entries(media)) {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = entry.source || entry.src;
    link.textContent = name;
    item.append(
      link,
      document.createTextNode(entry.credit ? " · " + entry.credit : ""),
    );
    $("mediaCredits").append(item);
  }
}
