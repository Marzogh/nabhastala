const formatters = new Map();
const minute = 60_000;

export function localTime(instant, zone) {
  if (!formatters.has(zone)) {
    formatters.set(
      zone,
      new Intl.DateTimeFormat("en-CA", {
        timeZone: zone,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
        timeZoneName: "longOffset",
      }),
    );
  }
  const parts = Object.fromEntries(
    formatters.get(zone).formatToParts(instant)
      .map(({ type, value }) => [type, value]),
  );
  return {
    date: `${parts.year}-${parts.month}-${parts.day}`,
    time: `${parts.hour}:${parts.minute}`,
    offset: parts.timeZoneName.slice(3) || "+00:00",
  };
}

export function localInstants(date, time, zone) {
  if (
    !/^\d{4}-\d{2}-\d{2}$/.test(date) ||
    !/^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{3})?)?$/.test(time)
  ) {
    return [];
  }
  const clock = time.length === 5 ? time + ":00" : time;
  const wall = Date.parse(`${date}T${clock}Z`);
  if (
    !Number.isFinite(wall) || new Date(wall).toISOString().slice(0, 10) !== date
  ) return [];
  // Both sides of a daylight-saving transition can produce the same wall time.
  const offsets = new Set(
    [-1440, 0, 1440].map((delta) =>
      localTime(wall + delta * minute, zone).offset
    ),
  );
  return Array.from(
    offsets,
    (offset) => Date.parse(`${date}T${clock}${offset}`),
  )
    .filter((instant) => {
      const local = localTime(instant, zone);
      return local.date === date && local.time === time.slice(0, 5);
    }).sort((a, b) => a - b);
}

// Schedule from the wall clock, including after a sleeping or restored tab.
export function watchVisibleMinutes(update) {
  let timer;
  const tick = () => {
    clearTimeout(timer);
    if (document.hidden) return;
    const now = Date.now();
    timer = setTimeout(tick, minute - now % minute);
    update(now);
  };
  document.addEventListener("visibilitychange", tick);
  globalThis.addEventListener("pageshow", (event) => {
    if (event.persisted) tick();
  });
  globalThis.addEventListener("pagehide", () => clearTimeout(timer));
  tick();
}
