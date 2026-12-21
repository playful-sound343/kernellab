const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (v) => (Number.isInteger(v) ? String(v) : Number(v).toFixed(3).replace(/0+$/, "").replace(/\.$/, ""));
const label = (s) => s.replaceAll("_", " ");

let catalog = [];
let moduleName = "";
let algorithmName = "";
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

const currentModule = () => catalog.find((m) => m.module === moduleName);

function toggles(container, items, selected, onPick) {
  container.replaceChildren(...items.map(([value, text]) => {
    const button = document.createElement("button");
    button.textContent = text;
    button.setAttribute("aria-pressed", String(value === selected));
    button.onclick = () => onPick(value);
    return button;
  }));
}

function pickModule(name) {
  moduleName = name;
  lastWorkload = null;
  toggles($("#modules"), catalog.map((m) => [m.module, m.label]), moduleName, pickModule);
  $("#result").hidden = true;
  $("#compare").hidden = true;
  pickAlgorithm(currentModule().algorithms[0].name);
  refreshHistory().catch(showError);
}

function pickAlgorithm(name) {
  algorithmName = name;
  const module = currentModule();
  toggles($("#algorithms"), module.algorithms.map((a) => [a.name, label(a.name)]), name, pickAlgorithm);
  $("#params").value = JSON.stringify(module.algorithms.find((a) => a.name === name).default_params, null, 1);
}

function readParams() {
  try {
    return JSON.parse($("#params").value);
  } catch {
    throw new Error("Workload JSON is invalid.");
  }
}

const runOne = (algorithm, params) => api("/run", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ module: moduleName, algorithm, params }),
});

/* ---------- pictures ---------- */

const track = (segments, total) => `<div class="track">${segments.map((s) =>
  `<div class="seg ${s.kind || ""}" style="width:${(s.size / total) * 100}%" title="${esc(s.title)}">${esc(s.text)}</div>`).join("")}</div>`;

function gantt(result) {
  const events = result.events;
  const segments = [];
  let clock = 0;
  events.forEach((event, i) => {
    if (event.event_type !== "dispatch") return;
    const end = events[i + 1].tick;
    const pid = event.payload.pid;
    if (event.tick > clock) segments.push({ size: event.tick - clock, text: "idle", title: "idle", kind: "free" });
    segments.push({ size: end - event.tick, text: pid, title: `${pid}: ${event.tick} to ${end}`, kind: segments.length % 2 ? "alt" : "" });
    clock = end;
  });
  return `${track(segments, clock)}<p>CPU timeline from tick 0 to ${clock}.</p>`;
}

function frameGrid(result) {
  const steps = result.events.slice(0, 80);
  const height = Math.max(...steps.map((s) => s.payload.frames.length));
  const head = steps.map((s) => `<th>${s.payload.page}${s.payload.write ? "w" : ""}</th>`).join("");
  const rows = Array.from({ length: height }, (_, row) => `<tr>${steps.map((s) => {
    const page = s.payload.frames[row];
    const kind = page !== s.payload.page ? "" : s.event_type === "page_fault" ? "new" : "hit";
    return `<td class="${kind}">${page ?? ""}</td>`;
  }).join("")}</tr>`).join("");
  const real = result.details.page_size
    ? ` Each page is ${result.details.page_size} bytes of real memory; contents intact after swapping: ${result.details.data_intact ? "yes" : "NO"}.`
    : "";
  return `<table class="frames"><tr>${head}</tr>${rows}</table><p>Columns are accesses, rows are frames. Orange is a page fault.${real}</p>`;
}

function memoryMap(result) {
  const d = result.details;
  let blocks;
  let total;
  if (d.blocks) {
    total = d.arena;
    blocks = d.blocks.map((b) => ({ start: b.offset, size: b.size, used: b.used }));
  } else {
    const used = (d.placements || []).map((p) => ({ start: p.start, size: d.free_lists ? p.block_size : p.request, used: true }));
    const free = d.free_lists
      ? Object.entries(d.free_lists).flatMap(([size, starts]) => starts.map((start) => ({ start, size: Number(size), used: false })))
      : d.free_blocks.map((b) => ({ start: b.start, size: b.size, used: false }));
    blocks = [...used, ...free].sort((a, b) => a.start - b.start);
    total = blocks.reduce((sum, b) => sum + b.size, 0);
  }
  return `${track(blocks.map((b) => ({ size: b.size, text: b.size, title: `${b.used ? "used" : "free"}, ${b.size} at ${b.start}`, kind: b.used ? "" : "free" })), total)}
    <p>Memory from low to high addresses. Coloured blocks are allocated, grey blocks are free.</p>`;
}

function picture(result) {
  if (result.module === "cpu") return gantt(result);
  if (result.module === "vm" || result.module === "real_vm") return frameGrid(result);
  if (result.module === "memory" || result.module === "real_heap") return memoryMap(result);
  return "";
}

/* ---------- panels ---------- */

