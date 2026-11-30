import * as d3 from "https://cdn.jsdelivr.net/npm/d3@7/+esm";
import * as topojson from "https://cdn.jsdelivr.net/npm/topojson-client@3/+esm";

const DOCS = ["US visa", "US green card", "Schengen visa", "Schengen residence permit", "UK visa",
  "UK residence permit", "Canada visa", "Canada PR", "Japan visa", "Australia visa", "Ireland visa",
  "GCC residence permit"];

const PRESETS = {
  "Atlantic team retreat": [
    { name: "Ayse", passport: "TR", home: "IST", holds: ["US visa"] },
    { name: "Kofi", passport: "GH", home: "ACC", holds: [] },
    { name: "Maria", passport: "CO", home: "BOG", holds: [] },
    { name: "Juan", passport: "MX", home: "MEX", holds: [] },
    { name: "Anna", passport: "DE", home: "BER", holds: [] },
  ],
  "Remote dev team offsite": [
    { name: "Ayse", passport: "TR", home: "IST", holds: ["US visa"] },
    { name: "Emre", passport: "TR", home: "ESB", holds: ["Schengen visa"] },
    { name: "Priya", passport: "IN", home: "BLR", holds: ["Schengen visa"] },
    { name: "Chidi", passport: "NG", home: "LOS", holds: [] },
    { name: "Lucas", passport: "BR", home: "GRU", holds: [] },
    { name: "Anna", passport: "DE", home: "BER", holds: [] },
  ],
  "Conference speakers": [
    { name: "Wei", passport: "CN", home: "PVG", holds: [] },
    { name: "Arjun", passport: "IN", home: "DEL", holds: ["US visa"] },
    { name: "Fatima", passport: "PK", home: "KHI", holds: [] },
    { name: "Sofia", passport: "MX", home: "MEX", holds: [] },
    { name: "Tom", passport: "GB", home: "LHR", holds: [] },
  ],
  "Family reunion": [
    { name: "Mehmet", passport: "TR", home: "IST", holds: [] },
    { name: "Elif", passport: "DE", home: "FRA", holds: [] },
    { name: "Omar", passport: "EG", home: "CAI", holds: ["GCC residence permit"] },
  ],
};

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// ---------- worker RPC ----------
const worker = new Worker("worker.js", { type: "module" });
let seq = 0;
const pending = new Map();
worker.onmessage = ({ data }) => {
  if (data.type === "progress") return onProgress(data);
  const p = pending.get(data.id);
  pending.delete(data.id);
  data.error ? p.reject(new Error(data.error)) : p.resolve(data.result);
};
const call = (msg) => new Promise((resolve, reject) => {
  const id = ++seq;
  pending.set(id, { resolve, reject });
  worker.postMessage({ id, ...msg });
});
const named = (name, params) => call({ op: "named", name, params });
const cypher = (q, params) => call({ op: "cypher", cypher: q, params });

// ---------- state ----------
const $ = (s) => document.querySelector(s);
let team = structuredClone(PRESETS["Atlantic team retreat"]);
let countries = [], countryName = {}, iso = null, world = null;
let meetSet = new Set(), blockSet = new Set(), cities = [], picked = null;
let homesData = [], arcsData = [], refusedData = [];
let lastMeetCount = null, lastMeetSet = new Set(), newSet = new Set();
const OK = ["free", "voa", "eta"];
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------- loader ----------
const STEP_LABEL = { countries: "Countries", entries: "Entry rules", airports: "Airports", flights: "Flights",
  unlocks: "Visa unlocks", transit: "Transit rules" };
function onProgress({ step, done, total }) {
  let li = document.getElementById("s-" + step);
  if (!li) {
    li = document.createElement("li");
    li.id = "s-" + step;
    li.innerHTML = `<span>${STEP_LABEL[step]}</span><progress max="1" value="0"></progress><span class="n"></span>`;
    $("#steps").append(li);
  }
  li.querySelector("progress").value = total ? done / total : 1;
  li.querySelector(".n").textContent = done.toLocaleString();
}

