/* User-initiated VIN lookup; never persist responses in browser storage. */
(() => {
  "use strict";
  const csrf = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content");
  for (const widget of document.querySelectorAll("[data-vin-decoder]")) {
    const form = widget.closest("form");
    const vin = form?.elements.namedItem("vin");
    if (!csrf || !vin) continue;
    const consent = widget.querySelector("[data-vin-authorized]");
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
    consent.addEventListener("change", () => { if (!consent.checked) clear(); });
    form.addEventListener("reset", clear);
    button.addEventListener("click", async () => {
      clear();
      const submitted = vin.value.trim().toUpperCase();
      if (!/^[A-HJ-NPR-Z0-9]{17}$/.test(submitted)) { message.textContent = "Enter a valid 17-character VIN."; return; }
      if (!consent.checked) { message.textContent = "Confirm the customer authorized this lookup first."; return; }
      button.disabled = true;
      message.textContent = "Looking up vehicle specifications…";
      const requestGeneration = generation;
      try {
        const res = await fetch(widget.dataset.vinDecoder, {method:"POST", credentials:"same-origin", cache:"no-store", redirect:"error",
          headers:{"Content-Type":"application/json","X-CSRF-Token":csrf}, body:JSON.stringify({vin:submitted, lookup_authorized:true})});
        if (!res.ok) throw new Error("lookup failed");
        const data = await res.json();
        if (generation !== requestGeneration || vin.value.trim().toUpperCase() !== submitted || !consent.checked) return;
        decoded = data.fields; requested = submitted;
        for (const key of Object.keys(labels)) {
          if (decoded[key] == null || !field(key)) continue;
          const dt = document.createElement("dt"), dd = document.createElement("dd");
          dt.textContent = labels[key];
          const existing = field(key).value.trim(), suggested = String(decoded[key]);
          dd.textContent = existing && existing.toLowerCase() !== suggested.toLowerCase() ? suggested + " (currently: " + existing + ")" : suggested;
          list.append(dt, dd);
        }
        preview.hidden = false;
        message.textContent = "NHTSA result — review before applying. No identity or ownership verified.";
      } catch {
        if (generation === requestGeneration) message.textContent = "VIN lookup unavailable or incomplete. Check the VIN and try again, or enter details manually.";
      } finally { button.disabled = false; }
    });
    apply.addEventListener("click", () => {
      if (!decoded || !consent.checked || vin.value.trim().toUpperCase() !== requested) { clear(); return; }
      for (const key of Object.keys(labels)) if (decoded[key] != null && field(key)) field(key).value = String(decoded[key]);
      clear();
      message.textContent = "Specifications applied to the form. Review them and save to keep changes.";
    });
  }
})();
