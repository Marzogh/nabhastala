function rgb(hex) {
  const digits = hex.length === 4
    ? [...hex.slice(1)].map((digit) => digit + digit).join("")
    : hex.slice(1);
  return digits.match(/../g).map((channel) => Number.parseInt(channel, 16));
}

function luminance(colour) {
  const [r, g, b] = colour.map((channel) => {
    const value = channel / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function blend(from, to, fraction) {
  return from.map((channel, i) =>
    Math.round(channel + (to[i] - channel) * fraction)
  );
}

export function legibleInk(ink, sky, minimum, opacity = 1) {
  const background = rgb(sky);
  const original = rgb(ink);
  const base = luminance(background) + 0.05;
  const contrast = (channels) => {
    const adjusted = luminance(blend(background, channels, opacity)) + 0.05;
    return Math.max(base, adjusted) / Math.min(base, adjusted);
  };
  if (contrast(original) >= minimum) return ink;

  const white = [255, 255, 255];
  const black = [0, 0, 0];
  const end = contrast(white) >= contrast(black) ? white : black;
  // Find the smallest change along the original hue toward the clearer endpoint.
  let low = 0;
  let high = 255;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (contrast(blend(original, end, middle / 255)) >= minimum) high = middle;
    else low = middle + 1;
  }
  return "#" + blend(original, end, high / 255)
    .map((channel) => channel.toString(16).padStart(2, "0")).join("");
}