// ---------- team editor ----------
function mrz(m) {
  const a3 = (iso && iso.a3[m.passport]) || m.passport;
  return `P<${a3}${(m.name || "").toUpperCase().replace(/[^A-Z]/g, "<")}`.padEnd(44, "<");
}

function renderTeam() {
  const ol = $("#members");
  ol.innerHTML = "";
  team.forEach((m, i) => {
    const li = document.createElement("li");
    li.className = "pp";
    li.innerHTML = `
      <div class="pp-row">
        <input aria-label="Name" value="${esc(m.name)}">
        <select aria-label="Passport">${countries.map((c) =>
          `<option value="${c.code}" ${c.code === m.passport ? "selected" : ""}>${c.name}</option>`).join("")}</select>
        <input class="home" aria-label="Home airport (IATA)" value="${esc(m.home)}" maxlength="3" list="airports">
        <button class="rm" type="button" aria-label="Remove ${esc(m.name)}">×</button>
      </div>
      <div class="docs">${m.holds.map((d) =>
        `<button type="button" class="doc held" aria-label="Remove ${esc(d)}">${esc(d)} ×</button>`).join("")}
        <select class="add-doc" aria-label="Add a visa or residence permit ${esc(m.name)} holds">
          <option value="">+ visa or permit held</option>${DOCS.filter((d) => !m.holds.includes(d)).map((d) =>
          `<option>${esc(d)}</option>`).join("")}</select></div>
      <div class="mrz" aria-hidden="true">${esc(mrz(m))}</div>`;
    const [name, pass, home] = li.querySelectorAll("input, select");
    name.oninput = () => { m.name = name.value; li.querySelector(".mrz").textContent = mrz(m); };
    pass.onchange = () => { m.passport = pass.value; li.querySelector(".mrz").textContent = mrz(m); };
    home.oninput = () => { m.home = home.value.toUpperCase(); };
    li.querySelector(".rm").onclick = () => { team.splice(i, 1); renderTeam(); };
    li.querySelectorAll(".doc.held").forEach((el, j) => (el.onclick = () => { m.holds.splice(j, 1); renderTeam(); }));
    li.querySelector(".add-doc").onchange = (e) => { if (e.target.value) { m.holds.push(e.target.value); renderTeam(); } };
    ol.append(li);
  });
}

// ---------- map ----------
const svg = d3.select("#map");
let projection, path, gLand, gArcs, gMarks;

function drawMap() {
  const { width, height } = svg.node().getBoundingClientRect();
  projection = d3.geoEqualEarth().fitExtent([[10, 10], [width - 10, height - 10]], { type: "Sphere" });
  path = d3.geoPath(projection);
  svg.selectAll("*").remove();
  svg.append("path").attr("class", "graticule").attr("d", path(d3.geoGraticule10()));
  gLand = svg.append("g");
  gLand.selectAll("path").data(world.features).join("path")
    .attr("d", path)
    .attr("class", (f) => landClass(f))
    .append("title").text((f) => countryName[iso.num[f.id]] || f.properties.name);
  gArcs = svg.append("g");
  gMarks = svg.append("g");
}

function landClass(f) {
  const code = iso.num[f.id];
  if (picked && code === picked.code) return "land pick";
  if (newSet.has(code)) return "land ok new";
  if (meetSet.has(code)) return "land ok";
  if (blockSet.has(code)) return "land block";
  return "land";
}

function paintLand() { gLand.selectAll("path").attr("class", (f) => landClass(f)); }

function xy(lat, lon) { return projection([lon, lat]); }

