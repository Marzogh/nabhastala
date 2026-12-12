const size = 800;
const maximumZoom = 4;
const clamp = (n, low, high) => Math.min(high, Math.max(low, n));

export function createChartView(canvas, redraw) {
  const $ = (id) => document.getElementById(id);
  const zoomIn = $("zoomIn"), zoomOut = $("zoomOut"), reset = $("zoomReset");
  const pointers = new Map();
  let scale = 1, x = 0, y = 0;
  let dragged = false;
  let gesture;
  const snapshot = () => ({ scale, x, y });
  function report(before, wheel = false) {
    if (!before) return;
    if (before.scale !== scale) {
      const direction = scale > before.scale ? "in" : "out";
      if (wheel) globalThis.nabhastalaUsage?.wheel(direction);
      else globalThis.nabhastalaUsage?.record("view/zoom-" + direction);
    } else if (before.x !== x || before.y !== y) globalThis.nabhastalaUsage?.record("view/pan");
  }

  function point(event) {
    const rect = canvas.getBoundingClientRect();
    return {
      x: (event.clientX - rect.left) * size / rect.width,
      y: (event.clientY - rect.top) * size / rect.height,
    };
  }

  function update() {
    x = clamp(x, size * (1 - scale), 0);
    y = clamp(y, size * (1 - scale), 0);
    canvas.toggleAttribute("data-zoomed", scale > 1);
    const magnification = Math.round(scale * 100) / 100 + "×";
    if ($("zoomReadout").value !== magnification) $("zoomReadout").value = magnification;
    zoomIn.disabled = scale >= maximumZoom;
    zoomOut.disabled = reset.disabled = scale <= 1;
    redraw();
  }

  function zoomTo(nextScale, to = { x: size / 2, y: size / 2 }, from = to) {
    const next = clamp(nextScale, 1, maximumZoom);
    const ratio = next / scale;
    x = to.x - (from.x - x) * ratio;
    y = to.y - (from.y - y) * ratio;
    scale = next;
    update();
  }

  function pan(dx, dy) {
    x += dx;
    y += dy;
    update();
  }

  function pinch() {
    const [a, b] = pointers.values();
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y) };
  }

  zoomIn.addEventListener("click", () => zoomTo(scale * 1.25));
  zoomOut.addEventListener("click", () => zoomTo(scale / 1.25));
  reset.addEventListener("click", () => zoomTo(1));
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? canvas.clientHeight : 1;
    const before = snapshot();
    zoomTo(scale * Math.exp(-event.deltaY * unit * .0015), point(event));
    report(before, true);
  }, { passive: false });

  canvas.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || pointers.size >= 2) return;
    if (!pointers.size) gesture = snapshot();
    if (!pointers.size) dragged = false;
    else dragged = true;
    const position = point(event);
    pointers.set(event.pointerId, { ...position, start: position });
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", (event) => {
    const old = pointers.get(event.pointerId);
    if (!old) return;
    const before = pointers.size === 2 ? pinch() : null;
    const position = point(event);
    pointers.set(event.pointerId, { ...position, start: old.start });
    if (before) {
      const after = pinch();
      if (before.distance > 0) zoomTo(scale * after.distance / before.distance, after, before);
    } else if (scale > 1) {
      const tolerance = 4 * size / canvas.clientWidth;
      if (!dragged && Math.hypot(position.x - old.start.x, position.y - old.start.y) < tolerance) return;
      const base = dragged ? old : old.start;
      dragged = true;
      canvas.setAttribute("data-dragging", "");
      pan(position.x - base.x, position.y - base.y);
    }
  });
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
    canvas.addEventListener(type, (event) => {
      if (!pointers.delete(event.pointerId)) return;
      if (type !== "pointerup") gesture = null;
      if (!pointers.size) report(gesture);
      if (!pointers.size) canvas.removeAttribute("data-dragging");
    });
  }

  canvas.addEventListener("keydown", (event) => {
    const before = snapshot();
    const moves = { ArrowLeft: [32, 0], ArrowRight: [-32, 0], ArrowUp: [0, 32], ArrowDown: [0, -32] };
    if (event.key === "+" || event.key === "=") zoomTo(scale * 1.25);
    else if (event.key === "-") zoomTo(scale / 1.25);
    else if (event.key === "0") zoomTo(1);
    else if (scale > 1 && Object.hasOwn(moves, event.key)) pan(...moves[event.key]);
    else return;
    if (event.key === "0" && before.scale !== scale) globalThis.nabhastalaUsage?.record("view/reset");
    else report(before);
    event.preventDefault();
  });

  update();
  return {
    transform: () => ({ scale, x, y }),
    hitPoint(event) {
      if (dragged) return null;
      const p = point(event);
      return { x: (p.x - x) / scale, y: (p.y - y) / scale, tolerance: 9 / scale };
    },
  };
}
