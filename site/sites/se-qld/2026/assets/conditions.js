(() => {
  "use strict";

  const number = (value, digits = 0) => {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed.toFixed(digits) : "Unavailable";
  };

  const addValue = (list, label, value, note) => {
    const group = document.createElement("div");
    const term = document.createElement("dt");
    const description = document.createElement("dd");
    const detail = document.createElement("small");
    term.textContent = label;
    description.textContent = value;
    detail.textContent = note;
    group.append(term, description, detail);
    list.append(group);
  };

  const describeCloud = (value) => {
    if (value <= 15) return "Mostly clear";
    if (value <= 40) return "Some cloud";
    if (value <= 70) return "Cloudy intervals";
    return "Mostly overcast";
  };

  const describeParticles = (value) => {
    if (value <= 10) return "Low haze risk";
    if (value <= 25) return "Some haze possible";
    return "Haze may reduce contrast";
  };

  const observingVerdict = ({ cloud, rain, wind, visibility, particles }) => {
    if (rain > 0) return "Poor for observing: rain is falling.";
    if (cloud >= 80) {
      return "Poor for observing: cloud is likely to block the sky.";
    }
    if (visibility < 10 || particles > 25) {
      return "Limited for observing: haze may wash out faint objects.";
    }
    if (cloud <= 20 && wind <= 20 && visibility >= 20 && particles <= 15) {
      return "Good for observing: the sky is mostly clear with manageable wind.";
    }
    if (cloud <= 50 && wind <= 25) {
      return "Fair for observing: clear gaps should be possible.";
    }
    return "Mixed conditions: check outside before setting up.";
  };

  const localTimestamp = (value, abbreviation) => {
    const [date, time] = String(value).split("T");
    if (!date || !time) return "just now";
    const readableDate = new Date(`${date}T00:00:00Z`).toLocaleDateString([], {
      day: "numeric",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
    return `${readableDate}, ${time.slice(0, 5)} ${abbreviation || "local"}`;
  };

  async function forecast(point, fields, options = {}) {
    const url = new URL("https://api.open-meteo.com/v1/forecast");
    url.search = new URLSearchParams({
      latitude: point.latitude,
      longitude: point.longitude,
      current: fields.join(","),
      timezone: options.local ? "auto" : "GMT",
      ...(!options.local && { timeformat: "unixtime" }),
    });
    const response = await fetch(url, { signal: options.signal });
    if (!response.ok) throw new Error("Forecast unavailable");
    return response.json();
  }

  const refreshAfter = 15 * 60_000;
  const todayFields = [
    ["cloud_cover", "cloud", "%", 0],
    ["relative_humidity_2m", "humidity", "%", 0],
    ["temperature_2m", "temp", "°C", 1],
  ];

  function watchToday(panel) {
    const point = panel.dataset;
    const key =
      `nabhastala-weather-v1/${point.latitude}/${point.longitude}/${point.timezone}`;
    const query = (id) => panel.querySelector("#" + id);
    const status = query("weatherStatus");
    const stamp = query("weatherTime");
    const date = new Intl.DateTimeFormat("en-AU", {
      timeZone: point.timezone,
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZoneName: "short",
    });
    let timer, request, stopped = false, latest;
    const valid = (entry) =>
      Number.isFinite(entry?.fetched) && entry.fetched <= Date.now() &&
      Number.isFinite(entry.time) &&
      Math.abs(entry.time - entry.fetched) <= 24 * 60 * 60_000 &&
      todayFields.some(([field]) => Number.isFinite(entry.values?.[field]));
    try {
      const saved = JSON.parse(localStorage.getItem(key));
      if (valid(saved)) latest = saved;
    } catch {
      // Storage may be unavailable in private contexts.
    }

    function display(stale) {
      if (latest) {
        for (const [field, id, unit, digits] of todayFields) {
          const value = latest.values[field];
          query(id).textContent = Number.isFinite(value)
            ? value.toFixed(digits) + (unit === "%" ? unit : " " + unit)
            : "–";
        }
        const partial = todayFields.some(([field]) =>
          !Number.isFinite(latest.values[field])
        );
        status.textContent = stale
          ? "Last available forecast"
          : partial
          ? "Some readings unavailable"
          : "";
        stamp.textContent = `Forecast time ${date.format(latest.time)}`;
      } else {
        status.textContent = "Live weather unavailable";
        stamp.textContent = "";
      }
    }

    function schedule(delay) {
      clearTimeout(timer);
      if (!document.hidden && !stopped) timer = setTimeout(refresh, delay);
    }

    async function refresh() {
      if (document.hidden || stopped || request) return;
      const age = latest ? Date.now() - latest.fetched : Infinity;
      if (age < refreshAfter) {
        display(false);
        schedule(refreshAfter - age);
        return;
      }
      if (latest) display(true);
      if (navigator.onLine === false) {
        display(true);
        return;
      }
      const pending = new AbortController();
      request = pending;
      const timeout = setTimeout(() => pending.abort(), 10_000);
      try {
        const { current, current_units: units, utc_offset_seconds: offset } =
          await forecast(
            point,
            todayFields.map(([field]) => field),
            { signal: pending.signal },
          );
        if (stopped || request !== pending) return;
        const data = {
          fetched: Date.now(),
          time: typeof current?.time === "number" ? current.time * 1000 : null,
          values: Object.fromEntries(
            todayFields.map((
              [field, , unit],
            ) => [
              field,
              units?.[field] === unit && Number.isFinite(current?.[field])
                ? current[field]
                : null,
            ]),
          ),
        };
        if (offset !== 0 || units?.time !== "unixtime" || !valid(data)) {
          throw new Error("Invalid forecast");
        }
        latest = data;
        try {
          localStorage.setItem(key, JSON.stringify(latest));
        } catch {
          // Current values remain available for this visit.
        }
        display(false);
      } catch {
        if (!stopped && request === pending) display(true);
      } finally {
        clearTimeout(timeout);
        if (request === pending) {
          request = null;
          schedule(refreshAfter);
        }
      }
    }

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) clearTimeout(timer);
      else refresh();
    });
    globalThis.addEventListener("online", refresh);
    globalThis.addEventListener("offline", () => display(true));
    globalThis.addEventListener("pagehide", () => {
      stopped = true;
      clearTimeout(timer);
      request?.abort();
      request = null;
    });
    globalThis.addEventListener("pageshow", (event) => {
      if (event.persisted) {
        stopped = false;
        refresh();
      }
    });
    if (latest) display(Date.now() - latest.fetched >= refreshAfter);
    refresh();
  }

  const load = async (panel) => {
    const latitude = panel.dataset.latitude;
    const longitude = panel.dataset.longitude;
    const status = panel.querySelector("[data-conditions-status]");
    const verdict = panel.querySelector("[data-conditions-verdict]");
    const values = panel.querySelector("[data-conditions-values]");
    const airUrl = new URL(
      "https://air-quality-api.open-meteo.com/v1/air-quality",
    );
    airUrl.search = new URLSearchParams({
      latitude,
      longitude,
      current: "pm2_5,aerosol_optical_depth,dust",
      timezone: "auto",
    });

    try {
      const [weather, air] = await Promise.all([
        forecast({ latitude, longitude }, [
          "cloud_cover",
          "precipitation",
          "wind_speed_10m",
          "visibility",
        ], { local: true }),
        fetch(airUrl).then((response) => response.ok ? response.json() : {})
          .catch(() => ({})),
      ]);
      const current = weather.current || {};
      const currentAir = air.current || {};
      const cloud = current.cloud_cover;
      const particles = currentAir.pm2_5;
      const rain = current.precipitation;
      const wind = current.wind_speed_10m;
      const visibility = Number.isFinite(current.visibility)
        ? current.visibility / 1000
        : null;
      verdict.textContent =
        [cloud, rain, wind, visibility, particles].every(Number.isFinite)
          ? observingVerdict({
            cloud,
            rain,
            wind,
            visibility,
            particles,
          })
          : "Some conditions are unavailable.";
      if (Number.isFinite(cloud)) {
        addValue(values, "Cloud", `${number(cloud)}%`, describeCloud(cloud));
      }
      if (Number.isFinite(rain)) {
        addValue(
          values,
          "Rain",
          `${number(rain, 1)} mm`,
          rain > 0 ? "Falling now" : "None now",
        );
      }
      if (Number.isFinite(wind)) {
        addValue(
          values,
          "Wind",
          `${number(wind)} km/h`,
          wind <= 15 ? "Usually manageable" : "Check equipment",
        );
      }
      if (Number.isFinite(visibility)) {
        addValue(
          values,
          "Visibility",
          `${number(visibility, 1)} km`,
          visibility >= 20 ? "Good transparency" : "Reduced transparency",
        );
      }
      if (Number.isFinite(particles)) {
        addValue(
          values,
          "Fine particles",
          `${number(particles, 1)} µg/m³`,
          describeParticles(particles),
        );
      }
      status.textContent = `Updated ${
        localTimestamp(
          current.time,
          weather.timezone_abbreviation,
        )
      }`;
      values.hidden = false;
    } catch (_) {
      verdict.textContent = "Live conditions are unavailable.";
      status.textContent =
        "Use the date planner and check the local forecast before setting out.";
    }
  };

  document.querySelectorAll("[data-conditions]").forEach(load);
  document.querySelectorAll("[data-today-weather]").forEach(watchToday);
})();
