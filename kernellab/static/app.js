const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (v) => (Number.isInteger(v) ? String(v) : Number(v).toFixed(4).replace(/0+$/, "").replace(/\.$/, ""));
const label = (s) => s.replaceAll("_", " ");

let catalog = [];
let lastWorkload = null;

async function api(path, options) {
  const response = await fetch(path, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const d = body.detail;
    throw new Error(Array.isArray(d) ? d.map((e) => e.msg).join("; ") : d || response.statusText);
  }
  return body;
}

const currentModule = () => catalog.find((m) => m.module === $("#module").value);

function fillAlgorithms() {
  const module = currentModule();
  $("#algorithm").replaceChildren(...module.algorithms.map((a) => new Option(label(a.name), a.name)));
  fillParams();
  refreshHistory();
}

function fillParams() {
  const algorithm = currentModule().algorithms.find((a) => a.name === $("#algorithm").value);
  $("#params").value = JSON.stringify(algorithm.default_params, null, 2);
}

function readParams() {
  try {
    return JSON.parse($("#params").value);
  } catch {
    throw new Error("Workload JSON is invalid.");
  }
}

async function runOne(algorithm, params) {
  return api("/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ module: $("#module").value, algorithm, params }),
  });
}

function showResult(result) {
  $("#result-title").textContent = `· ${label(result.algorithm)} · run #${result.run_id} · workload #${result.workload_id}`;
  const rows = Object.entries(result.metrics)
    .map(([k, v]) => `<tr><td>${esc(label(k))}</td><td class="num">${esc(fmt(v))}</td></tr>`).join("");
  $("#metrics").innerHTML = `<table><tr><th>Metric</th><th class="num">Value</th></tr>${rows}</table>`;
  $("#metrics").classList.remove("muted");
  $("#details").textContent = JSON.stringify({ details: result.details, events: result.events }, null, 2);
  $("#details-box").hidden = false;

  const previous = $("#metric").value;
  const names = Object.keys(result.metrics);
  $("#metric").replaceChildren(...names.map((m) => new Option(label(m), m)));
  if (names.includes(previous)) $("#metric").value = previous;
  lastWorkload = result.workload_id;
  $("#metric-label").hidden = false;
}

async function refreshRanking() {
  if (lastWorkload === null || !$("#metric").value) return;
  const params = new URLSearchParams({ module: $("#module").value, metric: $("#metric").value, workload_id: lastWorkload });
  const rows = await api(`/compare?${params}`);
  if (!rows.length) { $("#ranking").textContent = "No runs for this metric yet."; return; }
  const values = rows.map((r) => Math.abs(r.value));
  const max = Math.max(...values) || 1;
  $("#ranking").innerHTML = `<p class="muted">${rows[0].better} is better · workload #${lastWorkload}</p>
    <table><tr><th>#</th><th>Algorithm</th><th></th><th class="num">Value</th></tr>${rows.map((r) => `
      <tr class="${r.rank === 1 ? "rank1" : ""}"><td>${r.rank}</td><td>${esc(label(r.algorithm))}</td>
      <td style="width:40%"><div class="bar" style="width:${(Math.abs(r.value) / max) * 100}%"></div></td>
      <td class="num">${esc(fmt(r.value))}</td></tr>`).join("")}</table>`;
  $("#ranking").classList.remove("muted");
}

async function refreshHistory() {
  const runs = await api(`/history?module=${encodeURIComponent($("#module").value)}&limit=15`);
  $("#history").innerHTML = runs.length
    ? `<table><tr><th>Run</th><th>Algorithm</th><th>Workload</th><th>Metrics</th><th>When</th></tr>${runs.map((r) => `
        <tr><td>#${r.id}</td><td>${esc(label(r.algorithm))}</td><td><span class="tag">#${r.workload_id}</span></td>
        <td>${Object.entries(r.metrics).slice(0, 3).map(([k, v]) => `${esc(label(k))}: ${esc(fmt(v))}`).join(" · ")}</td>
        <td>${new Date(r.created_at).toLocaleTimeString()}</td></tr>`).join("")}</table>`
    : "No stored runs for this module yet.";
}

async function guarded(button, task) {
  $("#error").textContent = "";
  button.disabled = true;
  try { await task(); } catch (e) { $("#error").textContent = e.message; } finally { button.disabled = false; }
}

$("#run").onclick = () => guarded($("#run"), async () => {
  showResult(await runOne($("#algorithm").value, readParams()));
  await Promise.all([refreshRanking(), refreshHistory()]);
});

$("#run-all").onclick = () => guarded($("#run-all"), async () => {
  const params = readParams();
  let last;
  for (const a of currentModule().algorithms) {
    try { last = await runOne(a.name, params); } catch { /* e.g. buddy needs different params */ }
  }
  if (!last) throw new Error("No algorithm in this module accepts this workload.");
  showResult(last);
  await Promise.all([refreshRanking(), refreshHistory()]);
});

$("#module").onchange = fillAlgorithms;
$("#algorithm").onchange = fillParams;
$("#metric").onchange = () => refreshRanking().catch((e) => ($("#error").textContent = e.message));

(async () => {
  try {
    catalog = await api("/algorithms");
    $("#module").replaceChildren(...catalog.map((m) => new Option(m.label, m.module)));
    fillAlgorithms();
  } catch (e) {
    $("#error").textContent = `Could not load algorithms: ${e.message}`;
  }
})();
