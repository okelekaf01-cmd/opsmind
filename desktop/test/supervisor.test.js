"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const { DesktopSupervisor, BACKEND_ORIGIN, FRONTEND_ORIGIN } = require("../lib/supervisor");
const { isFrontendUrl, isApprovedIpcSender, isAllowedExternalUrl } = require("../lib/security");

function child(pid = 42) { const result = new EventEmitter(); result.pid = pid; result.exitCode = null; result.stdout = new EventEmitter(); result.stderr = new EventEmitter(); result.kill = () => { result.exitCode = 0; result.emit("exit", 0, null); }; return result; }
function harness(overrides = {}) {
  const spawned = [], stopped = [];
  const processApi = { spawn(command, args, options) { const value = child(40 + spawned.length); spawned.push({ command, args, options, child: value }); return value; }, async stopOwnedTree(value) { stopped.push(value.pid); value.kill(); }, async run() { return JSON.stringify({ envs: ["C:/Conda/envs/opmind"] }); } };
  const supervisor = new DesktopSupervisor({ repoRoot: "C:\\repo", env: { OPSMIND_PYTHON: "python.exe" }, fileExists: () => true, readFile: () => '{"rewrites":[{"destination":"http://127.0.0.1:8001/api/:path*"}]}', sleep: async () => {}, portProbe: async () => false, httpProbe: async () => true, processApi, startupTimeoutMs: 90_000, ...overrides });
  return { supervisor, spawned, stopped };
}

