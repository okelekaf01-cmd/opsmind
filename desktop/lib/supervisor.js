"use strict";

const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const { spawn } = require("node:child_process");

const BACKEND_PORT = 8001;
const FRONTEND_PORT = 3001;
const BACKEND_ORIGIN = `http://127.0.0.1:${BACKEND_PORT}`;
const FRONTEND_ORIGIN = `http://127.0.0.1:${FRONTEND_PORT}`;
const EXPECTED_REWRITE = `${BACKEND_ORIGIN}/api/:path*`;
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function probePort(port, host = "127.0.0.1") { return new Promise((resolve) => { const socket = net.connect({ host, port }); socket.once("connect", () => { socket.destroy(); resolve(true); }); socket.once("error", () => resolve(false)); }); }
async function probeHttp(url, signal) { try { return (await fetch(url, { signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(1_000)]) : AbortSignal.timeout(1_000) })).ok; } catch { return false; } }
function exited(child, timeout) { return new Promise((resolve) => { if (child.exitCode !== null) return resolve(true); const timer = setTimeout(() => resolve(false), timeout); child.once("exit", () => { clearTimeout(timer); resolve(true); }); }); }
function redact(value) { return String(value).replace(/(api[_-]?key|token|password|secret)\s*[:=]\s*[^\s,;]+/gi, "$1=[REDACTED]"); }

function defaultProcessApi() {
  return {
    spawn(command, args, options) { return spawn(command, args, { ...options, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] }); },
    run(command, args, options) { return new Promise((resolve, reject) => { const child = spawn(command, args, { ...options, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] }); let out = ""; let err = ""; child.stdout.on("data", (chunk) => { out += chunk; }); child.stderr.on("data", (chunk) => { err += chunk; }); child.once("error", reject); child.once("exit", (code) => code === 0 ? resolve(out) : reject(new Error(err || `${command} exited ${code}`))); }); },
    async stopOwnedTree(child, graceMs = 3_000) { if (!child?.pid || child.exitCode !== null) return; if (process.platform === "win32") { const taskkill = (args) => new Promise((resolve) => { const killer = spawn("taskkill", args, { windowsHide: true, stdio: "ignore" }); killer.once("error", resolve); killer.once("exit", resolve); }); await taskkill(["/pid", String(child.pid), "/T"]); if (await exited(child, graceMs)) return; await taskkill(["/pid", String(child.pid), "/T", "/F"]); return; } child.kill("SIGTERM"); },
  };
}