function drawHomes(homes) {
  homesData = homes;
  gMarks.selectAll(".home").remove();
  const g = gMarks.selectAll(".home").data(homes).join("g").attr("class", "home")
    .attr("transform", (h) => `translate(${xy(h.lat, h.lon)})`);
  g.append("circle").attr("class", "home-dot").attr("r", 4.5);
  const placed = [];
  g.append("text").attr("class", "home-label").attr("x", 7).text((h) => h.name)
    .attr("y", (h) => {
      const [x, y] = xy(h.lat, h.lon);
      let dy = 4;
      while (placed.some(([px, py]) => Math.abs(px - x) < 60 && Math.abs(py - (y + dy)) < 11)) dy += 12;
      placed.push([x, y + dy]);
      return dy;
    });
}

function drawCities() {
  gMarks.selectAll(".city").remove();
  gMarks.selectAll(".city").data(cities).join("circle").attr("class", "city")
    .attr("r", (c) => (picked && c.airport === picked.airport ? 8 : 5))
    .attr("transform", (c) => `translate(${xy(c.lat, c.lon)})`)
    .on("click", (_, c) => pickCity(c))
    .append("title").text((c) => `${c.city}, ${c.country}`);
}

function drawArc(coords, bad, animate = true, delay = 0) {
  if (animate) arcsData.push({ coords, bad });
  const line = { type: "LineString", coordinates: coords.map(([lat, lon]) => [lon, lat]) };
  const p = gArcs.append("path").attr("class", bad ? "arc bad" : "arc").attr("d", path(line));
  if (!animate || calm()) return 0;
  const len = p.node().getTotalLength();
  p.attr("stroke-dasharray", `${len} ${len}`).attr("stroke-dashoffset", len)
    .transition().delay(delay).duration(900).attr("stroke-dashoffset", 0)
    .on("end", () => bad && p.attr("stroke-dasharray", null));  // back to the dashed "refused" style
  return delay + 900;
}

function markRefused(lat, lon, keep = true, delay = 0) {
  if (keep) refusedData.push([lat, lon]);
  const [x, y] = xy(lat, lon);
  const g = gArcs.append("g").attr("transform", `translate(${x},${y})`).attr("class", "refused");
  if (keep && !calm()) g.style("opacity", 0).transition().delay(delay).duration(1).style("opacity", 1)
    .on("end", () => g.classed("drop", true));
  g.append("line").attr("class", "refused-mark").attr("x1", -5).attr("y1", -5).attr("x2", 5).attr("y2", 5);
  g.append("line").attr("class", "refused-mark").attr("x1", -5).attr("y1", 5).attr("x2", 5).attr("y2", -5);
}