function showResult(result) {
  $("#result").hidden = false;
  $("#result-title").textContent = `${label(result.algorithm)}, run #${result.run_id}`;
  $("#metrics").innerHTML = Object.entries(result.metrics)
    .map(([k, v]) => `<div class="card"><b>${esc(fmt(v))}</b><span>${esc(label(k))}</span></div>`).join("");
  $("#visual").innerHTML = picture(result);
  $("#details").textContent = JSON.stringify({ details: result.details, events: result.events }, null, 2);
  const previous = $("#metric").value;
  const names = Object.keys(result.metrics);
  $("#metric").replaceChildren(...names.map((m) => new Option(label(m), m)));
  if (names.includes(previous)) $("#metric").value = previous;
  lastWorkload = result.workload_id;
}

async function refreshRanking() {
  if (lastWorkload === null || !$("#metric").value) return;
  const query = new URLSearchParams({ module: moduleName, metric: $("#metric").value, workload_id: lastWorkload });
  const rows = await api(`/compare?${query}`);
  $("#compare").hidden = rows.length === 0;
  const max = Math.max(...rows.map((r) => Math.abs(r.value))) || 1;
  $("#ranking").innerHTML = rows.length ? `<p class="muted">${rows[0].better} is better</p>
    <table class="list"><tr><th>Rank</th><th>Algorithm</th><th></th><th>Value</th></tr>${rows.map((r) => `
      <tr><td>${r.rank}</td><td>${esc(label(r.algorithm))}</td>
      <td style="width:45%"><div class="bar" style="width:${(Math.abs(r.value) / max) * 100}%"></div></td>
      <td>${esc(fmt(r.value))}</td></tr>`).join("")}</table>` : "";
}

async function refreshHistory() {
  const runs = await api(`/history?module=${encodeURIComponent(moduleName)}&limit=10`);
  $("#history").innerHTML = runs.length
    ? `<table class="list"><tr><th>Run</th><th>Algorithm</th><th>Workload</th><th>Metrics</th></tr>${runs.map((r) => `
        <tr><td>#${r.id}</td><td>${esc(label(r.algorithm))}</td><td>#${r.workload_id}</td>
        <td>${Object.entries(r.metrics).slice(0, 3).map(([k, v]) => `${esc(label(k))} ${esc(fmt(v))}`).join(", ")}</td></tr>`).join("")}</table>`
    : "No runs for this module yet.";
}

const mb = (bytes) => (bytes ? `${fmt(Math.round(bytes / 1048576))} MB` : "-");

async function refreshProcesses() {
  const snap = await api("/snapshots/latest?top=15");
  if (!snap) return;
  const max = Math.max(...snap.processes.map((p) => p.rss_bytes)) || 1;
  $("#processes").innerHTML = `<p>${snap.process_count} processes from ${esc(snap.source)} at ${esc(new Date(snap.taken_at).toLocaleString())}. Largest working sets first; shared pages count once per process.</p>
    <table class="list"><tr><th>Process</th><th>PID</th><th>Working set</th><th></th><th>Private</th><th>CPU %</th><th>Faults/s</th><th>Threads</th></tr>${snap.processes.map((p) => `
      <tr><td>${esc(p.name)}</td><td>${esc(p.pid)}</td><td>${mb(p.rss_bytes)}</td>
      <td style="width:20%"><div class="bar" style="width:${(p.rss_bytes / max) * 100}%"></div></td>
      <td>${mb(p.private_bytes)}</td><td>${esc(fmt(p.cpu_percent ?? 0))}</td><td>${esc(fmt(p.page_faults_per_sec ?? 0))}</td><td>${p.threads || "-"}</td></tr>`).join("")}</table>`;
}

$("#capture").onclick = () => guarded($("#capture"), async () => {
  await api("/snapshots/capture", { method: "POST" });
  await refreshProcesses();
});

const showError = (error) => ($("#error").textContent = error.message);

async function guarded(button, task) {
  $("#error").textContent = "";
  button.disabled = true;
  try { await task(); } catch (e) { showError(e); } finally { button.disabled = false; }
}

$("#run").onclick = () => guarded($("#run"), async () => {
  showResult(await runOne(algorithmName, readParams()));
  await Promise.all([refreshRanking(), refreshHistory()]);
});

$("#run-all").onclick = () => guarded($("#run-all"), async () => {
  const params = readParams();
  let shown;
  for (const a of currentModule().algorithms) {
    try {
      const result = await runOne(a.name, params);
      if (!shown || a.name === algorithmName) shown = result;
    } catch { /* e.g. buddy needs different params */ }
  }
  if (!shown) throw new Error("No algorithm in this module accepts this workload.");
  showResult(shown);
  await Promise.all([refreshRanking(), refreshHistory()]);
});

$("#metric").onchange = () => refreshRanking().catch(showError);

(async () => {
  try {
    catalog = await api("/algorithms");
    pickModule((catalog.find((m) => m.module === "real_heap") || catalog[0]).module);
    $("#run-all").click();
    if ((await api("/config")).public) {
      $("#your-machine").hidden = false;
    } else {
      $("#machine").hidden = false;
      await refreshProcesses();
    }
  } catch (e) {
    showError(new Error(`Could not load algorithms: ${e.message}`));
  }
})();
