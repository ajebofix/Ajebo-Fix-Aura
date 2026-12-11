/* User-initiated VIN lookup; never persist responses in browser storage. */
(() => {
  "use strict";
  const csrf = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content");
  for (const widget of document.querySelectorAll("[data-vin-decoder]")) {
    const form = widget.closest("form");
    const vin = form?.elements.namedItem("vin");
    if (!csrf || !vin) continue;
    const button = widget.querySelector("[data-vin-lookup]");
    const apply = widget.querySelector("[data-vin-apply]");
    const message = widget.querySelector("[data-vin-message]");
    const preview = widget.querySelector("[data-vin-preview]");
    const list = widget.querySelector("[data-vin-fields]");
    const labels = {brand:"Make", model:"Model", year:"Year", trim:"Trim", engine_type:"Engine type", fuel_type:"Fuel type", body_type:"Body type"};
    const field = key => form.elements.namedItem(key) || form.elements.namedItem("vehicle_" + key);
    let decoded = null, requested = null, generation = 0;
    function clear() { generation++; decoded = null; requested = null; preview.hidden = true; list.replaceChildren(); }
    vin.addEventListener("input", () => { clear(); message.textContent = ""; });
    form.addEventListener("reset", clear);
    button.addEventListener("click", async () => {
      clear();
      const submitted = vin.value.trim().toUpperCase();
      if (!/^[A-HJ-NPR-Z0-9]{17}$/.test(submitted)) { message.textContent = "Enter a valid 17-character VIN."; return; }
      button.disabled = true;
      message.textContent = "Looking up vehicle specifications…";
      const requestGeneration = generation;
      try {
        const res = await fetch(widget.dataset.vinDecoder, {method:"POST", credentials:"same-origin", cache:"no-store", redirect:"error",
          headers:{"Content-Type":"application/json","X-CSRF-Token":csrf}, body:JSON.stringify({vin:submitted})});
        if (generation !== requestGeneration || vin.value.trim().toUpperCase() !== submitted) return;
        if (res.status === 401 || res.status === 404) { message.textContent = "Your session may have expired or lookup is not available. Sign in again and retry."; return; }
        if (res.status === 429) { message.textContent = "Too many VIN lookups. Wait a moment and retry."; return; }
        if (res.status === 400) { message.textContent = "Check the VIN or refresh the form and retry."; return; }
        const data = await res.json();
        if (generation !== requestGeneration || vin.value.trim().toUpperCase() !== submitted) return;
        if (!res.ok) {
          message.textContent = data.code === "provider_unavailable" ? "VIN service temporarily unavailable. Try again later."
            : "No vehicle data found for this pattern. Check the VIN or enter details manually.";
          return;
        }
        decoded = data.fields; requested = submitted;
        for (const key of Object.keys(labels)) {
          if (decoded[key] == null || !field(key)) continue;
          const dt = document.createElement("dt"), dd = document.createElement("dd");
          dt.textContent = labels[key];
          const existing = field(key).value.trim(), suggested = String(decoded[key]);
          const conflict = !!existing && existing.toLowerCase() !== suggested.toLowerCase();
          const choice = document.createElement("input"), label = document.createElement("label");
          choice.type = "checkbox"; choice.dataset.vinField = key; choice.checked = !conflict && (data.quality !== "catalog" || key === "brand" || key === "model");
          label.append(choice, document.createTextNode(" " + suggested + (conflict ? " (currently: " + existing + ")" : "")));
          dd.append(label); list.append(dt, dd);
        }
        preview.hidden = false;
        const description = data.quality === "make_only" ? "Make only — model and year unavailable."
          : data.quality === "catalog" ? "Chassis reference — check the model variant and original engine; exact year unavailable."
          : "VIN pattern result — verify specifications against the physical vehicle.";
        message.textContent = data.source + ": " + description;
      } catch {
        if (generation === requestGeneration) message.textContent = "VIN lookup unavailable or incomplete. Check the VIN and try again, or enter details manually.";
      } finally { button.disabled = false; }
    });
    apply.addEventListener("click", () => {
      if (!decoded || vin.value.trim().toUpperCase() !== requested) { clear(); return; }
      for (const choice of list.querySelectorAll("input[data-vin-field]:checked")) {
        const key = choice.dataset.vinField;
        if (Object.hasOwn(labels, key) && decoded[key] != null && field(key)) field(key).value = String(decoded[key]);
      }
      clear();
      message.textContent = "Specifications applied to the form. Review them and save to keep changes.";
    });
  }
})();
