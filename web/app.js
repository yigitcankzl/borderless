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

function markRefused(lat, lon, keep = true, delay = 0, label = "") {
  if (keep) refusedData.push([lat, lon, label]);
  const [x, y] = xy(lat, lon);
  const g = gArcs.append("g").attr("transform", `translate(${x},${y})`).attr("class", "refused");
  if (keep && !calm()) g.style("opacity", 0).transition().delay(delay).duration(1).style("opacity", 1)
    .on("end", () => g.classed("drop", true));
  g.append("line").attr("class", "refused-mark").attr("x1", -5).attr("y1", -5).attr("x2", 5).attr("y2", 5);
  g.append("line").attr("class", "refused-mark").attr("x1", -5).attr("y1", 5).attr("x2", 5).attr("y2", -5);
  if (label) g.append("text").attr("class", "refused-label").attr("x", 9).attr("y", -7).text(label);
}

const NST_DOC = { "United States": "US visa", Canada: "Canada visa", Australia: "Australia visa" };
function giveDoc(member, doc) {
  const m = team.find((x) => x.name === member);
  if (m && !m.holds.includes(doc)) m.holds.push(doc);
  renderTeam();
  run();
}

// ---------- caption under the app window ----------
const cap = { meet: "", route: "" };
const showCap = () => { $("#cap").innerHTML = `${cap.meet} ${cap.route}`; };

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
const STEP = { 1: '<b class="step">1</b>', 2: '<b class="step">2</b>', 3: '<b class="step">3</b>' };
// an answer drawn as the graph path that decides it: (node)-[:REL]->(node)
const gn = (t, cls = "") => `<span class="gn ${cls}">${esc(t)}</span>`;
const gr = (t, back = false, cls = "") => `<span class="gr ${cls}">${back ? "←" : ""}[:${esc(t)}]${back ? "" : "→"}</span>`;
const gpath = (...parts) => `<div class="gpath">${parts.join("")}</div>`;
const ENTRY_TEXT = { free: "visa-free", voa: "visa on arrival", eta: "online authorisation" };
const hm = (m) => `${Math.floor(m / 60)}h${String(m % 60).padStart(2, "0")}`;
function cypherBox(results) {
  const ms = results.reduce((s, r) => s + r.ms, 0);
  const text = [...new Set(results.map((r) => r.cypher))].join("\n\n// ---\n\n");
  return `<details class="cypher"><summary>Cypher behind this answer · ${results.length} ${results.length === 1 ? "query" : "queries"}, ` +
    `${Math.round(ms)} ms in Relate</summary><pre>${esc(text)}</pre></details>`;
}

