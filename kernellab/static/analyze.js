// Turns winproc output into findings. Runs in the browser; the file is never uploaded.
const MB = 1048576;

function parseRecording(text) {
  const data = JSON.parse(text.replace(/^\uFEFF/, ""));
  const snapshots = data.snapshots || [data];
  if (!snapshots.length || !snapshots.every((s) => Array.isArray(s.processes) && !Number.isNaN(Date.parse(s.taken_at)))) {
    throw new Error("This is not a winproc snapshot or recording.");
  }
  return snapshots;
}

// Least-squares slope of y against x.
function slope(xs, ys) {
  const n = xs.length;
  const mx = xs.reduce((a, b) => a + b, 0) / n;
  const my = ys.reduce((a, b) => a + b, 0) / n;
  const den = xs.reduce((a, x) => a + (x - mx) ** 2, 0);
  return den ? xs.reduce((a, x, i) => a + (x - mx) * (ys[i] - my), 0) / den : 0;
}

const mean = (values) => values.reduce((a, b) => a + b, 0) / values.length;

function analyze(snapshots) {
  const start = Date.parse(snapshots[0].taken_at);
  const seconds = (Date.parse(snapshots[snapshots.length - 1].taken_at) - start) / 1000;
  const series = new Map();
  for (const snap of snapshots) {
    const time = (Date.parse(snap.taken_at) - start) / 1000;
    for (const p of snap.processes) {
      if (p.accessible === false) continue;
      const key = `${p.pid}:${p.started || p.name}`;
      if (!series.has(key)) series.set(key, []);
      series.get(key).push({ ...p, time });
    }
  }

  const findings = [];
  const add = (severity, title, p, detail) => findings.push({ severity, title, process: p.name, pid: p.pid, detail });
  // Trends need several samples over some time; a single snapshot cannot show them.
  const trends = snapshots.length >= 5 && seconds >= 30;
  for (const points of series.values()) {
    const last = points[points.length - 1];
    const cpu = mean(points.map((p) => p.cpu_percent || 0));
    const faults = mean(points.map((p) => p.page_faults_per_sec || 0));
    if (cpu >= 20) add("high", "High CPU use", last, `${cpu.toFixed(1)}% of all cores on average`);
    if (faults >= 5000) add("medium", "Heavy page faulting", last, `${Math.round(faults)} faults per second on average`);
    if (!trends || points.length < 5) continue;
    const first = points[0];
    const grown = (last.private_bytes - first.private_bytes) / MB;
    const rising = points.slice(1).filter((p, i) => p.private_bytes >= points[i].private_bytes).length / (points.length - 1);
    if (grown >= 20 && rising >= 0.8) {
      const perMinute = slope(points.map((p) => p.time), points.map((p) => p.private_bytes / MB)) * 60;
      add("high", "Memory keeps growing", last,
        `private memory up ${grown.toFixed(0)} MB, about ${perMinute.toFixed(0)} MB per minute`);
    }
    if (last.threads - first.threads >= 20) {
      add("medium", "Thread count growing", last, `${first.threads} to ${last.threads} threads`);
    }
  }

  const latest = snapshots[snapshots.length - 1];
  const free = latest.memory_available_bytes / latest.memory_total_bytes;
  if (free < 0.1) {
    findings.push({ severity: "high", title: "The machine is low on memory", process: "system", pid: "",
      detail: `${(free * 100).toFixed(0)}% of physical memory is available` });
  }
  findings.sort((a, b) => (a.severity === b.severity ? 0 : a.severity === "high" ? -1 : 1));

  const groups = new Map();
  for (const p of latest.processes) {
    if (p.accessible === false) continue;
    const g = groups.get(p.name) || { name: p.name, count: 0, rss: 0, private: 0, cpu: 0, faults: 0 };
    g.count += 1;
    g.rss += p.rss_bytes || 0;
    g.private += p.private_bytes || 0;
    g.cpu += p.cpu_percent || 0;
    g.faults += p.page_faults_per_sec || 0;
    groups.set(p.name, g);
  }
  return {
    samples: snapshots.length, seconds, trends, findings,
    processes: latest.processes.length,
    readable: latest.processes.filter((p) => p.accessible !== false).length,
    applications: [...groups.values()].sort((a, b) => b.private - a.private),
  };
}

function toCsv(applications) {
  // A leading =, +, - or @ would be run as a formula by spreadsheet programs.
  const cell = (v) => `"${String(v).replace(/^[=+\-@]/, "'$&").replaceAll('"', '""')}"`;
  const rows = applications.map((a) => [a.name, a.count, Math.round(a.rss / MB), Math.round(a.private / MB),
    a.cpu.toFixed(2), a.faults.toFixed(1)]);
  return [["application", "processes", "working_set_mb", "private_mb", "cpu_percent", "faults_per_sec"], ...rows]
    .map((row) => row.map(cell).join(",")).join("\n");
}

if (typeof module !== "undefined") module.exports = { parseRecording, analyze, toCsv };