test("starts owned loopback services with Harness and desktop proxy environment", async () => {
  const { supervisor, spawned } = harness({ nodeCommand: "node.exe" }); await supervisor.start();
  assert.equal(supervisor.status.phase, "ready");
  assert.deepEqual(spawned[0].args, ["-m", "uvicorn", "src.api.main:app", "--host", "127.0.0.1", "--port", "8001"]);
  assert.equal(spawned[0].options.env.OPSMIND_AGENT_RUNTIME, "harness");
  assert.match(spawned[1].args.join(" "), /next.* start --hostname 127\.0\.0\.1 --port 3001/);
  assert.equal(spawned[1].options.env.OPSMIND_API_ORIGIN, BACKEND_ORIGIN); assert.equal(spawned[1].options.env.ELECTRON_RUN_AS_NODE, "1");
});
test("discovers opmind Python from parsed Conda JSON without spawning conda.bat through a shell", async () => {
  let requested; const { supervisor } = harness({ env: { CONDA_EXE: "C:\\conda\\_conda.exe" }, fileExists: () => true, processApi: { ...harness().supervisor.processApi, async run(command, args) { requested = { command, args }; return JSON.stringify({ envs: ["D:/conda/envs/opmind"] }); } } });
  assert.match(await supervisor.resolvePython(), /opmind[\\/]python\.exe$/i); assert.deepEqual(requested.args, ["env", "list", "--json"]);
});
test("resolves PATH conda.bat to its direct _conda.exe sibling", async () => {
  const { supervisor } = harness({ env: {}, fileExists: (entry) => /Miniconda[\\/]_conda\.exe$/i.test(entry), processApi: { ...harness().supervisor.processApi, async run(command) { if (command === "where.exe") return "C:\\Miniconda\\condabin\\conda.bat\n"; return JSON.stringify({ envs: ["C:/Miniconda/envs/opmind"] }); } } });
  assert.match(await supervisor.resolveCondaExecutable(), /Miniconda[\\/]_conda\.exe$/i);
});
test("also accepts a Conda root conda.bat layout", async () => {
  const { supervisor } = harness({ env: {}, fileExists: (entry) => /anaconda3[\\/]_conda\.exe$/i.test(entry), processApi: { ...harness().supervisor.processApi, async run() { return "C:\\Users\\30829\\anaconda3\\conda.bat\n"; } } });
  assert.match(await supervisor.resolveCondaExecutable(), /anaconda3[\\/]_conda\.exe$/i);
});
test("fails before spawning for occupied ports, missing desktop build, or wrong rewrite", async () => {
  for (const options of [{ portProbe: async (port) => port === 8001 }, { fileExists: () => false }, { readFile: () => "{}" }]) { const { supervisor, spawned } = harness(options); await supervisor.start(); assert.equal(supervisor.status.phase, "failed"); assert.equal(spawned.length, 0); }
});
test("serializes concurrent starts and leaves ready services untouched on retry", async () => {
  const { supervisor, spawned, stopped } = harness(); const first = supervisor.start(); const second = supervisor.start(); assert.equal(first, second); await first; await supervisor.retry(); assert.equal(spawned.length, 2); assert.deepEqual(stopped, []);
});
test("stop cancels an in-flight health wait before frontend can spawn", async () => {
  let resolveProbe; const { supervisor, spawned, stopped } = harness({ httpProbe: () => new Promise((resolve) => { resolveProbe = resolve; }), sleep: async () => {} }); const starting = supervisor.start(); while (!resolveProbe) await new Promise((resolve) => setImmediate(resolve)); await supervisor.stop(); resolveProbe(false); await starting; assert.equal(spawned.length, 1); assert.deepEqual(stopped, [40]); assert.notEqual(supervisor.status.phase, "ready");
});
test("retry after cancelling an in-flight start creates one fresh generation", async () => {
  let resolveProbe; let probes = 0; const { supervisor, spawned } = harness({ httpProbe: () => ++probes === 1 ? new Promise((resolve) => { resolveProbe = resolve; }) : Promise.resolve(true), sleep: async () => {} });
  const starting = supervisor.start(); while (!resolveProbe) await new Promise((resolve) => setImmediate(resolve));
  const retried = supervisor.retry(); resolveProbe(false); await starting; await retried;
  assert.equal(supervisor.status.phase, "ready"); assert.equal(spawned.length, 3);
});
test("captures bounded redacted child output in failure diagnostics", async () => {
  const { supervisor, spawned } = harness({ httpProbe: async () => false, startupTimeoutMs: 0 }); await supervisor.start(); spawned[0].child.stderr.emit("data", "token=should-not-appear"); supervisor.childFailed(supervisor.generation, "后端", "bad"); assert.equal(supervisor.status.detail.recentOutput.some((line) => line.includes("should-not-appear")), false);
});
test("security permits only exact startup file or frontend main frame and http(s) external links", () => {
  const startup = "file:///D:/opsmind/desktop/renderer/startup.html"; const frame = { url: `${FRONTEND_ORIGIN}/chat` };
  assert.equal(isFrontendUrl(`${FRONTEND_ORIGIN}/chat`, FRONTEND_ORIGIN), true); assert.equal(isFrontendUrl("http://127.0.0.1:3001.evil/", FRONTEND_ORIGIN), false);
  const contents = { mainFrame: frame }; assert.equal(isApprovedIpcSender({ senderFrame: frame, sender: contents }, FRONTEND_ORIGIN, startup, contents), true);
  const local = { url: startup }; const localContents = { mainFrame: local }; assert.equal(isApprovedIpcSender({ senderFrame: local, sender: localContents }, FRONTEND_ORIGIN, startup, localContents), true);
  const wrongFile = { url: "file:///D:/other.html" }; const wrongContents = { mainFrame: wrongFile }; assert.equal(isApprovedIpcSender({ senderFrame: wrongFile, sender: wrongContents }, FRONTEND_ORIGIN, startup, wrongContents), false);
  assert.equal(isApprovedIpcSender({ senderFrame: frame, sender: contents }, FRONTEND_ORIGIN, startup, { mainFrame: frame }), false);
  assert.equal(isAllowedExternalUrl("https://example.com"), true); assert.equal(isAllowedExternalUrl("file:///C:/secret"), false);
});