async function run() {
  $("#run").disabled = true;
  $("#run").textContent = "Planning…";
  $("#p-meet").innerHTML = `<h3>${STEP[1]}Where you can meet</h3><p class="empty">Asking the graph…</p>`;
  $("#p-routes").innerHTML = `<h3>${STEP[2]}How everyone gets there</h3><p class="empty">Pick a city to plan each person's route.</p>`;
  $("#p-unlock").innerHTML = `<h3>${STEP[3]}One visa away</h3><p class="empty">Asking the graph…</p>`;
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
    $("#p-meet").innerHTML = `<h3>${STEP[1]}Where you can meet</h3>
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
    cap.meet = `<b>${meetSet.size} countries</b> let all ${names.length} of you in without a visa application.`;
    cap.route = "";
    showCap();
    lastMeetSet = meetSet;
    // documents that open exactly the same countries for the same person become one suggestion
    const groups = new Map();
    for (const u of unl.rows) {
      const key = u.member + "|" + [...u.adds].sort().join(",");
      if (!groups.has(key)) groups.set(key, { member: u.member, docs: [], adds: u.adds });
      groups.get(key).docs.push(u.document);
    }
    const sugg = [...groups.values()].sort((a, b) => b.adds.length - a.adds.length).slice(0, 3);
    $("#p-unlock").innerHTML = `<h3>${STEP[3]}One visa away</h3>${sugg.length ? sugg.map((u) => `<div class="unlock">
        <strong title="${esc(u.docs.join(", "))}">${esc(u.member)} + ${u.docs.slice(0, 2).map(esc).join(" or ")}${
          u.docs.length > 2 ? ` or ${u.docs.length - 2} similar` : ""}</strong> opens ${u.adds.length} more
        <div class="adds">${[...u.adds].sort().slice(0, 8).map(esc).join(", ")}${u.adds.length > 8 ? "…" : ""}</div>
        <button type="button" class="try" data-member="${esc(u.member)}" data-doc="${esc(u.docs[0])}">Give ${esc(u.member)} a ${esc(u.docs[0])} and re-plan</button></div>`).join("")
      : `<p class="empty">No single document in the rule set adds a new meeting country for this team.</p>`}
      ${cypherBox([unl])}`;
    $("#p-unlock").querySelectorAll(".try").forEach((b) => (b.onclick = () => giveDoc(b.dataset.member, b.dataset.doc)));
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
    else showCap();
  } catch (e) {
    $("#p-meet").innerHTML = `<h3>${STEP[1]}Where you can meet</h3><p class="error">${esc(e.message)}</p>`;
  } finally {
    $("#run").disabled = false;
    $("#run").textContent = "Find where we can meet";
    drawSchema();  // live counts now include this team's Person/Team nodes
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
  box.innerHTML = `<h3>${STEP[2]}How everyone gets to ${esc(c.city)}</h3><div id="rlist"></div>`;
  const results = [];
  const names = (await cypher(`MATCH (:Team {name: $team})<-[:MEMBER_OF]-(p) RETURN p.name AS name ORDER BY name`,
    { team: "web" })).rows.map((r) => r.name);
  const refusals = [];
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
    const pass = countryName[(team.find((m) => m.name === name) || {}).passport] || (w && w.passport) || "";
    const how = !w ? "" : w.citizen ? gpath(gn(name, "p"), gr("CITIZEN_OF"), gn(c.country, "c ok"))
      : u && !OK.includes(w.passport_rule)
      ? gpath(gn(name, "p"), gr("HOLDS"), gn(u.document, "d"), gr(`UNLOCKS {${ENTRY_TEXT[u.access] || u.access}${u.days ? `, ${u.days} d` : ""}}`),
          gn(c.country, "c ok")) + (u.source
        ? `<a class="src" href="${esc(u.source)}" target="_blank" rel="noopener" title="${esc(u.quote)}">source</a>` : `<span class="src">issuing country</span>`)
      : gpath(gn(name, "p"), gr("CITIZEN_OF"), gn(pass, "c"),
          gr(`ENTRY {${ENTRY_TEXT[w.passport_rule] || w.passport_rule}${w.passport_days ? `, ${w.passport_days} d` : ""}}`), gn(c.country, "c ok"));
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
          if (i > 0) markRefused(...F.coords[i], true, until, `REFUSED · ${b.iata}`);
          const rule = b.reason === "airport transit visa required"
            ? gpath(gn(name, "p"), gr("CITIZEN_OF"), gn(pass, "c"), gr("TRANSIT_VISA", false, "bad"), gn(b.country, "c bad"), gr("IN", true), gn(b.iata, "a"))
            : gpath(gn(name, "p"), gr("CITIZEN_OF"), gn(pass, "c"), `<span class="gr bad">✕ no entry →</span>`,
                gn(`${b.country} {no_sterile_transit}`, "c bad"), gr("IN", true), gn(b.iata, "a"));
          // the one document that would make this connection legal: an exempting one, or entry to a no-airside hub
          const held = (team.find((m) => m.name === name) || {}).holds || [];
          const fix = [...(b.exempt || []), NST_DOC[b.country]].find((d) => d && DOCS.includes(d) && !held.includes(d));
          div.innerHTML += `<div class="stamp">Refused at ${esc(b.iata)}, ${esc(b.country)}: ${esc(b.reason)}${rule}
            ${b.source ? `· <a href="${esc(b.source)}" target="_blank" rel="noopener">source</a>` : ""}
            ${b.quote ? `<span class="quote">“${esc(b.quote)}”</span>` : ""}
            <span class="cost">Fastest ${esc(F.airports.join(" › "))} ${hm(F.minutes)} is refused; legal route
              ${hm(L.minutes)} (+${hm(L.minutes - F.minutes)}).</span>
            ${fix ? `<button type="button" class="try fix" data-member="${esc(name)}" data-doc="${esc(fix)}">Fix it: give ${esc(name)} a ${esc(fix)} and re-plan</button>` : ""}</div>`;
        });
        t = until + 500;
        refusals.push(`${name} at ${why.rows.map((b) => b.iata).join(", ")}`);
      }
      drawArc(L.coords, false, true, t);
    }
    div.querySelectorAll(".fix").forEach((btn) => (btn.onclick = () => giveDoc(btn.dataset.member, btn.dataset.doc)));
    $("#rlist").append(div);
  }
  if (picked !== c) return;
  box.insertAdjacentHTML("beforeend", cypherBox(results));
  cap.route = `Routes shown to <b>${esc(c.city)}</b>.` + (refusals.length
    ? ` The fastest flight${refusals.length > 1 ? "s" : ""} would be refused at boarding for ${refusals.map(esc).join(" and ")}; ` +
      `Borderless routed around ${refusals.length > 1 ? "them" : "it"}.` : "");
  showCap();
}

// ---------- how it works: schema with live counts ----------
async function drawSchema() {
  const [nodes, rels] = await Promise.all([
    cypher("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS n"),
    cypher("MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS n"),
  ]);
  const nc = Object.fromEntries(nodes.rows.map((r) => [r.l, r.n]));
  const rc = Object.fromEntries(rels.rows.map((r) => [r.t, r.n]));
  fillTiles({ ...nc, ...rc, rules: citedRules });
  const N = { Team: [80, 70], Person: [230, 190], Document: [450, 70], Country: [650, 190], Airport: [450, 300] };
  const E = [["Person", "Team", "MEMBER_OF"], ["Person", "Document", "HOLDS"], ["Document", "Country", "UNLOCKS"],
    ["Person", "Country", "CITIZEN_OF"], ["Person", "Airport", "LIVES_NEAR"], ["Airport", "Country", "IN"]];
  const LOOPS = [["Country", "ENTRY", -70], ["Country", "TRANSIT_VISA", 70], ["Airport", "FLIGHT", 180]];
  const R = 44, s = d3.select("#schema");
  s.selectAll("*").remove();
  s.append("defs").append("marker").attr("id", "ah").attr("viewBox", "0 0 10 10").attr("refX", 9).attr("refY", 5)
    .attr("markerWidth", 7).attr("markerHeight", 7).attr("orient", "auto-start-reverse")
    .append("path").attr("d", "M0,0L10,5L0,10z").attr("class", "s-head");
  const lbl = (t) => `${t} · ${(rc[t] || 0).toLocaleString()}`;
  for (const [a, b, t] of E) {
    const [x1, y1] = N[a], [x2, y2] = N[b], d = Math.hypot(x2 - x1, y2 - y1), ux = (x2 - x1) / d, uy = (y2 - y1) / d;
    s.append("line").attr("class", "s-edge").attr("marker-end", "url(#ah)")
      .attr("x1", x1 + ux * R).attr("y1", y1 + uy * R).attr("x2", x2 - ux * (R + 3)).attr("y2", y2 - uy * (R + 3));
    s.append("text").attr("class", "s-rel").attr("x", (x1 + x2) / 2).attr("y", (y1 + y2) / 2 - 6).attr("text-anchor", "middle").text(lbl(t));
  }
  for (const [n, t, deg] of LOOPS) {  // self-relationships drawn as a loop at angle `deg` (0 = right, clockwise)
    const [x, y] = N[n], a = (deg * Math.PI) / 180, a1 = a - 0.35, a2 = a + 0.35, out = 95;
    const p = (ang, r) => [x + Math.cos(ang) * r, y + Math.sin(ang) * r];
    const [sx, sy] = p(a1, R), [ex, ey] = p(a2, R + 3), [c1x, c1y] = p(a1 - 0.25, out), [c2x, c2y] = p(a2 + 0.25, out), [lx, ly] = p(a, out - 8);
    s.append("path").attr("class", "s-edge").attr("marker-end", "url(#ah)").attr("d", `M${sx},${sy}C${c1x},${c1y} ${c2x},${c2y} ${ex},${ey}`);
    s.append("text").attr("class", "s-rel").attr("x", lx + Math.sign(Math.round(Math.cos(a) * 2)) * 6).attr("y", ly + (Math.sin(a) > 0.5 ? 14 : 4))
      .attr("text-anchor", Math.cos(a) > 0.3 ? "start" : Math.cos(a) < -0.3 ? "end" : "middle").text(lbl(t));
  }
  for (const [n, [x, y]] of Object.entries(N)) {
    const g = s.append("g").attr("class", `s-node s-${n.toLowerCase()}`).attr("transform", `translate(${x},${y})`);
    g.append("circle").attr("r", R);
    g.append("text").attr("class", "s-name").attr("y", -2).attr("text-anchor", "middle").text(n);
    g.append("text").attr("class", "s-count").attr("y", 14).attr("text-anchor", "middle").text((nc[n] || 0).toLocaleString());
  }
}

// ---------- by the numbers ----------
let citedRules = 0;
const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0);
const whenSeen = (el, fn) => {
  const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { io.disconnect(); fn(); } }, { threshold: 0.25 });
  io.observe(el);
};
whenSeen($("#numbers"), () => $("#numbers").classList.add("go"));

function fillTiles(v) {
  const els = [...document.querySelectorAll("#tiles b")];
  const show = () => els.forEach((el) => {
    const to = v[el.dataset.k] || 0;
    if (calm()) { el.textContent = to.toLocaleString(); return; }
    const t0 = performance.now();
    const tick = (t) => {
      const k = Math.min(1, (t - t0) / 1400), e = 1 - Math.pow(1 - k, 3);
      el.textContent = Math.round(to * e).toLocaleString();
      if (k < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
  whenSeen($("#tiles"), show);
}

function hbars(el, rows, cls = "") {
  const max = Math.max(...rows.map((r) => r.value)) || 1;
  el.innerHTML = rows.map((r) => `<div class="hb ${cls}" role="listitem" tabindex="0" aria-label="${esc(r.aria)}">
    <span class="lab">${esc(r.label)}${r.small ? `<small>${esc(r.small)}</small>` : ""}</span>
    <span class="track"><i class="fill" style="--w:${(100 * r.value) / max}%"></i></span>
    <span class="val">${r.val}</span><span class="tip" aria-hidden="true">${r.tip}</span></div>`).join("");
}

async function trapChart() {
  const data = await fetch("stats.json").then((r) => r.json()).catch(() => null);
  if (!data) { $("#trap-bars").innerHTML = '<p class="empty">stats.json not found; run scripts/stats.py.</p>'; return; }
  const rows = data.passports.filter((p) => p.trips).map((p) => ({ ...p, rate: p.traps / p.trips }))
    .sort((a, b) => b.rate - a.rate || b.trips - a.trips);
  const top = rows[0];
  const all = rows.reduce((s, p) => [s[0] + p.traps, s[1] + p.trips], [0, 0]);
  $("#hero-stat").innerHTML = `On the ${esc(top.name)} passport, the fastest flight is refused at a layover on ` +
    `<b>${pct(top.traps, top.trips)}%</b> of trips. <span>See the numbers →</span>`;
  $("#hero-stat").hidden = false;
  $("#trap-hero").innerHTML = `${pct(top.traps, top.trips)}%<small>of the trips on the ${esc(top.name)} passport</small>`;
  $("#trap-sub").textContent = `Share of trips where the fastest itinerary (up to two stops) has a layover that refuses ` +
    `that passport at boarding. Across all ${rows.length} passports: ${all[0]} of ${all[1].toLocaleString()} trips.`;
  hbars($("#trap-bars"), rows.map((p) => {
    const ex = p.examples[0];
    return {
      label: p.name, small: `from ${p.from}`, value: p.rate, val: `${pct(p.traps, p.trips)}%`,
      aria: `${p.name}: ${p.traps} of ${p.trips} fastest trips refused at a layover`,
      tip: `<b>${p.traps} of ${p.trips}</b> fastest trips refused at a layover` +
        (p.no_legal_route ? `; ${p.no_legal_route} have no legal route within two stops` : "") +
        (ex ? `<br>e.g. fastest ${esc(ex.fastest.join(" › "))}` +
          (ex.legal ? `, legal ${esc(ex.legal.join(" › "))} (+${hm(ex.extra_minutes)})` : ", no legal alternative") : ""),
    };
  }), "trap");
}

const UNLOCK_DOCS = ["US visa", "Schengen visa", "UK visa", "Canada visa"];
const UNLOCK_PASSPORTS = ["IN", "NG", "GH", "PK", "CN", "TR", "EG", "CO", "PH", "VN", "MA", "ID"];
async function unlockChart(doc) {
  $("#doc-seg").querySelectorAll("button").forEach((b) => b.setAttribute("aria-selected", b.textContent === doc));
  const r = await cypher(`UNWIND $pps AS pp
MATCH (pc:Country {code: pp})
OPTIONAL MATCH (:Document {kind: $doc})-[u:UNLOCKS]->(d:Country)
  WHERE u.access IN $ok AND (size(u.passports) = 0 OR pp IN u.passports) AND d <> pc
    AND NOT EXISTS { (pc)-[e:ENTRY]->(d) WHERE e.access IN $ok }
WITH pc, collect(DISTINCT d.name) AS adds
RETURN pc.name AS name, size(adds) AS n, adds ORDER BY n DESC, name`, { pps: UNLOCK_PASSPORTS, doc, ok: OK });
  const top = r.rows[0];
  $("#unlock-hero").innerHTML = `+${top.n}<small>countries for the ${esc(top.name)} passport with a ${esc(doc)}</small>`;
  hbars($("#unlock-bars"), r.rows.map((x) => ({
    label: x.name, value: x.n, val: `+${x.n}`, aria: `${x.name}: ${doc} opens ${x.n} more countries`,
    tip: x.n ? `<b>+${x.n}</b> with a ${esc(doc)}: ${esc(x.adds.slice().sort().slice(0, 12).join(", "))}${x.n > 12 ? "…" : ""}`
      : `No extra countries with a ${esc(doc)}`,
  })));
}

async function evalChart() {
  const d = await fetch("eval.json").then((r) => r.json()).catch(() => null);
  if (!d || !d.models.length) return;
  const sum = (k) => d.models.reduce((s, m) => s + m[k].correct, 0), n = d.models.reduce((s, m) => s + m.mcp.n, 0);
  $("#ev-mem").textContent = `${pct(sum("memory"), n)}%`;
  $("#ev-mcp").textContent = `${pct(sum("mcp"), n)}%`;
  const part = (s) => `transit ${s.transit[0]}/${s.transit[1]}, entry ${s.enter[0]}/${s.enter[1]}, team ${s.team[0]}/${s.team[1]}`;
  $("#ev-bars").innerHTML = d.models.map((m) => `<div class="ev-row" role="listitem" tabindex="0"
      aria-label="${esc(m.model)}: ${m.memory.correct} from memory, ${m.mcp.correct} with Borderless, out of ${m.mcp.n}">
    <span class="lab">${esc(m.model)}</span>
    <span class="ev-pair">
      <span class="ev-bar mem"><i class="fill" style="--w:${(100 * m.memory.correct) / m.memory.n}%"></i><span class="v">${m.memory.correct}</span></span>
      <span class="ev-bar mcp"><i class="fill" style="--w:${(100 * m.mcp.correct) / m.mcp.n}%"></i><span class="v">${m.mcp.correct}</span></span>
    </span>
    <span class="tip" aria-hidden="true">From memory: ${part(m.memory)}; said yes wrongly ${m.memory.wrong_yes}×, no wrongly ${m.memory.wrong_no}×
      <br><b>With Borderless:</b> ${part(m.mcp)}; wrong yes ${m.mcp.wrong_yes}×, wrong no ${m.mcp.wrong_no}×, ${m.mcp.avg_tool_calls} tool calls per answer</span>
  </div>`).join("");
  $("#ev-note").textContent = `${d.questions} questions: 80 transit, 80 entry with a held document, 40 whole-team. ` +
    `From memory the models mostly said no to trips the rules allow (a missed option); with the tools every answer ` +
    `came from at least one tool call. An independent agent that answered 30 of them from official pages only agrees with the graph on 28, ` +
    `disagrees on none, and is unsure on 2 (eval/spotcheck-30.jsonl).`;
}
whenSeen($("#agents"), () => $("#agents").classList.add("go"));

function setupNumbers() {
  const trap = trapChart();
  $("#doc-seg").innerHTML = UNLOCK_DOCS.map((d) => `<button type="button" role="tab">${esc(d)}</button>`).join("");
  $("#doc-seg").querySelectorAll("button").forEach((b) => (b.onclick = () => unlockChart(b.textContent)));
  return Promise.all([trap, unlockChart(UNLOCK_DOCS[0]), evalChart()]);
}

// ---------- how it works: Cypher console ----------
const EXAMPLES = [
  ["Your team, as a graph", `MATCH (:Team {name: 'web'})<-[:MEMBER_OF]-(p:Person)-[:CITIZEN_OF]->(c:Country)
OPTIONAL MATCH (p)-[:HOLDS]->(d:Document)
RETURN p.name AS person, c.name AS passport, collect(d.kind) AS holds`],
  ["Where Kofi's Ghanaian passport needs an airport transit visa", `MATCH (:Country {code: 'GH'})-[t:TRANSIT_VISA]->(hub:Country)
RETURN hub.name AS hub, t.exempt AS unless_holding, t.source_url AS source
ORDER BY hub`],
  ["What a US visa opens for Indian passports", `MATCH (:Document {kind: 'US visa'})-[u:UNLOCKS]->(c:Country)
WHERE size(u.passports) = 0 OR 'IN' IN u.passports
RETURN c.name AS country, u.access AS access, u.days AS days, u.source_url AS source
ORDER BY country`],
  ["Hubs with no airside transit", `MATCH (c:Country) WHERE c.no_sterile_transit
RETURN c.name AS country, c.transit_rule AS rule, c.transit_source AS source`],
  ["Busiest airports", `MATCH (a:Airport)-[:IN]->(c:Country)
RETURN a.iata AS iata, a.city AS city, c.name AS country, a.degree AS routes_out
ORDER BY routes_out DESC LIMIT 10`],
  ["Direct flights IST → anywhere a Ghanaian can enter visa-free", `MATCH (:Airport {iata: 'IST'})-[f:FLIGHT]->(a:Airport)-[:IN]->(d:Country)
MATCH (:Country {code: 'GH'})-[e:ENTRY]->(d) WHERE e.access IN ['free', 'voa', 'eta']
RETURN d.name AS country, a.iata AS airport, f.minutes AS minutes, e.access AS access
ORDER BY minutes LIMIT 15`],
];

function cell(v) {
  if (v === null || v === undefined) return '<span class="nil">null</span>';
  if (Array.isArray(v)) return esc(v.map((x) => (typeof x === "object" ? JSON.stringify(x) : x)).join(", "));
  if (typeof v === "object") return esc(JSON.stringify(v));
  const t = String(v);
  return /^https?:\/\//.test(t) ? `<a href="${esc(t)}" target="_blank" rel="noopener">${esc(t.replace(/^https?:\/\/(www\.)?/, "").slice(0, 38))}…</a>` : esc(t);
}

async function runQuery() {
  const q = $("#q").value.trim();
  if (!q) return;
  $("#q-run").disabled = true;
  $("#q-meta").textContent = "running…";
  try {
    const r = await cypher(q);
    const cols = r.columns && r.columns.length ? r.columns : Object.keys(r.rows[0] || {});
    const shown = r.rows.slice(0, 200);
    $("#q-meta").textContent = `${r.rows.length.toLocaleString()} row${r.rows.length === 1 ? "" : "s"} · ${r.ms.toFixed(1)} ms in Relate (WASM)` +
      (r.rows.length > shown.length ? " · first 200 shown" : "");
    $("#q-out").innerHTML = shown.length ? `<table><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${shown.map((row) => `<tr>${cols.map((c) => `<td>${cell(row[c])}</td>`).join("")}</tr>`).join("")}</tbody></table>`
      : '<p class="empty">No rows.</p>';
  } catch (e) {
    $("#q-meta").textContent = "error";
    $("#q-out").innerHTML = `<p class="error">${esc(e.message)}</p>`;
  } finally {
    $("#q-run").disabled = false;
  }
}

function setupConsole() {
  $("#examples").innerHTML = EXAMPLES.map(([t], i) => `<button type="button" class="ex" data-i="${i}">${esc(t)}</button>`).join("");
  $("#examples").querySelectorAll(".ex").forEach((b) => (b.onclick = () => { $("#q").value = EXAMPLES[+b.dataset.i][1]; runQuery(); }));
  $("#q").value = EXAMPLES[1][1];
  $("#q").onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); runQuery(); } };
  $("#q-run").onclick = runQuery;
  $("#q-run").disabled = false;
}

// ---------- boot ----------
// example teams are the tabs of the app window; picking one re-plans straight away
$("#tabs").innerHTML = Object.keys(PRESETS).map((k, i) =>
  `<button type="button" role="tab" aria-selected="${i === 0}">${esc(k)}</button>`).join("");
$("#tabs").querySelectorAll("button").forEach((b) => (b.onclick = () => {
  $("#tabs").querySelectorAll("button").forEach((x) => x.setAttribute("aria-selected", x === b));
  team = structuredClone(PRESETS[b.textContent]); lastMeetCount = null; renderTeam();
  if (!$("#run").disabled) run();
}));
$("#add").onclick = () => { team.push({ name: "", passport: "TR", home: "", holds: [] }); renderTeam(); };
$("#run").onclick = run;
addEventListener("resize", () => {
  if (!world) return;
  drawMap(); paintLand(); drawHomes(homesData); drawCities();
  arcsData.forEach((a) => drawArc(a.coords, a.bad, false));
  refusedData.forEach(([lat, lon, label]) => markRefused(lat, lon, false, 0, label));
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
citedRules = stats.rules;
$("#loader").classList.add("done");
$("#built").textContent = `relate-wasm · graph built in this tab in ${(loaded.ms / 1000).toFixed(1)} s · ` +
  `${stats.flights.toLocaleString()} flights · ${stats.rules.toLocaleString()} cited rules`;
setupConsole();
$("#run").disabled = false;
// counters, schema and charts first (a few ms of Cypher), then the default team's answer
const tNum = performance.now();
Promise.all([drawSchema(), setupNumbers()]).then(() => console.log(`numbers ready in ${Math.round(performance.now() - tNum)} ms`));
run();
