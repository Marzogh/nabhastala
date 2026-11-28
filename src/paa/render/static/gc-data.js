export const SUN = 0,
  MOON = 1,
  MOON_AZ = 2,
  ILLUM = 3,
  GC = 4,
  GC_AZ = 5,
  SEP = 6;
export const MINUTE = 60_000;

const fields = {
  [SUN]: "sun_altitude_deg",
  [MOON]: "moon_altitude_deg",
  [ILLUM]: "moon_illumination_fraction",
  [GC]: "galactic_centre_altitude_deg",
};
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

export function sample(night, instant, column) {
  const index = clamp(
    (instant - night.start) / MINUTE,
    0,
    night.samples.length - 1,
  );
  const i = Math.floor(index), fraction = index - i;
  const a = night.samples[i][column];
  if (!fraction) return a;
  const b = night.samples[i + 1][column];
  if ([MOON_AZ, GC_AZ].includes(column)) {
    const difference = ((b - a + 540) % 360) - 180;
    return (a + fraction * difference + 360) % 360;
  }
  return a + fraction * (b - a);
}

export function fieldIntervals(night, column, cutoff, above) {
  const qualifies = (value) => above ? value >= cutoff : value <= cutoff;
  const events = night.events.filter((event) => event[2] === fields[column]);
  const exact = events.filter((event) =>
    event[4] === cutoff &&
    (event[5] === "rising" || event[5] === "setting")
  );
  if (exact.length) {
    const intervals = [];
    let start = qualifies(night.samples[0][column]) ? night.start : null;
    for (const [instant, , , , , direction] of exact) {
      const enters = (direction === "rising") === above;
      if (enters) start = instant;
      else if (start !== null) {
        if (instant > start) intervals.push([start, instant]);
        start = null;
      }
    }
    if (start !== null && start < night.end) intervals.push([start, night.end]);
    return intervals;
  }
  const extrema = events.filter((event) =>
    event[5] === "maximum" || event[5] === "minimum"
  );
  const intervals = [];
  let previous = night.start, value = night.samples[0][column], eventIndex = 0;
  let start = qualifies(value) ? previous : null;
  function advance(next, nextValue) {
    if (qualifies(value) !== qualifies(nextValue)) {
      const crossing = Math.round(
        previous + (next - previous) * (cutoff - value) / (nextValue - value),
      );
      if (start !== null) {
        if (crossing > start) intervals.push([start, crossing]);
        start = null;
      } else start = crossing;
    }
    previous = next;
    value = nextValue;
  }

  for (let i = 1; i <= night.samples.length; i++) {
    const instant = night.start + i * MINUTE;
    while (eventIndex < extrema.length && extrema[eventIndex][0] < instant) {
      const [time, , , height] = extrema[eventIndex++];
      if (time > previous) advance(time, height);
    }
    advance(
      instant,
      night.samples[Math.min(i, night.samples.length - 1)][column],
    );
  }
  if (start !== null && start < night.end) intervals.push([start, night.end]);
  return intervals;
}

export function intersect(left, right) {
  return left.flatMap(([start, end]) =>
    right.flatMap(([a, b]) => {
      const from = Math.max(start, a), to = Math.min(end, b);
      return to > from ? [[from, to]] : [];
    })
  );
}

function union(intervals) {
  const combined = [];
  for (const span of intervals.sort((a, b) => a[0] - b[0])) {
    const previous = combined.at(-1);
    if (previous && span[0] <= previous[1]) {
      previous[1] = Math.max(previous[1], span[1]);
    } else combined.push(span.slice());
  }
  return combined;
}

const ratings = ["limited", "fair", "good", "excellent"];
export function rating(duration, maximum) {
  if (duration >= 420 && maximum >= 60) return "excellent";
  if (duration >= 240 && maximum >= 45) return "good";
  if (duration >= 120 && maximum >= 30) return "fair";
  return "limited";
}
export function compareWindows(a, b) {
  return ratings.indexOf(b[4]) - ratings.indexOf(a[4]) ||
    (b[1] - b[0]) - (a[1] - a[0]) || b[3] - a[3];
}

export function maximumWithin(night, spans) {
  let peak;
  for (const [start, end] of spans) {
    const extrema = night.events.filter((event) =>
      event[2] === fields[GC] &&
      event[5] === "maximum" && start <= event[0] && event[0] <= end
    );
    const candidates = [
      [start, sample(night, start, GC)],
      [end, sample(night, end, GC)],
      ...extrema.map(([instant, , , value]) => [instant, value]),
    ];
    for (const candidate of candidates) {
      if (!peak || candidate[1] > peak[1]) peak = candidate;
    }
  }
  return peak;
}

export function astronomicalDarkness(night, policy) {
  return policy.sun_altitude === -18
    ? night.solar
    : fieldIntervals(night, SUN, -18, false);
}

export function lunarIntervals(night, policy) {
  if (policy.lunar_policy === "any") return [[night.start, night.end]];
  const down = fieldIntervals(night, MOON, policy.moon_horizon, false);
  if (policy.lunar_policy === "moon_below_horizon") return down;
  return union([
    ...down,
    ...fieldIntervals(night, ILLUM, policy.maximum_illumination, false),
  ]);
}

export function observingWindows(night, policy) {
  const eligible = intersect(night.solar, lunarIntervals(night, policy))
    .filter(([start, end]) =>
      end - start >= policy.minimum_dark_minutes * MINUTE
    );
  const high = fieldIntervals(night, GC, policy.useful_altitude, true);
  return intersect(eligible, high).map(([start, end]) => {
    const [instant, maximum] = maximumWithin(night, [[start, end]]);
    return [
      start,
      end,
      instant,
      maximum,
      rating((end - start) / MINUTE, maximum),
    ];
  }).sort(compareWindows);
}
