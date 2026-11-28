import { fieldIntervals, GC, MINUTE, MOON, sample, SUN } from "./gc-data.js";

const GOLD = ["#352d20", "#68502b", "#99703b", "#c19349", "#e4bb68", "#ffe3a5"];
const ALTITUDES = [0, 20, 35, 50, 70, 90];
const BLUE = ["#29435a", "#42668a", "#6a9ac7", "#a1cef1", "#d2ebff"];
const FRACTIONS = [0, .25, .5, .75, 1];
const SKY = ["#c8c1b3", "#8b9296", "#606d7b", "#364654", "#121b24"];
const TWILIGHT = [
  "Daylight",
  "Civil twilight",
  "Nautical twilight",
  "Astronomical twilight",
  "Astronomical darkness",
];
const RATINGS = {
  limited: "#43574b",
  fair: "#607d64",
  good: "#8ba47b",
  excellent: "#bfd3a0",
};
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const mix = (a, b, f) => a + (b - a) * f;
const skyIndex = (sun) =>
  sun >= 0 ? 0 : sun >= -6 ? 1 : sun >= -12 ? 2 : sun >= -18 ? 3 : 4;
const rgb = (hex) =>
  [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16));
const skyRGB = SKY.map(rgb);
const chartColour = (name) =>
  getComputedStyle(document.querySelector(".gc-planner")).getPropertyValue(name)
    .trim();

function ramp(colours, stops) {
  const anchors = colours.map(rgb), max = stops.at(-1), palette = [];
  let band = 0;
  for (let i = 0; i <= 1024; i++) {
    const value = i * max / 1024;
    while (band < stops.length - 2 && value > stops[band + 1]) band++;
    const fraction = (value - stops[band]) / (stops[band + 1] - stops[band]);
    palette.push(
      anchors[band].map((v, k) =>
        Math.round(mix(v, anchors[band + 1][k], fraction))
      ),
    );
  }
  return palette;
}
const gold = ramp(GOLD, ALTITUDES), blue = ramp(BLUE, FRACTIONS);

const swatch = (colour, text) =>
  `<span><i class="swatch" style="background:${colour}"></i>${text}</span>`;
const skyLegend = () =>
  SKY.map((colour, i) => swatch(colour, TWILIGHT[i])).join("");
function gradient(colours, stops, labels, title) {
  const fill = colours.map((colour, i) =>
    colour + " " + (100 * stops[i] / stops.at(-1)) + "%"
  ).join(",");
  return `<div class="continuous-key"><span class="key-title">${title}</span>
    <div class="key-ramp" style="background:linear-gradient(90deg,${fill})"></div>
    <div class="key-ticks">${
    labels.map((value, i) =>
      `<span style="left:${i * 100 / (labels.length - 1)}%">${value}</span>`
    ).join("")
  }</div></div>`;
}
export function legends(heat, night, mode, masking, trace) {
  const ratingLegend = () =>
    Object.entries(RATINGS).map(([rating, colour]) =>
      swatch(colour, rating[0].toUpperCase() + rating.slice(1))
    ).join("");
  const primary = mode === "alt"
    ? gradient(
      GOLD,
      ALTITUDES,
      ["0°", "30°", "60°", "90°"],
      "Galactic Centre altitude",
    ) +
      swatch(SKY[4], "Galactic Centre below horizon") +
      (masking
        ? '<span><i class="swatch hatch"></i>Unsuitable lunar conditions</span>'
        : "")
    : mode === "moon"
    ? gradient(
      BLUE,
      FRACTIONS,
      ["0%", "25%", "50%", "75%", "100%"],
      "Moon illumination",
    ) +
      swatch(SKY[4], "Moon below horizon")
    : ratingLegend();
  heat.innerHTML = primary +
    (trace
      ? '<span><i class="line-key transit"></i>Highest altitude</span>'
      : "") +
    `<div class="sky-legend">${skyLegend()}</div>`;
  night.innerHTML =
    '<span><i class="line-key core"></i>Galactic Centre altitude</span>' +
    '<span><i class="line-key moon"></i>Moon altitude</span>' +
    swatch("#809666", "Suitable observing times") +
    '<span><i class="line-key threshold"></i>Minimum Galactic Centre altitude</span>' +
    `<div class="sky-legend">${skyLegend()}</div>`;
}

function smooth(nights, day, minute, step) {
  const x = clamp(day, 0, nights.length - 1),
    a = Math.floor(x),
    b = Math.min(nights.length - 1, a + 1);
  const y = clamp(minute / step, 0, nights[a].samples.length - 1),
    i = Math.floor(y);
  const j = Math.min(i + 1, nights[a].samples.length - 1), f = x - a, g = y - i;
  const p = nights[a].samples[i],
    q = nights[a].samples[j],
    r = nights[b].samples[i],
    s = nights[b].samples[j];
  if (!p || !q || !r || !s) return p || r;
  return p.map((value, k) => mix(mix(value, q[k], g), mix(r[k], s[k], g), f));
}

