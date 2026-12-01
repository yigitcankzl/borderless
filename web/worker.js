// Relate runs here, off the page thread. The graph is rebuilt in memory from graph.json with the
// statements in queries.json ("load"), then every question is one of the shared Cypher queries.
import init, { RelateDb } from "https://cdn.jsdelivr.net/npm/@relate/relate-wasm@1.4.0/relate.js";

let db, spec;

function ex(query, params) {
  const r = JSON.parse(db.execute(query, params ? JSON.stringify(params) : null));
  if (r.error || r.errors) throw new Error(JSON.stringify(r.error || r.errors).slice(0, 500));
  return r;
}

async function load() {
  const t0 = performance.now();
  const [, graph, s] = await Promise.all([
    init(),
    fetch("graph.json").then((r) => r.json()),
    fetch("queries.json").then((r) => r.json()),
  ]);
  spec = s;
  db = new RelateDb();
  for (const q of spec.indexes) ex(q);
  for (const step of spec.steps) {
    const rows = graph[step];
    postMessage({ type: "progress", step, done: 0, total: rows.length });
    for (let i = 0; i < rows.length; i += 4000) {
      for (const q of spec.load[step]) ex(q, { rows: rows.slice(i, i + 4000) });
      postMessage({ type: "progress", step, done: Math.min(i + 4000, rows.length), total: rows.length });
    }
  }
  for (const q of spec.fulltext || []) ex(q);  // places (misspelt names) and source quotes
  return { ms: performance.now() - t0, queries: spec.queries };
}

onmessage = async ({ data }) => {
  const { id, op } = data;
  try {
    let result;
    if (op === "load") result = await load();
    else {
      const query = op === "named" ? spec.queries[data.name] : data.cypher;
      const t = performance.now();
      const r = ex(query, { ok: spec.ok, ...data.params });
      result = { rows: r.rows, columns: r.columns, ms: performance.now() - t, cypher: query };
    }
    postMessage({ id, result });
  } catch (e) {
    postMessage({ id, error: String(e && e.message ? e.message : e) });
  }
};
