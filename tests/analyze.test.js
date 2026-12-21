const test = require("node:test");
const assert = require("node:assert");
const { analyze, parseRecording, toCsv } = require("../kernellab/static/analyze.js");

const MB = 1048576;
const recording = (privateMb, extra = {}) => privateMb.map((mb, i) => ({
  taken_at: new Date(Date.UTC(2026, 0, 1, 0, 0, i * 10)).toISOString(),
  memory_total_bytes: 100, memory_available_bytes: 50,
  processes: [{ pid: "7", started: "1", name: "svc.exe", private_bytes: mb * MB, rss_bytes: MB, threads: 4, ...extra }],
}));

test("steady growth is reported with its rate", () => {
  const [finding] = analyze(recording([100, 110, 120, 130, 140])).findings;
  assert.strictEqual(finding.title, "Memory keeps growing");
  assert.match(finding.detail, /up 40 MB, about 60 MB per minute/);
});

test("memory that rises and falls is not reported", () => {
  assert.strictEqual(analyze(recording([100, 160, 110, 170, 130])).findings.length, 0);
});

test("one snapshot shows no trend but still shows CPU", () => {
  const report = analyze(recording([100], { cpu_percent: 50 }));
  assert.strictEqual(report.trends, false);
  assert.deepStrictEqual(report.findings.map((f) => f.title), ["High CPU use"]);
});

test("a reused PID is treated as a different process", () => {
  const snaps = recording([100, 110, 120, 130, 140]);
  snaps[4].processes[0].started = "2";
  assert.strictEqual(analyze(snaps).findings.length, 0);
});

test("bad files are rejected and CSV cells cannot be formulas", () => {
  assert.throws(() => parseRecording('{"a":1}'), /not a winproc/);
  const csv = toCsv([{ name: "=cmd", count: 1, rss: 0, private: 0, cpu: 0, faults: 0 }]);
  assert.match(csv, /"'=cmd"/);
});