// ---------- panels ----------
function countUp(el, from, to) {
  if (calm() || from === null || from === to) { el.textContent = to; return; }
  const t0 = performance.now();
  const tick = (t) => {
    const k = Math.min(1, (t - t0) / 1200);
    el.textContent = Math.round(from + (to - from) * k);
    if (k < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
const ENTRY_TEXT = { free: "visa-free", voa: "visa on arrival", eta: "online authorisation" };
const hm = (m) => `${Math.floor(m / 60)}h${String(m % 60).padStart(2, "0")}`;
function cypherBox(results) {
  const ms = results.reduce((s, r) => s + r.ms, 0);
  const text = [...new Set(results.map((r) => r.cypher))].join("\n\n// ---\n\n");
  return `<details class="cypher"><summary>Cypher behind this answer · ${Math.round(ms)} ms in Relate</summary><pre>${esc(text)}</pre></details>`;
}

async function run() {
  $("#run").disabled = true;
  $("#p-meet").innerHTML = `<h3>Where you can meet</h3><p class="empty">Asking the graph…</p>`;
  $("#p-routes").innerHTML = `<h3>How everyone gets there</h3><p class="empty">Pick a city to plan each person's route.</p>`;
  $("#p-unlock").innerHTML = `<h3>One visa away</h3><p class="empty">Asking the graph…</p>`;
  picked = null;
  gArcs.selectAll("*").remove();
  arcsData = []; refusedData = [];
  try {
    const members = team.filter((m) => m.name && m.home).map((m) => ({ ...m, home: m.home.toUpperCase() }));
    await named("clear_team", { team: "web" });
    await named("load_team", { team: "web", members });
    const homes = await cypher(`MATCH (:Team {name: $team})<-[:MEMBER_OF]-(p)-[:LIVES_NEAR]->(a)
      RETURN p.name AS name, a.lat AS lat, a.lon AS lon`, { team: "web" });
    const missing = members.filter((m) => !homes.rows.some((h) => h.name === m.name));
    drawHomes(homes.rows);
    const [ranked, all, block, unl] = [
      await named("meet_ranked", { team: "web", top: 6 }),
      await named("meet", { team: "web" }),
      await named("blockers", { team: "web" }),
      await named("unlock", { team: "web", limit: 50 }),
    ];
    meetSet = new Set(all.rows.map((r) => r.code));
    newSet = lastMeetCount === null ? new Set() : new Set([...meetSet].filter((c) => !lastMeetSet.has(c)));
    blockSet = new Set(block.rows.flatMap((r) => r.blocked));
    paintLand();
    const worst = block.rows[0];
    $("#p-meet").innerHTML = `<h3>Where you can meet</h3>
      ${missing.length ? `<p class="error">Unknown home airport for ${missing.map((m) => esc(m.name)).join(", ")}. Use a 3-letter IATA code.</p>` : ""}
      <p class="summary"><strong id="meet-n">${meetSet.size}</strong> countries let every one of you in without applying for a visa${
        lastMeetCount !== null && lastMeetCount !== meetSet.size ? ` (was ${lastMeetCount})` : ""}.
      ${worst && worst.blocked.length ? `${esc(worst.member)}'s passport closes ${worst.blocked.length} more that everyone else could enter.` : ""}</p>
      <p class="empty" id="ranking">Routing everyone to the ${ranked.rows.length} closest…</p>`;
    countUp($("#meet-n"), lastMeetCount, meetSet.size);

    // rank the shortlist by everyone's total legal flight time (one route_pair per member and place).
    // Progressive: the list shows at once, the closest place is drawn as soon as its routes are known,
    // and the list re-sorts when every place is routed.
    const names = members.map((m) => m.name).filter((n) => homes.rows.some((h) => h.name === n));
    cities = ranked.rows;
    const listHtml = () => `<ol class="cities">${cities.map((c, i) => `<li><button type="button" data-i="${i}" aria-pressed="${picked === c}">
        <span>${esc(c.city)}, ${esc(c.country)}${c.stuck && c.stuck.length ? `<span class="stuck"> · no legal route for ${c.stuck.map(esc).join(", ")}</span>` : ""}</span>
        <span class="km">${c.minutes === undefined ? "routing…" : `${hm(c.minutes)} in the air`}</span></button></li>`).join("")}</ol>`;
    const showList = (extra = "") => {
      $("#ranking").innerHTML = listHtml() + extra;
      $("#ranking").querySelectorAll(".cities button").forEach((b) => (b.onclick = () => pickCity(cities[+b.dataset.i])));
    };
    $("#ranking").outerHTML = `<div id="ranking"></div>`;
    drawCities();
    showList();
    lastMeetCount = meetSet.size;
    lastMeetSet = meetSet;
    // documents that open exactly the same countries for the same person become one suggestion
    const groups = new Map();
    for (const u of unl.rows) {
      const key = u.member + "|" + [...u.adds].sort().join(",");
      if (!groups.has(key)) groups.set(key, { member: u.member, docs: [], adds: u.adds });
      groups.get(key).docs.push(u.document);
    }
    const sugg = [...groups.values()].sort((a, b) => b.adds.length - a.adds.length).slice(0, 3);
    $("#p-unlock").innerHTML = `<h3>One visa away</h3>${sugg.length ? sugg.map((u) => `<div class="unlock">
        <strong title="${esc(u.docs.join(", "))}">${esc(u.member)} + ${u.docs.slice(0, 2).map(esc).join(" or ")}${
          u.docs.length > 2 ? ` or ${u.docs.length - 2} similar` : ""}</strong> opens ${u.adds.length} more
        <div class="adds">${[...u.adds].sort().slice(0, 8).map(esc).join(", ")}${u.adds.length > 8 ? "…" : ""}</div>
        <button type="button" class="try" data-member="${esc(u.member)}" data-doc="${esc(u.docs[0])}">Give ${esc(u.member)} a ${esc(u.docs[0])} and re-plan</button></div>`).join("")
      : `<p class="empty">No single document in the rule set adds a new meeting country for this team.</p>`}
      ${cypherBox([unl])}`;
    $("#p-unlock").querySelectorAll(".try").forEach((b) => (b.onclick = () => {
      const m = team.find((x) => x.name === b.dataset.member);
      if (m && !m.holds.includes(b.dataset.doc)) m.holds.push(b.dataset.doc);
      renderTeam();
      run();
    }));
    const routing = [];
    for (const [k, c] of ranked.rows.entries()) {
      c.routes = {};
      for (const n of names) {
        const r = await named("route_pair", { team: "web", person: n, dest: c.airport });
        routing.push(r);
        c.routes[n] = r.rows[0] || { legal: null, fastest: null };
      }
      c.stuck = names.filter((n) => !c.routes[n].legal);
      c.minutes = names.reduce((t, n) => t + (c.routes[n].legal ? c.routes[n].legal.minutes : 0), 0);
      if (k === 0) await pickCity(c);  // draw the closest place before routing the rest (one worker, FIFO)
      showList();
    }
    const first = cities[0];
    cities = [...ranked.rows].sort((a, b) => a.stuck.length - b.stuck.length || a.minutes - b.minutes);
    drawCities();
    showList(cypherBox([ranked, all, block, ...routing]));
    if (cities[0] !== first) pickCity(cities[0]);
  } catch (e) {
    $("#p-meet").innerHTML = `<h3>Where you can meet</h3><p class="error">${esc(e.message)}</p>`;
  } finally {
    $("#run").disabled = false;
  }
}

async function pickCity(c) {
  picked = c;
  paintLand();
  drawCities();
  $("#p-meet").querySelectorAll(".cities button").forEach((b) =>
    b.setAttribute("aria-pressed", cities[+b.dataset.i] === c));
  gArcs.selectAll("*").remove();
  arcsData = []; refusedData = [];
  const box = $("#p-routes");
  box.innerHTML = `<h3>How everyone gets to ${esc(c.city)}</h3><div id="rlist"></div>`;
  const results = [];
  const names = (await cypher(`MATCH (:Team {name: $team})<-[:MEMBER_OF]-(p) RETURN p.name AS name ORDER BY name`,
    { team: "web" })).rows.map((r) => r.name);
  let t = 0;  // animation clock: refused arcs first, then the legal reroute
  for (const name of names) {
    if (picked !== c) return; // user picked another city meanwhile
    const pair = { rows: [c.routes && c.routes[name]] };
    const entry = await named("why", { team: "web", person: name, dest: c.code });
    results.push(entry);
    const div = document.createElement("div");
    div.className = "route";
    const { legal: L, fastest: F } = pair.rows[0] || {};
    const w = entry.rows[0];
    const u = w && w.unlocks.find((x) => OK.includes(x.access));
    const how = !w ? "" : w.citizen ? "citizen" : u && !OK.includes(w.passport_rule)
      ? `enters with a ${esc(u.document)}${u.days ? `, ${u.days} days` : ""}${u.source
        ? ` · <a href="${esc(u.source)}" target="_blank" rel="noopener" title="${esc(u.quote)}">source</a>` : " (issuing country)"}`
      : `${esc(w.passport)} passport: ${ENTRY_TEXT[w.passport_rule] || w.passport_rule}${w.passport_days ? `, ${w.passport_days} days` : ""}`;
    if (!L) {
      div.innerHTML = `<span class="who">${esc(name)}</span> <span class="error">no legal route with up to two stops</span>`;
    } else {
      div.innerHTML = `<span class="who">${esc(name)}</span> <span class="legs">${L.airports.join(" › ")}</span>
        <span class="time">${hm(L.minutes)}</span><div class="entry">${how}</div>`;
      if (F && F.airports.join() !== L.airports.join()) {
        const why = await named("blocked_layovers", { team: "web", person: name, airports: F.airports.slice(1, -1) });
        results.push(why);
        const stop = Math.max(...why.rows.map((b) => F.airports.indexOf(b.iata)));
        const until = drawArc(F.coords.slice(0, stop + 1), true, true, t);  // the fastest path, cut at the refusal
        why.rows.forEach((b) => {
          const i = F.airports.indexOf(b.iata);
          if (i > 0) markRefused(...F.coords[i], true, until);
          div.innerHTML += `<div class="stamp">Refused at ${esc(b.iata)}, ${esc(b.country)}: ${esc(b.reason)}
            ${b.source ? `· <a href="${esc(b.source)}" target="_blank" rel="noopener">source</a>` : ""}
            ${b.quote ? `<span class="quote">“${esc(b.quote)}”</span>` : ""}</div>`;
        });
        t = until + 500;
      }
      drawArc(L.coords, false, true, t);
    }
    $("#rlist").append(div);
  }
  if (picked === c) box.insertAdjacentHTML("beforeend", cypherBox(results));
}

// ---------- boot ----------
$("#preset").innerHTML = Object.keys(PRESETS).map((k) => `<option>${k}</option>`).join("");
$("#preset").onchange = (e) => { team = structuredClone(PRESETS[e.target.value]); lastMeetCount = null; renderTeam(); };
$("#add").onclick = () => { team.push({ name: "", passport: "TR", home: "", holds: [] }); renderTeam(); };
$("#run").onclick = run;
addEventListener("resize", () => {
  if (!world) return;
  drawMap(); paintLand(); drawHomes(homesData); drawCities();
  arcsData.forEach((a) => drawArc(a.coords, a.bad, false));
  refusedData.forEach(([lat, lon]) => markRefused(lat, lon, false));
});

const [topo, isoData, loaded] = await Promise.all([
  fetch("https://cdn.jsdelivr.net/npm/world-atlas@2/countries-110m.json").then((r) => r.json()),
  fetch("iso.json").then((r) => r.json()),
  call({ op: "load" }),
]);
iso = isoData;
world = topojson.feature(topo, topo.objects.countries);
countries = (await cypher("MATCH (c:Country) RETURN c.code AS code, c.name AS name ORDER BY name")).rows;
countryName = Object.fromEntries(countries.map((c) => [c.code, c.name]));
const airports = (await cypher(`MATCH (a:Airport) WHERE a.degree >= 5
  RETURN a.iata AS i, a.city AS city ORDER BY a.degree DESC`)).rows;
document.body.insertAdjacentHTML("beforeend", `<datalist id="airports">${airports.map((a) =>
  `<option value="${a.i}">${esc(a.city)}</option>`).join("")}</datalist>`);
drawMap();
renderTeam();
const stats = (await cypher(`MATCH ()-[f:FLIGHT]->() WITH count(f) AS flights
  MATCH ()-[r:UNLOCKS|TRANSIT_VISA]->() WHERE r.source_url IS NOT NULL RETURN flights, count(r) AS rules`)).rows[0];
$("#loader").classList.add("done");
$("#built").textContent = `Graph built in your browser by Relate (WASM): ${stats.flights.toLocaleString()} flights, ` +
  `${stats.rules.toLocaleString()} cited rules, ${(loaded.ms / 1000).toFixed(1)} s`;
$("#run").disabled = false;
run();  // show the default team's answer straight away
