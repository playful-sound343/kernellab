const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let report = null;

function show(r) {
  const span = r.samples > 1 ? `${r.samples} samples over ${Math.round(r.seconds)} seconds` : "One snapshot";
  const note = r.trends ? "" : " Growth over time needs at least 5 samples across 30 seconds.";
  $("#findings").hidden = false;
  $("#findings").innerHTML = `<h2>${r.findings.length} finding${r.findings.length === 1 ? "" : "s"}</h2>
    <p class="muted" style="margin-bottom:16px">${span}, ${r.readable} of ${r.processes} processes readable. These are screening rules over a short window, not proof of a fault.${note}</p>
    ${r.findings.length ? `<table class="list"><tr><th>Finding</th><th>Process</th><th class="num">PID</th><th>Evidence</th></tr>${r.findings.map((f) => `
      <tr><td><span class="sev ${esc(f.severity)}"></span>${esc(f.title)}</td><td>${esc(f.process)}</td><td class="num addr">${esc(f.pid)}</td><td class="muted">${esc(f.detail)}</td></tr>`).join("")}</table>` : "<p>Nothing crossed the thresholds.</p>"}`;
  const max = Math.max(...r.applications.map((a) => a.private)) || 1;
  $("#apps").hidden = false;
  $("#table").innerHTML = `<table class="list"><tr><th>Application</th><th class="num">Processes</th><th class="num">Private MB</th><th class="meter"></th><th class="num">Working set MB</th><th class="num">CPU %</th><th class="num">Faults/s</th></tr>${r.applications.slice(0, 25).map((a) => `
    <tr><td>${esc(a.name)}</td><td class="num">${a.count}</td><td class="num">${Math.round(a.private / 1048576)}</td>
    <td class="meter"><i style="width:${(a.private / max) * 100}%"></i></td>
    <td class="num">${Math.round(a.rss / 1048576)}</td><td class="num">${a.cpu.toFixed(1)}</td><td class="num">${Math.round(a.faults)}</td></tr>`).join("")}</table>`;
}

$("#file").onchange = async () => {
  $("#error").textContent = "";
  const file = $("#file").files[0];
  if (!file) return;
  try {
    if (file.size > 30 * 1048576) throw new Error("The file is larger than 30 MB.");
    report = analyze(parseRecording(await file.text()));
    show(report);
  } catch (e) {
    $("#findings").hidden = $("#apps").hidden = true;
    $("#error").textContent = e.message;
  }
};

$("#csv").onclick = () => {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([toCsv(report.applications)], { type: "text/csv" }));
  link.download = "applications.csv";
  link.click();
  URL.revokeObjectURL(link.href);
};