export function buildHeatmap(data, mode, mask, policy, windows, wallMinute) {
  const plot = document.createElement("canvas");
  plot.width = data.nights.length * 4;
  plot.height = 384;
  const ctx = plot.getContext("2d");
  const img = ctx.createImageData(plot.width, plot.height);
  for (let y = 0; y < plot.height; y++) {
    for (let x = 0; x < plot.width; x++) {
      const values = smooth(
        data.nights,
        (x + .5) / 4 - .5,
        (y + .5) * 960 / plot.height,
        data.heatStep,
      );
      let colour = skyRGB[4];
      if (values) {
        const [sun, lunarAltitude, illumination, altitude] = values;
        const band = skyIndex(sun);
        colour = skyRGB[band];
        if (
          band === 4 && mode === "moon" && lunarAltitude > policy.moon_horizon
        ) {
          colour = blue[Math.round(clamp(illumination, 0, 1) * 1024)];
        } else if (band === 4 && mode === "alt" && altitude >= 0) {
          const moonEligible = policy.lunar_policy === "any" ||
            lunarAltitude <= policy.moon_horizon ||
            (policy.lunar_policy === "moon_below_or_faint" &&
              illumination <= policy.maximum_illumination);
          colour = mask && !moonEligible && (x + Math.floor(y / 2)) % 8 < 2
            ? [67, 112, 154]
            : gold[Math.round(clamp(altitude, 0, 90) / 90 * 1024)];
        }
      }
      const index = (y * plot.width + x) * 4;
      img.data.set(colour, index);
      img.data[index + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  if (mode === "windows") {
    data.nights.forEach((night, i) => {
      for (const [start, end, , , rating] of windows[i]) {
        const y = clamp(wallMinute(night, start), 0, 960) * plot.height / 960;
        const stop = clamp(wallMinute(night, end), 0, 960) * plot.height / 960;
        ctx.fillStyle = RATINGS[rating];
        ctx.fillRect(i * 4, y, 4, Math.max(1, stop - y));
      }
    });
  }
  return plot;
}

function prepare(canvas) {
  const { width, height } = canvas.getBoundingClientRect();
  const dpr = Math.min(3, devicePixelRatio || 1);
  const px = Math.max(1, Math.round(width * dpr)),
    py = Math.max(1, Math.round(height * dpr));
  if (canvas.width !== px || canvas.height !== py) {
    canvas.width = px;
    canvas.height = py;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.font = "12px Atkinson, sans-serif";
  ctx.clearRect(0, 0, width, height);
  return { ctx, width, height };
}
function line(ctx, x, y, endX, endY, colour) {
  ctx.strokeStyle = colour;
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(endX, endY);
  ctx.stroke();
}
function snapshot(canvas) {
  const background = document.createElement("canvas");
  background.width = canvas.width;
  background.height = canvas.height;
  background.getContext("2d").drawImage(canvas, 0, 0);
  return background;
}

export function paintAnnual(
  canvas,
  data,
  raster,
  view,
  selected,
  minute,
  trace,
  clock,
  label,
  wallMinute,
  background,
) {
  const { ctx, width, height } = prepare(canvas);
  const x = 46, y = 22, pw = width - x - 12, ph = height - y - 32;
  const dateX = (day) => x + (day - view.start) / view.days * pw;
  if (
    background?.width === canvas.width && background.height === canvas.height
  ) {
    ctx.drawImage(background, 0, 0, width, height);
  } else {
    ctx.drawImage(
      raster,
      view.start * 4,
      0,
      view.days * 4,
      raster.height,
      x,
      y,
      pw,
      ph,
    );
    ctx.fillStyle = chartColour("--soft");
    ctx.textAlign = "center";
    for (
      let i = Math.floor(view.start);
      i < Math.ceil(view.start + view.days);
      i++
    ) {
      const night = data.nights[i];
      if (!night) continue;
      if (
        view.days >= 90
          ? !night.date.endsWith("-01")
          : i % (view.days > 45 ? 7 : view.days > 25 ? 3 : 2)
      ) continue;
      const xx = dateX(i + .5);
      if (xx >= x && xx <= x + pw) {
        ctx.fillText(label(night.date, view.days >= 90), xx, y - 8);
      }
    }
    ctx.textAlign = "right";
    for (let minute = 0; minute <= 960; minute += 120) {
      const yy = y + minute / 960 * ph;
      ctx.fillText(clock(minute), x - 7, yy + 4);
      line(ctx, x, yy, x + pw, yy, "#ffffff20");
    }
    if (trace) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(x, y, pw, ph);
      ctx.clip();
      ctx.strokeStyle = "#fff2cd";
      ctx.setLineDash([3, 4]);
      ctx.beginPath();
      let previous = false;
      for (
        let i = Math.floor(view.start);
        i < Math.ceil(view.start + view.days);
        i++
      ) {
        const night = data.nights[i];
        const peak = night?.peaks.find(([time]) =>
          night.start <= time && time <= night.end
        );
        if (!peak) {
          previous = false;
          continue;
        }
        const xx = dateX(i + .5),
          yy = y + wallMinute(night, peak[0]) / 960 * ph;
        if (previous) ctx.lineTo(xx, yy);
        else ctx.moveTo(xx, yy);
        previous = true;
      }
      ctx.stroke();
      ctx.restore();
    }
    background = snapshot(canvas);
  }
  const selectedX = dateX(selected + .5);
  if (selectedX >= x && selectedX <= x + pw) {
    line(ctx, selectedX, y, selectedX, y + ph, "#fff");
    ctx.fillStyle = "#fff";
    ctx.beginPath();
    ctx.arc(selectedX, y + clamp(minute, 0, 960) / 960 * ph, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = chartColour("--olive");
    ctx.textAlign = "center";
    ctx.fillText(
      label(data.nights[selected].date, false),
      clamp(selectedX, x + 30, x + pw - 30),
      height - 7,
    );
  }
  return { background, box: { x, y, pw, ph } };
}

export function paintNight(
  canvas,
  night,
  interval,
  windows,
  minimum,
  moment,
  clock,
  background,
) {
  const { ctx, width, height } = prepare(canvas),
    x = 44,
    y = 12,
    pw = width - x - 12,
    ph = height - y - 29;
  const { start, end } = interval;
  const X = (time) => x + (time - start) / (end - start) * pw,
    Y = (alt) => y + (90 - alt) / 120 * ph;
  if (
    background?.width === canvas.width && background.height === canvas.height
  ) {
    ctx.drawImage(background, 0, 0, width, height);
  } else {
    const edges = [start, end];
    for (const threshold of [0, -6, -12, -18]) {
      for (const span of fieldIntervals(night, SUN, threshold, false)) {
        edges.push(...span.filter((time) => start < time && time < end));
      }
    }
    edges.sort((a, b) => a - b);
    for (let i = 1; i < edges.length; i++) {
      const from = edges[i - 1], to = edges[i];
      ctx.fillStyle = SKY[skyIndex(sample(night, (from + to) / 2, SUN))];
      ctx.fillRect(X(from), y, X(to) - X(from) + .4, ph);
    }
    for (const [from, to] of windows) {
      ctx.fillStyle = "#80966655";
      ctx.fillRect(
        X(clamp(from, start, end)),
        y,
        X(clamp(to, start, end)) - X(clamp(from, start, end)),
        ph,
      );
    }
    ctx.fillStyle = chartColour("--soft");
    ctx.textAlign = "right";
    for (let a = -30; a <= 90; a += 30) {
      ctx.fillText(a + "°", x - 6, Y(a) + 4);
      line(ctx, x, Y(a), x + pw, Y(a), a === 0 ? "#e4e7e68c" : "#ffffff22");
    }
    ctx.textAlign = "center";
    for (let time = start; time <= end; time += 120 * MINUTE) {
      ctx.fillText(clock(time), X(time), height - 6);
      line(ctx, X(time), y, X(time), y + ph, "#ffffff16");
    }
    ctx.save();
    ctx.beginPath();
    ctx.rect(x, y, pw, ph);
    ctx.clip();
    for (
      const [column, colour, dash] of [[GC, "#e6cb83", []], [MOON, "#aec4d3", [
        5,
        4,
      ]]]
    ) {
      ctx.strokeStyle = colour;
      ctx.lineWidth = 2;
      ctx.setLineDash(dash);
      ctx.beginPath();
      for (let time = start; time <= end; time += MINUTE) {
        const altitude = Y(sample(night, time, column));
        if (time === start) ctx.moveTo(X(time), altitude);
        else ctx.lineTo(X(time), altitude);
      }
      ctx.stroke();
    }
    ctx.setLineDash([3, 4]);
    line(ctx, x, Y(minimum), x + pw, Y(minimum), "#ffffff80");
    ctx.restore();
    background = snapshot(canvas);
  }
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, pw, ph);
  ctx.clip();
  line(ctx, X(moment), y, X(moment), y + ph, "#f4efe5");
  ctx.fillStyle = "#e6cb83";
  ctx.beginPath();
  ctx.arc(X(moment), Y(sample(night, moment, GC)), 4, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
  return { background, box: { x, y, pw, ph } };
}
