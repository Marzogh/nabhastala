import {
  clamp,
  cross,
  deg,
  dot,
  equatorial,
  rad,
  unit,
  vector,
  wrap,
} from "./astronomy.js";
import { legibleInk } from "./sky-colour.js";
import { stellarColour } from "./sky-media.js";
const planetColors = {
  Sun: "#e9b64c",
  Moon: "#c8c7b9",
  Mercury: "#a9a19c",
  Venus: "#e6bf77",
  Mars: "#d87c62",
  Jupiter: "#cba17d",
  Saturn: "#d9b66b",
  Uranus: "#73bdc3",
  Neptune: "#599ae6",
};
const planets = Object.keys(planetColors);
export { planetColors, planets };

export function skyCondition(sun) {
  if (sun >= 0) return "Daylight";
  if (sun >= -6) return "Civil twilight";
  if (sun >= -12) return "Nautical twilight";
  if (sun >= -18) return "Astronomical twilight";
  return "Astronomical darkness";
}
function project(p, C, R) {
  let d = R * (90 - p.alt) / 90, a = rad(p.az);
  return { x: C - d * Math.sin(a), y: C - d * Math.cos(a) };
}
function slerp(a, b, f) {
  let dot = clamp(a[0] * b[0] + a[1] * b[1] + a[2] * b[2], -1, 1),
    ang = Math.acos(dot),
    s = Math.sin(ang);
  if (s < 1e-7) return unit(a.map((v, i) => v * (1 - f) + b[i] * f));
  let k = Math.sin((1 - f) * ang) / s, l = Math.sin(f * ang) / s;
  return a.map((v, i) => v * k + b[i] * l);
}
let mwSurvey = null,
  mwCacheKey = "",
  mwCanvas = document.createElement("canvas");
