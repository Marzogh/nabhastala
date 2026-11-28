const radians = Math.PI / 180;
const ringRadius = 136780;
const saturnRadius = 60268;
const portraitSize = 384;
const fill = 0.96;
const portraits = new Map();
let profilesRequest;

export function getProfiles() {
  if (!profilesRequest) {
    profilesRequest = fetch(new URL("texture-profiles.json", import.meta.url))
      .then((response) => {
        if (!response.ok) throw new Error("Planet textures unavailable");
        return response.json();
      }).then((profiles) => {
        if (
          !profiles.jupiter_bands?.length || !profiles.saturn_bands?.length ||
          !profiles.jupiter_grs_patch?.rgba?.length ||
          !profiles.rings?.lit?.length || !profiles.rings?.unlit?.length
        ) {
          throw new Error("Incomplete planet textures");
        }
        return profiles;
      }).catch((error) => {
        profilesRequest = null;
        throw error;
      });
  }
  return profilesRequest;
}

export function portraitWidth(system) {
  return (system === "Saturn" ? ringRadius / saturnRadius : 1) / fill;
}

export function ringFace(geometry) {
  const illumination = geometry.observer_planetocentric_lat_deg *
    geometry.sun_planetocentric_lat_deg;
  if (illumination === 0 || !Number.isFinite(illumination)) return null;
  return illumination > 0 ? "lit" : "unlit";
}

export function planetTextureURL(system, geometry, textures) {
  const key = JSON.stringify([system, geometry]);
  if (portraits.has(key)) return portraits.get(key);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = portraitSize;
  renderTexturedPlanet(canvas, system, geometry, textures);
  const url = canvas.toDataURL("image/png");
  if (portraits.size >= 24) portraits.delete(portraits.keys().next().value);
  portraits.set(key, url);
  return url;
}

function clamp(value, low, high) {
  return Math.min(high, Math.max(low, value));
}

function lookup(profile, fraction) {
  return profile[
    clamp(Math.round(fraction * (profile.length - 1)), 0, profile.length - 1)
  ];
}

export function renderTexturedPlanet(canvas, system, geometry, textures) {
  const {
    equatorial_diameter_arcsec: diameter,
    polar_diameter_arcsec: polar,
    pole_position_angle_deg: pole,
    observer_planetocentric_lat_deg: observer,
    spot,
  } = geometry;
  if (
    !["Jupiter", "Saturn"].includes(system) ||
    ![diameter, polar, pole, observer].every(Number.isFinite) ||
    !(diameter > 0 && polar > 0 && polar <= diameter &&
      Math.abs(observer) <= 90)
  ) {
    throw new Error("Invalid apparent planet geometry");
  }
  const saturn = system === "Saturn";
  const face = ringFace(geometry);
  const rings = textures.rings;
  const ringProfile = saturn && face ? rings[face] : null;
  const profile = saturn ? textures.saturn_bands : textures.jupiter_bands;
  const patch = textures.jupiter_grs_patch;
  const { width, height } = canvas;
  const radius = Math.min(width, height) / (2 * portraitWidth(system));
  const sb = Math.sin(observer * radians), cb = Math.cos(observer * radians);
  const sp = Math.sin(pole * radians), cp = Math.cos(pole * radians);
  const axialRatio = polar / diameter;

  // Intersect rays parallel to the line of sight with the apparent oblate
  // spheroid. The projected axial ratio fixes the intrinsic polar radius.
  const intrinsic2 = Math.abs(cb) < 1e-8
    ? 1
    : clamp((axialRatio ** 2 - sb ** 2) / cb ** 2, 0.5, 1);
  const depth = cb ** 2 + sb ** 2 / intrinsic2;
  const cross = sb * cb * (1 / intrinsic2 - 1);
  const vertical = sb ** 2 + cb ** 2 / intrinsic2;
  function surface(east, north) {
    const e = east * cp - north * sp;
    const n = east * sp + north * cp;
    const b = n * cross;
    const discriminant = b ** 2 - depth * (e ** 2 + n ** 2 * vertical - 1);
    if (discriminant < 0) return null;
    const facing = Math.sqrt(discriminant);
    const z = (facing - b) / depth;
    const meridian = z * cb - n * sb;
    return {
      latitude: Math.atan2(z * sb + n * cb, Math.hypot(e, meridian)) / radians,
      longitude: Math.atan2(e, meridian) / radians,
      facing,
    };
  }

  // Anchor the historical patch to the backend's east/north projection.
  // The renderer omits the patch if no valid centre is on the visible disc.
  const storm =
    !saturn && spot && [spot.east, spot.north].every(Number.isFinite)
      ? surface(2 * spot.east / diameter, 2 * spot.north / diameter)
      : null;
  const context = canvas.getContext("2d");
  const image = context.createImageData(width, height);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const east = (width / 2 - x - 0.5) / radius;
      const north = (height / 2 - y - 0.5) / radius;
      const e = east * cp - north * sp, n = east * sp + north * cp;
      const ringKm = ringProfile && sb !== 0
        ? Math.hypot(e, n / sb) * saturnRadius
        : 0;
      const ring = ringProfile && ringKm >= 74658 && ringKm <= ringRadius &&
          !(ringKm > 117507 && ringKm < 122340)
        ? lookup(
          ringProfile,
          (ringKm - rings.min_km) / (rings.max_km - rings.min_km),
        )
        : null;
      const ringAlpha = ringKm < 91975 ? 0.70 : 0.96;
      const globe = surface(east, north);
      if (!globe && !ring) continue;
      const pixel = 4 * (y * width + x);
      if (!globe) {
        image.data.set([...ring, Math.round(255 * ringAlpha)], pixel);
        continue;
      }
      const band = lookup(profile, (90 - globe.latitude) / 180);
      const shade = 0.54 + 0.46 * clamp(globe.facing, 0, 1) ** 0.55;
      const frontRing = ring && (sb > 0 ? n <= 0 : n >= 0);
      let patchIndex = 0, patchAlpha = 0;
      if (storm) {
        const fx = ((globe.longitude - storm.longitude + 540) % 360 - 180) / 9;
        const fy = (storm.latitude - globe.latitude) / 5;
        if (Math.abs(fx) < 1 && Math.abs(fy) < 1) {
          const ix = Math.round((fx + 1) * 0.5 * (patch.width - 1));
          const iy = Math.round((fy + 1) * 0.5 * (patch.height - 1));
          patchIndex = 4 * (iy * patch.width + ix);
          patchAlpha = patch.rgba[patchIndex + 3] / 255;
        }
      }
      for (let channel = 0; channel < 3; channel++) {
        const shaded = (band[channel] * (1 - patchAlpha) +
          (patchAlpha ? patch.rgba[patchIndex + channel] * patchAlpha : 0)) *
          shade;
        image.data[pixel + channel] = frontRing
          ? shaded * (1 - ringAlpha) + ring[channel] * ringAlpha
          : shaded;
      }
      image.data[pixel + 3] = 255;
    }
  }
  context.putImageData(image, 0, 0);
}
