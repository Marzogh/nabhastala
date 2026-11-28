for (const region of document.querySelectorAll("[data-region-choice]")) {
  const select = region.querySelector("select");
  if (!select) continue;
  const year = new Intl.DateTimeFormat("en", {
    year: "numeric",
    timeZone: region.dataset.zone,
  }).format(Date.now());
  const current = [...select.options].find((option) => option.value === year) ??
    select.options[0];
  // Even the year shown initially needs to be actionable in the native picker.
  const prompt = new Option(current.text, "", true, true);
  prompt.hidden = true;
  prompt.disabled = true;
  select.prepend(prompt);
  select.value = "";
  select.addEventListener("change", () => {
    const href = select.selectedOptions[0].dataset.href;
    select.value = "";
    if (href) location.assign(href);
  });
  region.querySelector(".edition-fallback").hidden = true;
  region.querySelector(".edition-select").hidden = false;
}
