// AI intake page: grabs device location, takes typed or spoken input in any
// language, and renders matching shelters returned by /intake/match.
// All server text is inserted with textContent, never innerHTML.
(function () {
  "use strict";

  const form = document.getElementById("intake-form");
  if (!form) return;

  const $ = (id) => document.getElementById(id);
  const textEl = $("intake-text");
  const submitBtn = $("submit-button");
  const locationStatus = $("location-status");
  const errorBox = $("intake-error");
  const results = $("intake-results");
  const csrf = $("csrf-token").value;

  // ---------- Location (stays on our server; never sent to the AI) ----------
  let coords = null;

  function setLocationStatus(msg) { locationStatus.textContent = msg; }

  if ("geolocation" in navigator) {
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        coords = { lat: pos.coords.latitude, lon: pos.coords.longitude };
        setLocationStatus("📍 Using your location to sort shelters by distance.");
      },
      () => setLocationStatus("Location is off, so shelters are sorted by open beds instead of distance."),
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 5 * 60 * 1000 }
    );
  } else {
    setLocationStatus("This browser can't share location, so shelters are sorted by open beds.");
  }

  // ---------- Voice input (Web Speech API: Chrome, Edge, Safari) ----------
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const micBtn = $("mic-button");
  const micLabel = $("mic-label");
  const langSelect = $("voice-lang");

  if (Recognition) {
    micBtn.hidden = false;
    langSelect.hidden = false;

    // Preselect the browser's language if we offer it (exact match, then base language).
    const browserLang = (navigator.language || "en-US").toLowerCase();
    const options = Array.from(langSelect.options);
    const pick = options.find((o) => o.value.toLowerCase() === browserLang) ||
                 options.find((o) => o.value.toLowerCase().split("-")[0] === browserLang.split("-")[0]);
    if (pick) langSelect.value = pick.value;

    let recognizer = null;
    let baseText = "";

    function stopListening() {
      if (recognizer) recognizer.stop();
    }

    micBtn.addEventListener("click", () => {
      if (recognizer) { stopListening(); return; }

      recognizer = new Recognition();
      recognizer.lang = langSelect.value;
      recognizer.interimResults = true;
      recognizer.continuous = false;
      baseText = textEl.value ? textEl.value.trim() + " " : "";

      recognizer.onresult = (event) => {
        let transcript = "";
        for (let i = 0; i < event.results.length; i++) transcript += event.results[i][0].transcript;
        textEl.value = baseText + transcript;
      };
      recognizer.onerror = (event) => {
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          showError("Microphone access was blocked. You can type instead.");
        } else if (event.error !== "no-speech" && event.error !== "aborted") {
          showError("We couldn't hear that. Please try again or type instead.");
        }
      };
      recognizer.onend = () => {
        recognizer = null;
        micBtn.setAttribute("aria-pressed", "false");
        micBtn.classList.remove("is-listening");
        micLabel.textContent = "Speak";
        // Spoken requests go straight through: no extra tap needed.
        if (textEl.value.trim() && textEl.value.trim() !== baseText.trim()) form.requestSubmit();
      };

      hideError();
      micBtn.setAttribute("aria-pressed", "true");
      micBtn.classList.add("is-listening");
      micLabel.textContent = "Listening… tap to stop";
      recognizer.start();
    });
  }

  // ---------- Submit ----------
  function showError(msg) { errorBox.textContent = msg; errorBox.hidden = false; }
  function hideError() { errorBox.hidden = true; }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = textEl.value.trim();
    if (!text) { showError("Please type or say what you need."); return; }

    hideError();
    submitBtn.disabled = true;
    submitBtn.textContent = "Finding beds…";

    try {
      const res = await fetch(form.dataset.matchUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({ text, lat: coords && coords.lat, lon: coords && coords.lon }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) { showError(data.error || "Something went wrong. Please try again, or call 211."); return; }
      render(data);
    } catch (e) {
      showError("We couldn't connect. Check your internet and try again, or call 211.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Find beds";
    }
  });

  // ---------- Render ----------
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") node.className = v;
      else node.setAttribute(k, v);
    }
    for (const c of children) if (c != null) node.append(c);
    return node;
  }

  function needTags(needs) {
    const tags = [];
    if (needs.has_pet) tags.push("Pet: " + (needs.pet_description || "yes"));
    if (needs.household !== "unknown") tags.push(needs.household.replace(/_/g, " "));
    if (needs.gender !== "unknown") tags.push(needs.gender);
    if (needs.age != null) tags.push("age " + needs.age);
    if (needs.people_count > 1) tags.push(needs.people_count + " people");
    for (const a of needs.accessibility_needs || []) tags.push(a);
    return tags;
  }

  function render(data) {
    const L = data.labels;
    const dir = /^(ar|fa|he|ur)\b/.test(data.language.code) ? "rtl" : "auto";

    $("safety-banner").hidden = !data.needs.urgent_safety_concern;
    const reply = $("intake-reply");
    reply.textContent = data.reply;
    reply.setAttribute("lang", data.language.code);
    reply.setAttribute("dir", dir);
    $("intake-lang").textContent = data.language.name;
    $("intake-translation").textContent = data.english_translation;

    const needsList = $("intake-needs");
    needsList.replaceChildren(...needTags(data.needs).map((t) => el("li", { class: "tag" }, t)));

    const grid = $("intake-matches");
    grid.replaceChildren();
    if (!data.matches.length) {
      grid.append(el("div", { class: "card empty", lang: data.language.code, dir }, L.no_matches));
    }
    for (const m of data.matches) grid.append(matchCard(m, data, L, dir));

    results.hidden = false;
    results.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function matchCard(m, data, L, dir) {
    const card = el("div", { class: "card match-card", lang: data.language.code, dir });
    card.append(el("h3", {}, el("a", { href: m.url }, m.name)));

    const meta = [m.city];
    if (m.serves) meta.push(m.serves);
    if (m.distance_km != null) meta.push((m.distance_is_approx ? "~" : "") + m.distance_km + " km " + L.away);
    card.append(el("p", { class: "muted" }, meta.join(" · ")));

    if (data.needs.has_pet) {
      const known = m.pets_allowed === true;
      card.append(el("p", { class: "tag " + (known ? "tag-ok" : "tag-warn") }, known ? L.pets_welcome : L.pets_unknown));
    }

    const list = el("ul");
    for (const b of m.beds) {
      const row = el("li", { class: "bed-row" },
        el("span", {}, b.label + ": ", el("strong", {}, String(b.available)), " " + L.open_beds));
      if (data.can_hold) {
        const f = el("form", { method: "post", action: b.hold_url, class: "inline" },
          el("input", { type: "hidden", name: "csrf_token", value: csrf }),
          el("button", { type: "submit", class: "button button-small" }, L.hold_bed));
        row.append(f);
      }
      list.append(row);
    }
    card.append(list);

    const maps = "https://www.google.com/maps/dir/?api=1&destination=" + encodeURIComponent(m.address);
    card.append(el("a", { class: "button button-small button-secondary", href: maps, target: "_blank", rel: "noopener" }, L.directions));
    return card;
  }
})();