class DesktopSupervisor extends EventEmitter {
  constructor({ repoRoot, env = process.env, processApi = defaultProcessApi(), portProbe = probePort, httpProbe = probeHttp, fileExists = fs.existsSync, readFile = fs.readFileSync, sleep = wait, nodeCommand = env.OPSMIND_NODE || process.execPath, startupTimeoutMs = 90_000 }) {
    super(); Object.assign(this, { repoRoot, env, processApi, portProbe, httpProbe, fileExists, readFile, sleep, nodeCommand, startupTimeoutMs });
    this.children = []; this.logs = []; this.generation = 0; this.controller = null; this.startPromise = null; this.stopPromise = null; this.stopping = false; this.status = { phase: "idle", message: "等待启动", detail: null };
  }
  setStatus(phase, message, detail = null) { this.status = { phase, message, detail }; this.emit("status", this.status); }
  isCurrent(generation) { return generation === this.generation && !this.controller?.signal.aborted; }
  assertCurrent(generation) { if (!this.isCurrent(generation)) throw new Error("启动已取消或被新的启动请求取代。"); }
  appendLog(name, chunk) { this.logs.push(`[${name}] ${redact(chunk).trim()}`); if (this.logs.length > 80) this.logs.splice(0, this.logs.length - 80); }
  diagnostic(error) { return { error: error.message, recentOutput: this.logs.slice(-20) }; }
  frontendPaths() { const cwd = path.join(this.repoRoot, "frontend"); return { cwd, next: path.join(cwd, "node_modules", "next", "dist", "bin", "next"), buildId: path.join(cwd, ".next-desktop", "BUILD_ID"), routes: path.join(cwd, ".next-desktop", "routes-manifest.json") }; }
  async resolvePython() {
    if (this.env.OPSMIND_PYTHON) return this.env.OPSMIND_PYTHON;
    const conda = await this.resolveCondaExecutable();
    let raw; try { raw = await this.processApi.run(conda, ["env", "list", "--json"], { cwd: this.repoRoot, env: this.env }); } catch (error) { throw new Error(`未找到 OPSMIND_PYTHON，且无法通过 Conda 定位 opmind 环境：${error.message}`); }
    let report; try { report = JSON.parse(raw); } catch { throw new Error("Conda 环境探测返回了无效 JSON。请设置 OPSMIND_PYTHON。"); }
    const envPath = (report.envs || []).find((entry) => path.basename(entry).toLowerCase() === "opmind");
    const python = envPath && path.join(envPath, process.platform === "win32" ? "python.exe" : "bin/python");
    if (!python || !this.fileExists(python)) throw new Error("未找到 opmind Conda Python。请设置 OPSMIND_PYTHON 后重试。");
    return python;
  }
  async resolveCondaExecutable() {
    const configured = this.env.CONDA_EXE || this.env._CONDA_EXE;
    if (configured && !/\.bat$/i.test(configured)) return configured;
    let whereOutput;
    try { whereOutput = await this.processApi.run(process.platform === "win32" ? "where.exe" : "which", ["conda"], { cwd: this.repoRoot, env: this.env }); } catch (error) { if (configured) throw new Error(`CONDA_EXE 指向批处理文件，且无法定位可执行 Conda：${error.message}`); throw error; }
    const found = String(whereOutput).split(/\r?\n/).map((entry) => entry.trim()).filter(Boolean);
    const executable = found.find((entry) => /\.exe$/i.test(entry));
    if (executable) return executable;
    const batch = found.find((entry) => /conda\.bat$/i.test(entry));
    if (batch) {
      const direct = path.dirname(batch);
      const parent = path.dirname(direct);
      const candidates = [
        path.join(direct, "_conda.exe"),
        path.join(parent, "_conda.exe"),
        path.join(direct, "Scripts", "conda.exe"),
        path.join(parent, "Scripts", "conda.exe"),
      ];
      const candidate = candidates.find((entry) => this.fileExists(entry));
      if (candidate) return candidate;
    }
    throw new Error("无法从 PATH 中将 conda.bat 解析为可直接启动的 Conda 可执行文件；请设置 OPSMIND_PYTHON。");
  }
  async assertAvailablePorts(generation) { for (const port of [BACKEND_PORT, FRONTEND_PORT]) { if (await this.portProbe(port)) throw new Error(`端口 ${port} 已被占用。OpsMind Desktop 不会连接或终止未知进程；请释放端口后重试。`); this.assertCurrent(generation); } }
  assertFrontendBuild() { const { next, buildId, routes } = this.frontendPaths(); if (!this.fileExists(next) || !this.fileExists(buildId) || !this.fileExists(routes)) throw new Error("前端桌面生产构建缺失。请在 desktop 目录执行 npm run build:frontend，然后重试。"); let manifest; try { manifest = this.readFile(routes, "utf8"); } catch { throw new Error("无法读取桌面前端路由清单。请重新执行 npm run build:frontend。"); } if (!manifest.includes(EXPECTED_REWRITE)) throw new Error("桌面前端构建未指向 127.0.0.1:8001。请重新执行 npm run build:frontend。"); }
  spawnOwned(generation, name, command, args, options) { this.assertCurrent(generation); let child; try { child = this.processApi.spawn(command, args, options); } catch (error) { throw new Error(`${name} 无法启动：${error.message}`); } if (!child || typeof child.once !== "function") throw new Error(`${name} 未返回可管理的子进程。`); const record = { name, child }; this.children.push(record); child.stdout?.on("data", (chunk) => this.appendLog(name, chunk)); child.stderr?.on("data", (chunk) => this.appendLog(name, chunk)); child.once("error", (error) => this.childFailed(generation, name, error.message)); child.once("exit", (code, signal) => { if (!this.stopping && this.isCurrent(generation)) this.childFailed(generation, name, `退出（code=${code ?? "null"}, signal=${signal ?? "none"}）`); }); return record; }
  childFailed(generation, name, detail) { if (!this.isCurrent(generation) || this.status.phase === "failed") return; this.setStatus("failed", `${name} 已退出或无法启动`, { error: detail, recentOutput: this.logs.slice(-20) }); void this.stop(); }
  async waitFor(generation, url, label, record) { const deadline = Date.now() + this.startupTimeoutMs; while (Date.now() < deadline) { this.assertCurrent(generation); if (record.child.exitCode !== null) throw new Error(`${label} 子进程在就绪前退出。`); if (await this.httpProbe(url, this.controller.signal)) { this.assertCurrent(generation); return; } await this.sleep(250); this.assertCurrent(generation); } throw new Error(`${label} 未在 ${Math.round(this.startupTimeoutMs / 1000)} 秒内就绪：${url}`); }
  async startInternal() { const generation = ++this.generation; this.controller = new AbortController(); this.logs = []; this.setStatus("starting", "检查桌面运行环境"); try { this.assertFrontendBuild(); await this.assertAvailablePorts(generation); const python = await this.resolvePython(); this.assertCurrent(generation); this.setStatus("starting", "启动本地 API 服务"); const backend = this.spawnOwned(generation, "后端", python, ["-m", "uvicorn", "src.api.main:app", "--host", "127.0.0.1", "--port", String(BACKEND_PORT)], { cwd: this.repoRoot, env: { ...this.env, PYTHONUTF8: "1", OPSMIND_AGENT_RUNTIME: "harness" } }); await this.waitFor(generation, `${BACKEND_ORIGIN}/api/health`, "后端健康检查", backend); const frontend = this.frontendPaths(); this.setStatus("starting", "启动本地工作台"); const web = this.spawnOwned(generation, "前端", this.nodeCommand, [frontend.next, "start", "--hostname", "127.0.0.1", "--port", String(FRONTEND_PORT)], { cwd: frontend.cwd, env: { ...this.env, ELECTRON_RUN_AS_NODE: "1", OPSMIND_DESKTOP: "1", OPSMIND_API_ORIGIN: BACKEND_ORIGIN } }); await this.waitFor(generation, `${FRONTEND_ORIGIN}/chat`, "前端工作台", web); this.assertCurrent(generation); this.setStatus("ready", "本地工作台已就绪", { backend: BACKEND_ORIGIN, frontend: `${FRONTEND_ORIGIN}/chat` }); } catch (error) { if (this.isCurrent(generation)) { this.setStatus("failed", "启动失败", this.diagnostic(error)); await this.stop(); } } return this.status; }
  start() { if (this.status.phase === "ready") return Promise.resolve(this.status); if (this.stopPromise) return this.stopPromise.then(() => this.start()); if (this.startPromise) return this.startPromise; this.startPromise = this.startInternal().finally(() => { this.startPromise = null; }); return this.startPromise; }
  async retry() { if (this.status.phase === "ready") return this.status; const pendingStart = this.startPromise; await this.stop(); if (pendingStart) await pendingStart; return this.start(); }
  stop() { if (this.stopPromise) return this.stopPromise; ++this.generation; this.controller?.abort(); this.stopping = true; const owned = this.children.splice(0).reverse(); this.stopPromise = Promise.allSettled(owned.map(({ child }) => this.processApi.stopOwnedTree(child))).then(() => { this.stopping = false; if (this.status.phase !== "failed") this.setStatus("idle", "已停止"); }).finally(() => { this.stopPromise = null; }); return this.stopPromise; }
}
module.exports = { DesktopSupervisor, BACKEND_ORIGIN, FRONTEND_ORIGIN, BACKEND_PORT, FRONTEND_PORT, probePort, probeHttp, EXPECTED_REWRITE };
