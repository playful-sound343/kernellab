const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (v) => (Number.isInteger(v) ? String(v) : Number(v).toFixed(3).replace(/0+$/, "").replace(/\.$/, ""));
const label = (s) => s.replaceAll("_", " ");
const mb = (bytes) => (bytes ? `${fmt(Math.round(bytes / 1048576))} MB` : "-");

const BLURBS = {
  cpu: "Which process runs when. Compare waiting, turnaround and response time on one workload.",
  memory: "Placing requests into fixed blocks with first, best and worst fit, and with a buddy allocator.",
  vm: "Page replacement when there are fewer frames than pages.",
  deadlock: "Find a cycle in a wait-for graph, or check that a state is safe with the banker's algorithm.",
  sync: "A bounded buffer, dining philosophers and a shared counter race.",
  real_vm: "A pager on real memory. Each access can raise a hardware page fault, handled in a SIGSEGV handler in C++.",
  real_heap: "A heap allocator over an mmap arena, written in C++ and run on Linux.",
};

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
const plainLabel = (m) => m.label.replace(/ \(C\+\+\)$/, "").replace(/^Real /, "");

function renderModules() {
  const nav = $("#modules");
  nav.replaceChildren();
  const group = (title, items) => {
    if (!items.length) return;
    const heading = document.createElement("div");
    heading.className = "group";
    heading.textContent = title;
    nav.append(heading, ...items.map((m) => {
      const button = document.createElement("button");
      button.textContent = plainLabel(m);
      button.setAttribute("aria-pressed", String(m.module === moduleName));
      button.onclick = () => pickModule(m.module);
      return button;
    }));
  };
  group("Simulated", catalog.filter((m) => !m.module.startsWith("real_")));
  group("Real memory, C++", catalog.filter((m) => m.module.startsWith("real_")));
}

function renderAlgorithms() {
  $("#algorithms").replaceChildren(...currentModule().algorithms.map((a) => {
    const button = document.createElement("button");
    button.textContent = label(a.name);
    button.setAttribute("aria-pressed", String(a.name === algorithmName));
    button.onclick = () => pickAlgorithm(a.name);
    return button;
  }));
}

function pickModule(name) {
  moduleName = name;
  lastWorkload = null;
  const module = currentModule();
  $("#title").textContent = plainLabel(module);
  $("#blurb").textContent = BLURBS[name] || "";
  renderModules();
  $("#result").hidden = true;
  $("#compare").hidden = true;
  pickAlgorithm(module.algorithms[0].name);
  refreshHistory().catch(showError);
}

function pickAlgorithm(name) {
  algorithmName = name;
  renderAlgorithms();
  $("#params").value = JSON.stringify(currentModule().algorithms.find((a) => a.name === name).default_params, null, 1);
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

const hex = (n) => `0x${Math.round(n).toString(16).padStart(4, "0")}`;

function track(segments, total, tick) {
  const bar = segments.map((s) =>
    `<div class="seg ${s.kind || ""}" style="flex:${s.size} 1 0" title="${esc(s.title)}">${esc(s.text)}</div>`).join("");
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => `<span>${esc(tick(total * f))}</span>`).join("");
  return `<div class="track">${bar}</div><div class="ticks" aria-hidden="true">${ticks}</div>`;
}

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
  return `${track(segments, clock, (t) => `t=${Math.round(t)}`)}<p class="note">CPU timeline, tick 0 to ${clock}.</p>`;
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
    ? ` Each page is ${result.details.page_size} bytes of real memory. Contents intact after swapping: ${result.details.data_intact ? "yes" : "no"}.`
    : "";
  return `<table class="frames"><tr>${head}</tr>${rows}</table><p class="note">Columns are accesses, rows are frames. Amber is a page fault.${real}</p>`;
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
  const segments = blocks.map((b) => ({ size: b.size, text: b.size, title: `${b.used ? "used" : "free"}, ${b.size} bytes at ${hex(b.start)}`, kind: b.used ? "" : "free" }));
  return `${track(segments, total, hex)}<p class="note">Addresses run from low to high. Amber is allocated, grey is free.</p>`;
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
  $("#result-title").textContent = label(result.algorithm);
  $("#result-run").textContent = `run #${result.run_id}`;
  $("#metrics").innerHTML = Object.entries(result.metrics)
    .map(([k, v]) => `<div class="stat"><b>${esc(fmt(v))}</b><span>${esc(label(k))}</span></div>`).join("");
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
  $("#ranking").innerHTML = rows.length ? `<p class="muted" style="margin-bottom:8px">${esc(rows[0].better)} is better</p>
    <table class="list"><tr><th>Algorithm</th><th class="meter"></th><th class="num">Value</th></tr>${rows.map((r) => `
      <tr class="${r.rank === 1 ? "best" : ""}"><td>${esc(label(r.algorithm))}</td>
      <td class="meter"><i style="width:${(Math.abs(r.value) / max) * 100}%"></i></td>
      <td class="num">${esc(fmt(r.value))}</td></tr>`).join("")}</table>` : "";
}

async function refreshHistory() {
  const runs = await api(`/history?module=${encodeURIComponent(moduleName)}&limit=10`);
  $("#history").innerHTML = runs.length
    ? `<table class="list">${runs.map((r) => `
        <tr><td class="addr mono">#${r.id}</td><td>${esc(label(r.algorithm))}</td>
        <td class="mono muted">${Object.entries(r.metrics).slice(0, 3).map(([k, v]) => `${esc(label(k))} ${esc(fmt(v))}`).join("  ·  ")}</td></tr>`).join("")}</table>`
    : "No runs for this module yet.";
}

async function refreshProcesses() {
  const snap = await api("/snapshots/latest?top=15");
  if (!snap) return;
  const max = Math.max(...snap.processes.map((p) => p.rss_bytes)) || 1;
  $("#processes").innerHTML = `<p style="margin-bottom:12px">${snap.process_count} processes from ${esc(snap.source)}, ${esc(new Date(snap.taken_at).toLocaleString())}. Largest working sets first.</p>
    <table class="list"><tr><th>Process</th><th class="num">PID</th><th class="num">Working set</th><th class="meter"></th><th class="num">Private</th><th class="num">CPU %</th><th class="num">Faults/s</th><th class="num">Threads</th></tr>${snap.processes.map((p) => `
      <tr><td>${esc(p.name)}</td><td class="num addr">${esc(p.pid)}</td><td class="num">${mb(p.rss_bytes)}</td>
      <td class="meter"><i style="width:${(p.rss_bytes / max) * 100}%"></i></td>
      <td class="num">${mb(p.private_bytes)}</td><td class="num">${esc(fmt(p.cpu_percent ?? 0))}</td><td class="num">${esc(fmt(p.page_faults_per_sec ?? 0))}</td><td class="num">${p.threads || "-"}</td></tr>`).join("")}</table>`;
}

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

$("#capture").onclick = () => guarded($("#capture"), async () => {
  await api("/snapshots/capture", { method: "POST" });
  await refreshProcesses();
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
