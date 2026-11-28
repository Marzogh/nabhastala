export const rad = (degrees) => degrees * Math.PI / 180;
export const deg = (radians) => radians * 180 / Math.PI;
export const wrap = (degrees) => ((degrees % 360) + 360) % 360;
export const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
export const minute = 60_000;
export const vector = (ra, dec) => [
  Math.cos(rad(dec)) * Math.cos(rad(ra)),
  Math.cos(rad(dec)) * Math.sin(rad(ra)),
  Math.sin(rad(dec)),
];
export const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const cross = (a, b) => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
];
export const unit = (v) => {
  const length = Math.hypot(...v);
  return v.map((component) => component / length);
};
export const equatorial = (v) => ({
  ra: wrap(deg(Math.atan2(v[1], v[0]))),
  dec: deg(Math.atan2(v[2], Math.hypot(v[0], v[1]))),
});

function samples(series, start, time) {
  const index = (time - start) / (series.stepMinutes * minute);
  if (index < 0 || index > series.samples.length - 1) return null;
  const first = Math.min(Math.floor(index), series.samples.length - 2);
  return [series.samples[first], series.samples[first + 1], index - first];
}

function interpolate(a, b, fraction) {
  return a + (b - a) * fraction;
}

function interpolateAngle(a, b, fraction) {
  return wrap(a + (wrap(b - a + 180) - 180) * fraction);
}

export function createSky(ephemeris, orientation) {
  const positionStart = Date.parse(ephemeris.start);
  const orientationStart = Date.parse(orientation.start);
  const latitude = rad(ephemeris.latitude);
  const sinLat = Math.sin(latitude);
  const cosLat = Math.cos(latitude);
  let previous;

  function frame(time) {
    if (previous?.time === time) return previous;
    const [a, b, fraction] = samples(orientation, orientationStart, time);
    const lst = wrap(
      interpolateAngle(a[0], b[0], fraction) + ephemeris.longitude,
    );
    const matrix = a.slice(1).map((value, i) =>
      interpolate(value, b[i + 1], fraction)
    );
    const angle = rad(lst);
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    const rotate = (v) => [
      matrix[0] * v[0] + matrix[1] * v[1] + matrix[2] * v[2],
      matrix[3] * v[0] + matrix[4] * v[1] + matrix[5] * v[2],
      matrix[6] * v[0] + matrix[7] * v[1] + matrix[8] * v[2],
    ];
    const basis = [[cosLat * cos, cosLat * sin, sinLat], [
      -sinLat * cos,
      -sinLat * sin,
      cosLat,
    ], [-sin, cos, 0]];
    const horizontal = (v) => {
      const [up, north, east] = basis.map((axis) => dot(axis, v));
      return {
        alt: deg(Math.atan2(up, Math.hypot(north, east))),
        az: wrap(deg(Math.atan2(east, north))),
      };
    };
    previous = { time, lst, basis, rotate, horizontal };
    return previous;
  }

  function position(object, time) {
    const reference = frame(time);
    let direction = object.vector;
    let magnitude = object.mag;
    if (object.kind === "body") {
      const points = samples(ephemeris.bodies[object.id], positionStart, time);
      if (!points) return null;
      const [a, b, f] = points;
      direction = vector(
        interpolateAngle(a[0], b[0], f),
        interpolate(a[1], b[1], f),
      );
      if (a.length === 3) magnitude = interpolate(a[2], b[2], f);
    } else if (object.motion) {
      // Hipparcos proper motions are tangent to the catalogue direction at J1991.25.
      const years = (time / 86_400_000 + 2440587.5 - 2448349.0625) / 365.25;
      direction = direction.map((value, i) => value + years * object.motion[i]);
    }
    const ofDate = reference.rotate(direction);
    return {
      ...reference.horizontal(ofDate),
      ...equatorial(ofDate),
      mag: magnitude,
      ofDate,
    };
  }

  return { frame, position };
}

export function starObject([hip, ra, dec, mag, name, pmRa, pmDec]) {
  const v = vector(ra, dec);
  const east = [-Math.sin(rad(ra)), Math.cos(rad(ra)), 0];
  const north = [-v[2] * east[1], v[2] * east[0], Math.cos(rad(dec))];
  const id = "HIP " + hip;
  return {
    id,
    hip,
    name: name || id,
    named: Boolean(name),
    mag,
    kind: "star",
    type: "Star",
    vector: v,
    motion: east.map((component, i) =>
      rad((component * pmRa + north[i] * pmDec) / 3_600_000)
    ),
  };
}

export function nextFixedObjectEvents(model, object, start) {
  const result = {};
  const horizon = -0.5667;
  function root(left, right, fn) {
    const initial = fn(left) < 0;
    for (let i = 0; i < 14; i += 1) {
      const middle = (left + right) / 2;
      if ((fn(middle) < 0) === initial) left = middle;
      else right = middle;
    }
    return (left + right) / 2;
  }

  const hourAngle = (time) =>
    wrap(model.frame(time).lst - model.position(object, time).ra + 180) - 180;
  const altitude = (time) => model.position(object, time).alt;
  let previous = start;
  let previousHourAngle = hourAngle(start);
  const extrema = [{ time: start, altitude: altitude(start) }];

  // Split the search at both meridian crossings. A brief visit above or below
  // the horizon can otherwise fall between two equal-sign samples.
  for (
    let time = start + 60 * minute;
    time <= start + 48 * 60 * minute;
    time += 60 * minute
  ) {
    const angle = hourAngle(time);
    if (previousHourAngle < 0 && angle >= 0) {
      const transit = root(previous, time, hourAngle);
      const height = altitude(transit);
      result.transit ??= { time: transit, altitude: height };
      extrema.push({ time: transit, altitude: height });
    }
    if (previousHourAngle > 90 && angle < -90) {
      const lower = root(previous, time, (t) => wrap(hourAngle(t)) - 180);
      extrema.push({ time: lower, altitude: altitude(lower) });
    }
    previousHourAngle = angle;
    previous = time;
  }
  extrema.push({ time: previous, altitude: altitude(previous) });
  for (let i = 1; i < extrema.length; i += 1) {
    const a = extrema[i - 1];
    const b = extrema[i];
    const crossing = a.altitude < horizon ? "rise" : "set";
    if (
      (a.altitude < horizon) !== (b.altitude < horizon) && !result[crossing]
    ) {
      result[crossing] = {
        time: root(a.time, b.time, (time) => altitude(time) - horizon),
      };
    }
  }
  if (!result.rise && !result.set) {
    result.state = extrema[0].altitude >= horizon
      ? "Circumpolar"
      : "Never rises";
  }
  return result;
}
