/* User-initiated VIN lookup; never persist responses in browser storage. */
(() => {
  "use strict";
  // Parse only explicitly labelled, VIN-matched factory data, entirely locally.
  // Production dates are not model years; a factory engine is not necessarily installed today.
  function parseFactoryCard(text, vin) {
    if (typeof text !== "string" || text.length > 12000) throw new Error("Use a short, plain-text factory data card.");
    const entries = text.split(/\r?\n/).map(line => line.match(/^\s*([^:\t]+?)\s*[:\t]\s*(.+?)\s*$/)).filter(Boolean);
    const matching = entries.filter(e => /^(vin|fin|chassis number)$/i.test(e[1]))
      .map(e => e[2].toUpperCase().replace(/\s/g, ""));
    if (!/^[A-HJ-NPR-Z0-9]{17}$/.test(vin) || !matching.includes(vin) || new Set(matching).size !== 1)
      throw new Error("The factory card must contain the same VIN or FIN as this vehicle.");
    const fields = {};
    function extract(key, pattern, validate) {
      const values = [...new Set(entries.filter(e => pattern.test(e[1])).map(e => e[2].trim()))];
      if (values.length === 1 && validate(values[0])) fields[key] = values[0];
    }
    extract("year", /^model year$/i, v => /^\d{4}$/.test(v) && Number(v) >= 1886 && Number(v) <= 2100);
    extract("colour", /^(?:paint 1|exterior colou?r|paint colou?r|factory colou?r)$/i,
      v => /^[A-Za-z0-9][A-Za-z0-9 .()\/-]{0,59}$/.test(v) && !/\d{7,}/.test(v));
    extract("engine_number", /^engine (?:number|serial(?: number)?)$/i,
      v => /^[A-Za-z0-9][A-Za-z0-9 ._\/-]{0,79}$/.test(v) && v.replace(/[^A-Za-z0-9]/g, "").length >= 8);
    if (!fields.engine_number && /^(WDB|WDD|WDC)/.test(vin)) {
      extract("engine_number", /^engine$/i, v => /^\d{6}[ .-]?\d{2}[ .-]?\d{6}$/.test(v));
    }
    if (!Object.keys(fields).length) throw new Error("No supported model year, factory paint or full engine number was found in the card.");
    return fields;
  }
  if (typeof module !== "undefined" && module.exports) module.exports = {parseFactoryCard};
  if (typeof document === "undefined") return;
  const csrf = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content");
  for (const widget of document.querySelectorAll("[data-vin-decoder]")) {
    const form = widget.closest("form");
    const vin = form?.elements.namedItem("vin");
    if (!csrf || !vin) continue;
    const button = widget.querySelector("[data-vin-lookup]");
    const apply = widget.querySelector("[data-vin-apply]");
    const message = widget.querySelector("[data-vin-message]");
    const signIn = widget.querySelector("[data-vin-sign-in]");
    function showSignIn() {
      message.textContent = "Your staff session ended. Sign in again in a new tab, then return here and retry the VIN.";
      signIn.hidden = false;
    }
    const preview = widget.querySelector("[data-vin-preview]");
    const list = widget.querySelector("[data-vin-fields]");
    const card = widget.querySelector("[data-vin-card]");
    const cardButton = widget.querySelector("[data-vin-card-preview]");
    const labels = {brand:"Make / brand", model:"Model", year:"Model year", trim:"Trim", engine_type:"Engine type",
      engine_number:"Engine number", fuel_type:"Fuel type", transmission:"Transmission", body_type:"Body type",
      colour:"Colour", registration_number:"Registration / plate number", odometer_km:"Odometer (km)"};
    const missing = {year:"Verify model year using vehicle-specific records.", engine_number:"Verify the full installed engine serial; not the engine type.",
      colour:"Check actual paint; original paint may be on a factory card.", registration_number:"Read from the registration or vehicle plate.",
      odometer_km:"Read the current odometer."};
    const field = key => form.elements.namedItem(key) || form.elements.namedItem("vehicle_" + key);
    let decoded = null, requested = null, generation = 0;
    function clear() { generation++; decoded = null; requested = null; preview.hidden = true; list.replaceChildren(); signIn.hidden = true; }
    vin.addEventListener("input", () => { clear(); card.value = ""; message.textContent = ""; });
    form.addEventListener("reset", () => { clear(); card.value = ""; message.textContent = ""; });
    function showPreview(data, submitted) {
      decoded = data.fields; requested = submitted;
      const reference = data.reference || {};
      const reviewNotes = {
        year: reference.production_period ? "Model production period: " + reference.production_period + ". Verify this vehicle’s exact model year." : missing.year,
        transmission: reference.transmission_options?.length ? "Factory options: " + reference.transmission_options.join(" or ") + ". Confirm the installed gearbox." : undefined,
        engine_type: reference.engine_options?.length ? "Engine references: " + reference.engine_options.join(" or ") + ". Confirm the exact engine code." : undefined,
      };
      for (const key of Object.keys(labels)) {
        if (!field(key)) continue;
        const dt = document.createElement("dt"), dd = document.createElement("dd");
        dt.textContent = labels[key];
        const existing = field(key).value.trim();
        if (decoded[key] == null) {
          dd.textContent = (existing ? "Keep existing: " + existing + ". " : "Not supplied. ") +
            (reviewNotes[key] || missing[key] || "Verify manually if required.");
        } else {
          const suggested = String(decoded[key]);
          const conflict = !!existing && existing.toLowerCase() !== suggested.toLowerCase();
          const choice = document.createElement("input"), label = document.createElement("label");
          choice.type = "checkbox"; choice.dataset.vinField = key;
          choice.checked = !conflict && data.quality !== "factory_card" &&
            (data.quality !== "catalog" || !suggested.includes("/"));
          label.append(choice, document.createTextNode(" " + suggested + (conflict ? " (currently: " + existing + ")" : "") +
            (data.quality === "factory_card" ? " (factory record — verify before applying)" : "")));
          dd.append(label);
        }
        list.append(dt, dd);
      }
      preview.hidden = false;
      const description = data.quality === "make_only" ? "Make only — model and year unavailable."
        : data.quality === "catalog_family" ? "Model family identified; exact variant is not in Aura’s catalog yet."
        : data.quality === "catalog" ? "Chassis " + (reference.designation || "reference") + " — verify original specifications. Exact year requires vehicle-specific records."
        : data.quality === "factory_card" ? "Locally supplied factory card; confirm the original details still apply."
        : "VIN pattern result — verify specifications against the physical vehicle.";
      message.textContent = data.source + ": " + description;
    }
    cardButton.addEventListener("click", () => {
      clear();
      const submitted = vin.value.trim().toUpperCase();
      try {
        const fields = parseFactoryCard(card.value, submitted);
        card.value = "";
        showPreview({fields, quality:"factory_card", source:"Factory data card (local, staff supplied)"}, submitted);
      } catch (err) { message.textContent = err.message; }
    });
    button.addEventListener("click", async () => {
      clear();
      const submitted = vin.value.trim().toUpperCase();
      if (!/^[A-HJ-NPR-Z0-9]{17}$/.test(submitted)) { message.textContent = "Enter a valid 17-character VIN."; return; }
      button.disabled = true;
      message.textContent = "Looking up vehicle specifications…";
      const requestGeneration = generation;
      try {
        const status = await fetch(widget.dataset.sessionUrl, {credentials:"same-origin", cache:"no-store", redirect:"error"});
        if (generation !== requestGeneration || vin.value.trim().toUpperCase() !== submitted) return;
        if (status.status === 401) { showSignIn(); return; }
        if (!status.ok) { message.textContent = "Workshop access is unavailable. Ask a principal to check access."; return; }
        const token = (await status.json()).csrf_token;
        if (!token || generation !== requestGeneration || vin.value.trim().toUpperCase() !== submitted) return;
        const res = await fetch(widget.dataset.vinDecoder, {method:"POST", credentials:"same-origin", cache:"no-store", redirect:"error",
          headers:{"Content-Type":"application/json","X-CSRF-Token":token}, body:JSON.stringify({vin:submitted})});
        if (generation !== requestGeneration || vin.value.trim().toUpperCase() !== submitted) return;
        if (res.status === 401) { showSignIn(); return; }
        if (res.status === 404) { message.textContent = "VIN lookup is not available for this session or workshop. Sign in again or ask a principal to review access."; signIn.hidden = false; return; }
        if (res.status === 429) { message.textContent = "Too many VIN lookups. Wait a moment and retry."; return; }
        if (res.status === 400) { message.textContent = "Check the VIN or refresh the form and retry."; return; }
        const data = await res.json();
        if (generation !== requestGeneration || vin.value.trim().toUpperCase() !== submitted) return;
        if (!res.ok) {
          message.textContent = data.code === "provider_unavailable" ? "VIN service temporarily unavailable. Try again later."
            : "No vehicle data found for this pattern. Check the VIN or enter details manually.";
          return;
        }
        showPreview(data, submitted);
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