mwCanvas.width = mwCanvas.height = 480;
function renderMilky(c, C, R, sun, printing, time, site, frame, size) {
  if (printing || sun >= -6 || !mwSurvey) return;
  let key = [time, site, sun, size].join("|");
  if (mwCacheKey !== key) {
    if (mwCanvas.width !== size) mwCanvas.width = mwCanvas.height = size;
    let mc = mwCanvas.getContext("2d"),
      n = mwCanvas.width,
      im = mc.createImageData(n, n),
      a = im.data;
    const N = frame.rotate(vector(192.85948, 27.12825));
    const G = frame.rotate(vector(266.4051, -28.936175));
    const Y = unit(cross(N, G)), X = unit(cross(Y, N));
    const [z, north, east] = frame.basis;
    let visibility = sun < -18 ? 1 : clamp((-sun - 6) / 12, 0, 1);
    let coeff = [X, Y, N].map((g) => [dot(g, z), dot(g, north), dot(g, east)]);
    let source = mwSurvey, sw = source.width, sh = source.height;
    for (let iy = 0; iy < n; iy++) {
      for (let ix = 0; ix < n; ix++) {
        let dx = (ix + .5 - n / 2) / (n / 2),
          dy = (iy + .5 - n / 2) / (n / 2),
          r = Math.hypot(dx, dy);
        if (r > 1) continue;
        let h = (1 - r) * Math.PI / 2,
          zh = Math.sin(h),
          ch = Math.cos(h),
          nn = r ? (-dy / r) * ch : 0,
          ee = r ? (-dx / r) * ch : 0;
        let gx = coeff[0][0] * zh + coeff[0][1] * nn + coeff[0][2] * ee,
          gy = coeff[1][0] * zh + coeff[1][1] * nn + coeff[1][2] * ee,
          gz = coeff[2][0] * zh + coeff[2][1] * nn + coeff[2][2] * ee;
        let lon = Math.atan2(gy, gx), bl = Math.asin(clamp(gz, -1, 1));
        let sx = ((.5 - lon / (2 * Math.PI)) * sw + sw) % sw,
          sy = clamp((.5 - bl / Math.PI) * sh, 0, sh - 1),
          i = (iy * n + ix) * 4;
        let x0 = Math.floor(sx),
          x1 = (x0 + 1) % sw,
          y0 = Math.floor(sy),
          y1 = Math.min(sh - 1, y0 + 1),
          fx = sx - x0,
          fy = sy - y0;
        for (let k = 0; k < 3; k++) {
          let p00 = source.data[(y0 * sw + x0) * 4 + k],
            p10 = source.data[(y0 * sw + x1) * 4 + k],
            p01 = source.data[(y1 * sw + x0) * 4 + k],
            p11 = source.data[(y1 * sw + x1) * 4 + k];
          let v = (p00 * (1 - fx) + p10 * fx) * (1 - fy) +
            (p01 * (1 - fx) + p11 * fx) * fy;
          a[i + k] = Math.round(Math.max(0, v - 5));
        }
        a[i + 3] = Math.round(visibility * 190);
      }
    }
    mc.putImageData(im, 0, 0);
    mwCacheKey = key;
  }
  c.save();
  c.globalCompositeOperation = "screen";
  c.drawImage(mwCanvas, C - R, C - R, R * 2, R * 2);
  c.restore();
}
export function drawChart(
  {
    canvas,
    options,
    skyModel,
    site,
    time,
    objects,
    stars,
    figureStars,
    deep,
    constellations,
    selected,
    printing,
    colourIndex,
    view,
  },
) {
  const w = Math.max(
      options.compact ? 1 : 280,
      options.width ?? canvas.getBoundingClientRect().width,
    ),
    dpr = printing ? 2 : Math.min(3, globalThis.devicePixelRatio || 1);
  const pixels = Math.round(w * dpr);
  if (canvas.width !== pixels || canvas.height !== pixels) {
    canvas.width = pixels;
    canvas.height = pixels;
  }
  let c = canvas.getContext("2d");
  c.save();
  c.setTransform(canvas.width / 800, 0, 0, canvas.height / 800, 0, 0);
  const position = skyModel.position, frame = skyModel.frame(time);
  let C = 400,
    R = 337,
    style = getComputedStyle(document.documentElement),
    color = (k) => style.getPropertyValue("--" + k).trim(),
    sun = position(objects.find((o) => o.id === "Sun"), time).alt; // The celestial palette depends only on solar altitude, never the interface theme.
  const sky = printing
    ? "#fff"
    : sun >= 0
    ? options.darkField ? "#263c55" : "#d8e8ed"
    : sun >= -6
    ? "#526b83"
    : sun >= -12
    ? "#263c55"
    : sun >= -18
    ? "#12253a"
    : "#060e1a";
  const textInk = (colour) => legibleInk(colour, sky, 4.5);
  const lineInk = (colour, opacity = 1) => legibleInk(colour, sky, 3, opacity);
  const day = sun >= 0 && !printing && !options.darkField,
    ink = printing ? "#111" : color("ink"),
    field = printing ? "#777" : day ? "#5c6c75" : "#a1b4c8",
    bright = textInk(printing ? "#111" : day ? "#263c49" : "#f8efe0"),
    line = lineInk(printing ? "#777" : day ? "#728577" : "#718da6", .82),
    grid = lineInk(printing ? "#aaa" : day ? "#82969e" : "#69859e"),
    gridLabel = textInk(grid),
    constLabel = textInk(printing ? "#333" : day ? "#405b51" : "#92bbd7"),
    selection = textInk(printing ? "#111" : day ? "#955039" : "#efc47d"),
    deepInk = textInk(printing ? "#111" : day ? "#586a36" : "#b5c892"),
    outerGrid = printing ? "#aaa" : color("ink-soft");
  c.clearRect(0, 0, 800, 800);
  c.fillStyle = printing ? "#fff" : color("paper");
  c.fillRect(0, 0, 800, 800);
  if (view && !printing) {
    c.translate(view.x, view.y);
    c.scale(view.scale, view.scale);
  }
  c.beginPath();
  c.arc(C, C, R, 0, Math.PI * 2);
  c.fillStyle = sky;
  c.fill();
  c.save();
  c.clip();
  const coords = new Map(
    [...stars, ...figureStars].map((
      star,
    ) => [star.hip, skyModel.position(star, time)]),
  );
  const horizon = (eq) => frame.horizontal(vector(eq.ra, eq.dec));
  function curve(fn, step = 3) {
    c.beginPath();
    let pen = false;
    for (let a = 0; a <= 360; a += step) {
      let p = horizon(fn(a));
      if (p.alt < 0) {
        pen = false;
        continue;
      }
      let pt = project(p, C, R);
      if (pen) c.lineTo(pt.x, pt.y);
      else c.moveTo(pt.x, pt.y);
      pen = true;
    }
    c.stroke();
  }
  function segment(a, b) {
    let v = vector(a.ra, a.dec), u = vector(b.ra, b.dec);
    let angle = deg(
        Math.acos(clamp(v.reduce((sum, x, i) => sum + x * u[i], 0), -1, 1)),
      ),
      n = Math.max(2, Math.ceil(angle / 1.2));
    let prev = null, pen = false;
    c.beginPath();
    for (let i = 0; i <= n; i++) {
      let f = i / n, p = horizon(equatorial(slerp(v, u, f)));
      if (prev && (p.alt >= 0) !== (prev.p.alt >= 0)) {
        let l = prev.f, r = f, sign = prev.p.alt >= 0;
        for (let j = 0; j < 13; j++) {
          let m = (l + r) / 2;
          if ((horizon(equatorial(slerp(v, u, m))).alt >= 0) === sign) l = m;
          else r = m;
        }
        let boundary = horizon(equatorial(slerp(v, u, (l + r) / 2))),
          q = project({ ...boundary, alt: 0 }, C, R);
        if (sign) {
          c.lineTo(q.x, q.y);
          pen = false;
        } else {
          c.moveTo(q.x, q.y);
          pen = true;
        }
      }
      if (p.alt >= 0) {
        let q = project(p, C, R);
        if (pen) c.lineTo(q.x, q.y);
        else c.moveTo(q.x, q.y);
        pen = true;
      } else pen = false;
      prev = { p, f };
    }
    c.stroke();
  }
  if (options.milky) {
    renderMilky(
      c,
      C,
      R,
      sun,
      printing,
      time,
      site,
      frame,
      options.compact ? 240 : 480,
    );
  }
  if (options.grid) {
    c.strokeStyle = grid;
    c.lineWidth = .9;
    c.setLineDash([2, 5]);
    for (let r of [R / 3, R * 2 / 3]) {
      c.beginPath();
      c.arc(C, C, r, 0, 2 * Math.PI);
      c.stroke();
    }
    c.setLineDash([]);
  }
  if (options.equator) {
    c.strokeStyle = lineInk(printing ? "#666" : day ? "#407b85" : "#75aab6");
    c.lineWidth = 1.2;
    c.setLineDash([5, 4]);
    curve((a) => ({ ra: a, dec: 0 }), 1);
    c.setLineDash([]);
  }
  if (options.ecliptic) {
    c.strokeStyle = lineInk(printing ? "#444" : day ? "#a36528" : "#e5ba68");
    c.lineWidth = 1.25;
    c.setLineDash([6, 4]);
    curve(
      (a) => ({
        ra: wrap(
          deg(
            Math.atan2(
              Math.sin(rad(a)) * Math.cos(rad(23.436)),
              Math.cos(rad(a)),
            ),
          ),
        ),
        dec: deg(Math.asin(Math.sin(rad(a)) * Math.sin(rad(23.436)))),
      }),
      1,
    );
    c.setLineDash([]);
  }
  let constellationLabels = [];
  c.strokeStyle = line;
  c.lineWidth = .85;
  c.globalAlpha = .82;
  for (let [, name, pairs] of constellations) {
    let seen = new Set(), points = [];
    for (let [a, b] of pairs) {
      let A = coords.get(a), B = coords.get(b);
      if (!A || !B || a === b) continue;
      if (options.lines) segment(A, B);
      for (let [id, v] of [[a, A], [b, B]]) {
        if (v.alt >= 3 && !seen.has(id)) {
          seen.add(id);
          points.push(project(v, C, R));
        }
      }
    }
    if (points.length >= 2) {
      let x = points.reduce((s, p) => s + p.x, 0) / points.length,
        y = points.reduce((s, p) => s + p.y, 0) / points.length;
      constellationLabels.push({ name, x, y, count: points.length });
    }
  }
  c.globalAlpha = 1;
  let labels = [], hits = [], markBounds = [];
  let mag = options.magnitude;
  const size = (m) => clamp(4.7 * Math.pow(10, -.17 * m), .55, 8);
  function dot(x, y, r, col) {
    c.beginPath();
    c.arc(x, y, r, 0, Math.PI * 2);
    c.fillStyle = col;
    c.fill();
  }
  for (let s of stars) {
    let p = coords.get(s.hip);
    if (p.alt < 0 || (s.mag > mag && s.id !== selected)) continue;
    let q = project(p, C, R), r = size(s.mag);
    c.globalAlpha = s.mag > 4.5 ? .64 : s.mag > 3 ? .78 : 1;
    dot(
      q.x,
      q.y,
      r,
      !day && !printing && colourIndex[s.hip] !== undefined
        ? stellarColour(colourIndex[s.hip])
        : s.mag < 2.8
        ? bright
        : field,
    );
    c.globalAlpha = 1;
    if (r >= 2.5) {
      markBounds.push({
        x: q.x - r - 1,
        y: q.y - r - 1,
        w: 2 * r + 2,
        h: 2 * r + 2,
      });
    }
    hits.push({ ...q, r, o: s, p });
    if (options.stars && s.named && s.mag <= 1.8) {
      labels.push({
        ...q,
        text: s.name,
        color: bright,
        font: "12px Atkinson, system-ui",
        priority: 30 - s.mag,
        r,
      });
    }
  }
  if (options.deep) {
    for (let o of deep) {
      if (
        o.id !== selected &&
        (!Number.isFinite(o.mag) || o.mag > options.deepMagnitude)
      ) continue;
      let p = position(o, time);
      if (p.alt < 0) continue;
      let q = project(p, C, R);
      c.strokeStyle = deepInk;
      c.lineWidth = 1.2;
      c.beginPath();
      if (o.type.toLowerCase().includes("galaxy")) {
        c.ellipse(q.x, q.y, 6, 3.6, -.5, 0, Math.PI * 2);
      } else if (o.type.includes("cluster")) {
        c.arc(q.x, q.y, 5, 0, 2 * Math.PI);
        c.setLineDash([1, 2]);
      } else c.rect(q.x - 4, q.y - 4, 8, 8);
      c.stroke();
      c.setLineDash([]);
      hits.push({ ...q, r: 6, o, p });
      markBounds.push({ x: q.x - 7, y: q.y - 7, w: 14, h: 14 });
      labels.push({
        ...q,
        text: o.id,
        color: c.strokeStyle,
        font: "11px Atkinson, system-ui",
        priority: 45,
        r: 6,
      });
    }
  }
  for (let name of planets) {
    if (!options.planets && !["Sun", "Moon"].includes(name)) continue;
    let o = objects.find((x) => x.id === name), p = position(o, time);
    if (p.alt < 0) continue;
    let q = project(p, C, R),
      r = name === "Sun" ? 8 : name === "Moon" ? 7 : 5.3,
      pc = printing ? "#111" : planetColors[name],
      outline = lineInk(pc);
    dot(q.x, q.y, r, pc);
    c.strokeStyle = printing || outline !== pc ? outline : sky;
    c.lineWidth = 1;
    c.beginPath();
    c.arc(q.x, q.y, r, 0, Math.PI * 2);
    c.stroke();
    if (name === "Saturn") {
      c.strokeStyle = outline;
      c.lineWidth = 1;
      c.beginPath();
      c.ellipse(q.x, q.y, 9, 3, -.4, 0, Math.PI * 2);
      c.stroke();
    }
    hits.push({ ...q, r, o, p });
    markBounds.push({
      x: q.x - r - 2,
      y: q.y - r - 2,
      w: 2 * r + 4,
      h: 2 * r + 4,
    });
    if (!options.compact) {
      labels.push({
        ...q,
        text: name,
        color: textInk(
          printing ? "#111" : !day ? planetColors[name] : ({
            Sun: "#996900",
            Moon: "#555b5b",
            Mercury: "#665e55",
            Venus: "#89601e",
            Mars: "#9d3e2d",
            Jupiter: "#835333",
            Saturn: "#88631e",
            Uranus: "#236c74",
            Neptune: "#315d9e",
          }[name]),
        ),
        font: "600 13px Atkinson, system-ui",
        priority: 80,
        r,
      });
    }
  }
  let selectedHit = hits.find((h) => h.o.id === selected);
  if (selectedHit) {
    let { x, y, r, o } = selectedHit;
    c.strokeStyle = selection;
    c.lineWidth = 1.7;
    c.beginPath();
    c.arc(x, y, r + 7, 0, Math.PI * 2);
    c.stroke();
    labels = labels.filter((l) => l.text !== o.name && l.text !== o.id);
    labels.push({
      x,
      y,
      r: r + 7,
      text: o.name,
      color: selection,
      font: "bold 13px Atkinson, system-ui",
      priority: 100,
    });
  }
  // deterministic collision management, including grid annotations and large star markers
  let used = [...markBounds];
  if (options.grid) {
    for (let [r, l] of [[R / 3, "60°"], [R * 2 / 3, "30°"]]) {
      c.font = "10px Atkinson, system-ui";
      c.fillStyle = gridLabel;
      c.textAlign = "left";
      c.textBaseline = "middle";
      c.strokeStyle = sky;
      c.lineWidth = 2;
      c.strokeText(l, C + 6, C + r - 4);
      c.fillText(l, C + 6, C + r - 4);
      used.push({ x: C + 4, y: C + r - 11, w: 26, h: 14 });
    }
    c.strokeStyle = grid;
    c.beginPath();
    c.moveTo(C - 4, C);
    c.lineTo(C + 4, C);
    c.moveTo(C, C - 4);
    c.lineTo(C, C + 4);
    c.stroke();
    used.push({ x: C - 5, y: C - 5, w: 10, h: 10 });
  }
  if (options.names) {
    for (let l of constellationLabels) {
      labels.push({
        ...l,
        text: l.name.toUpperCase(),
        font: "11px Atkinson, system-ui",
        color: constLabel,
        priority: 12 + Math.min(l.count, 12) / 10,
        r: 0,
        constellation: true,
      });
    }
  }
  const intersects = (a, b) =>
    a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
  labels.sort((a, b) => b.priority - a.priority);
  for (let l of labels) {
    c.font = l.font;
    let width = c.measureText(l.text).width + 5,
      height = 15,
      g = (l.r || 0) + 5,
      offsets = l.constellation
        ? [
          [-width / 2, -height / 2],
          [-width / 2, -21],
          [5, 6],
          [-width - 5, 6],
          [-width / 2, 15],
          [-width / 2, -32],
        ]
        : [
          [g, -height - 1],
          [g, 1],
          [-width - g, -height - 1],
          [-width - g, 1],
          [-width / 2, -height - g],
          [-width / 2, g],
        ];
    for (let [dx, dy] of offsets) {
      let b = { x: l.x + dx, y: l.y + dy, w: width, h: height };
      if (
        [[b.x, b.y], [b.x + b.w, b.y], [b.x, b.y + b.h], [b.x + b.w, b.y + b.h]]
          .some(([x, y]) => Math.hypot(x - C, y - C) > R - 2)
      ) continue;
      if (used.some((u) => intersects(u, b))) continue;
      c.textAlign = "left";
      c.textBaseline = "middle";
      c.strokeStyle = sky;
      c.lineWidth = 3;
      c.lineJoin = "round";
      c.strokeText(l.text, b.x + 2, b.y + height / 2);
      c.fillStyle = l.color;
      c.fillText(l.text, b.x + 2, b.y + height / 2);
      used.push(b);
      break;
    }
  }
  c.restore();
  c.beginPath();
  c.arc(C, C, R, 0, Math.PI * 2);
  c.strokeStyle = grid;
  c.lineWidth = 1.2;
  c.stroke();
  c.textAlign = "center";
  c.textBaseline = "middle";
  for (let b = 0; b < 360; b += options.compact ? 15 : 5) {
    let a = rad(b),
      si = Math.sin(a),
      co = Math.cos(a),
      outer = R + (b % 30 === 0 ? 10 : b % 10 === 0 ? 6 : 3);
    c.strokeStyle = outerGrid;
    c.lineWidth = b % 30 === 0 ? 1.1 : .7;
    c.beginPath();
    c.moveTo(C - R * si, C - R * co);
    c.lineTo(C - outer * si, C - outer * co);
    c.stroke();
    if (b % 30 === 0) {
      c.font = "11px Atkinson, system-ui";
      c.fillStyle = ink;
      let rr = R + 18;
      c.fillText(b + "°", C - rr * si, C - rr * co);
    }
  }
  for (let i = 0; i < 8; i++) {
    let a = rad(i * 45), r = R + 49;
    c.font = "bold 17px Atkinson, system-ui";
    c.fillStyle = ink;
    c.fillText(
      ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][i],
      C - r * Math.sin(a),
      C - r * Math.cos(a),
    );
  }
  c.restore();
  return { hits, sun };
}
export async function loadMilky() {
  const image = new Image();
  image.src = new URL("milkyway_2020_4k_gal_print.jpg", import.meta.url);
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  const context = canvas.getContext("2d");
  context.drawImage(image, 0, 0);
  mwSurvey = context.getImageData(0, 0, canvas.width, canvas.height);
}
