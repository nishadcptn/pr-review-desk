#!/usr/bin/env node
// Runs PR Review Desk on this machine with your own gh and Claude Code logins, in the foreground or
// in the background. The server is Python; uv (https://docs.astral.sh/uv/) installs it and the
// right Python version on first run. Everything else is in this package.

"use strict";

const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const service = require("./service");

const PACKAGE_ROOT = path.resolve(__dirname, "..");
const { version } = require(path.join(PACKAGE_ROOT, "package.json"));
const BG_COMMANDS = ["start", "stop", "restart", "status", "logs", "uninstall"];

const HELP = `PR Review Desk ${version}: Claude Code reviews your GitHub pull requests; you approve every comment.

Usage:
  npx pr-review-desk [options]          Run in this terminal (Ctrl+C stops it)
  npx pr-review-desk start [options]    Run in the background, and again at every login
  npx pr-review-desk status             Is it running, where, and is it answering?
  npx pr-review-desk logs [-f]          Show recent logs (-f: keep following)
  npx pr-review-desk restart            Restart the background server
  npx pr-review-desk stop               Stop it (it stays stopped until you start it again)
  npx pr-review-desk uninstall          Remove the background service (your data is kept)
  npx pr-review-desk doctor             Check that gh, Claude Code and uv are ready

Options:
  --port <number>      Port for the dashboard (default 8484)
  --data-dir <path>    Where the database and repository clones are kept
                       (default ${defaultDataDir()})
  --no-open            Don't open the dashboard in your browser
  -n <lines>           With logs: how many lines to show (default 100)
  -v, --version        Show the version
  -h, --help           Show this help

Comments and approvals are posted as the account gh is logged in as. Reviews use your
Claude Code login. Other settings are environment variables (PRR_*); \`start\` remembers
the ones set when you run it. See https://github.com/nishadcptn/pr-review-desk#configuration`;

function defaultDataDir() {
  if (process.env.PRR_DATA_DIR) return process.env.PRR_DATA_DIR;
  if (process.platform === "darwin") return path.join(os.homedir(), "Library", "Application Support", "pr-review-desk");
  if (process.platform === "win32") return path.join(process.env.LOCALAPPDATA || os.homedir(), "pr-review-desk");
  return path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share"), "pr-review-desk");
}

function parseArgs(argv) {
  const opts = { command: "run", port: null, dataDir: null, open: true, follow: false, lines: 100 };
  const commands = ["run", "doctor", ...BG_COMMANDS];
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    const value = () => {
      const v = argv[++i];
      if (!v) fail(`${arg} needs a value`);
      return v;
    };
    if (i === 0 && commands.includes(arg)) opts.command = arg;
    else if (arg === "--port") opts.port = value();
    else if (arg.startsWith("--port=")) opts.port = arg.slice(7);
    else if (arg === "--data-dir") opts.dataDir = value();
    else if (arg.startsWith("--data-dir=")) opts.dataDir = arg.slice(11);
    else if (arg === "--no-open") opts.open = false;
    else if (arg === "-f" || arg === "--follow") opts.follow = true;
    else if (arg === "-n" || arg === "--lines") opts.lines = Number(value()) || 100;
    else if (arg === "-v" || arg === "--version") opts.command = "version";
    else if (arg === "-h" || arg === "--help") opts.command = "help";
    else fail(`Unknown option: ${arg}\nRun with --help to see the commands and options.`);
  }
  if (opts.port != null && (!/^\d+$/.test(opts.port) || Number(opts.port) < 1 || Number(opts.port) > 65535)) {
    fail("--port must be a number between 1 and 65535");
  }
  if (opts.dataDir) opts.dataDir = path.resolve(opts.dataDir.replace(/^~(?=$|\/)/, os.homedir()));
  return opts;
}

function fail(message) {
  console.error(`pr-review-desk: ${message}`);
  process.exit(1);
}

function run(cmd, args) {
  const res = spawnSync(cmd, args, { encoding: "utf8", shell: process.platform === "win32" });
  return { ok: res.status === 0, missing: res.error?.code === "ENOENT", out: `${res.stdout || ""}${res.stderr || ""}`.trim() };
}

// ---------------------------------------------------------------- checks

function checks() {
  const results = [];
  const add = (name, ok, detail, fix) => results.push({ name, ok, detail, fix });

  const uv = run("uv", ["--version"]);
  add("uv", uv.ok, uv.ok ? uv.out : "not installed", "Install it: curl -LsSf https://astral.sh/uv/install.sh | sh  (or: brew install uv)");

  const git = run("git", ["--version"]);
  add("git", git.ok, git.ok ? git.out : "not installed", "Install git from your package manager");

  const gh = run("gh", ["auth", "status"]);
  if (gh.missing) add("GitHub CLI", false, "not installed", "Install it from https://cli.github.com, then run: gh auth login");
  else {
    const account = gh.out.match(/account (\S+)/)?.[1];
    add("GitHub CLI", gh.ok, gh.ok ? `logged in${account ? ` as ${account} (comments post as this account)` : ""}` : "not logged in", "Run: gh auth login");
  }

  const claude = run("claude", ["--version"]);
  add("Claude Code", claude.ok, claude.ok ? claude.out : "not installed", "Install it: npm install -g @anthropic-ai/claude-code, then run claude once to log in");

  return results;
}

function printChecks(results) {
  for (const r of results) {
    console.log(`  ${r.ok ? "✓" : "✗"} ${r.name}: ${r.detail}`);
    if (!r.ok) console.log(`      ${r.fix}`);
  }
}

/** Stop unless everything the server needs is there; only warn about Claude Code. */
function requireReady() {
  const results = checks();
  if (results.some((r) => !r.ok && r.name !== "Claude Code")) {
    console.error("PR Review Desk can't start yet:\n");
    printChecks(results);
    process.exit(1);
  }
  if (results.some((r) => !r.ok)) {
    console.warn("Warning: Claude Code isn't installed, so reviews will fail until it is.\n");
    printChecks(results.filter((r) => !r.ok));
    console.warn("");
  }
}

// ---------------------------------------------------------------- the server

function answers(port, timeoutMs = 1000) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/api/auth/config", timeout: timeoutMs }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

function portInUse(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/", timeout: 1000 }, (res) => {
      res.resume();
      resolve(true);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function waitUntilAnswering(port, timeoutMs) {
  const until = Date.now() + timeoutMs;
  while (Date.now() < until) {
    if (await answers(port)) return true;
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

function openBrowser(url) {
  const [cmd, args] =
    process.platform === "darwin" ? ["open", [url]] : process.platform === "win32" ? ["cmd", ["/c", "start", "", url]] : ["xdg-open", [url]];
  try {
    spawn(cmd, args, { stdio: "ignore", detached: true }).on("error", () => {}).unref();
  } catch {
    /* no browser available; the URL is printed anyway */
  }
}

/** Run the server in this process's terminal. Also what the background service runs. */
async function runForeground(opts) {
  requireReady();
  const port = opts.port || process.env.PRR_PORT || "8484";
  const dataDir = opts.dataDir || path.resolve(defaultDataDir());
  const url = `http://127.0.0.1:${port}`;
  if (await portInUse(port)) {
    fail(`Something is already running on ${url}. Is PR Review Desk running in the background (npx pr-review-desk status)? Use --port to pick another port.`);
  }

  fs.mkdirSync(dataDir, { recursive: true });
  console.log(`PR Review Desk ${version}`);
  console.log(`  Data:      ${dataDir}`);
  console.log(`  Dashboard: ${url}  (starting; the first run installs Python packages)\n`);

  const env = {
    ...process.env,
    PRR_PORT: String(port),
    PRR_HOST: "127.0.0.1",
    PRR_DATA_DIR: dataDir,
    // Keep the Python environment with the data, so it survives npx clearing its cache.
    UV_PROJECT_ENVIRONMENT: path.join(dataDir, "venv"),
  };
  const child = spawn("uv", ["run", "--project", PACKAGE_ROOT, "--frozen", "--no-dev", "--quiet", "pr-reviewer"], {
    stdio: "inherit",
    env,
    shell: process.platform === "win32",
  });

  // Asked to stop (Ctrl+C, or the service manager): that's a clean exit, whatever code the server
  // ends with, so the service isn't reported as failed.
  let stopping = false;
  for (const signal of ["SIGINT", "SIGTERM"]) {
    process.on(signal, () => {
      stopping = true;
      child.kill(signal);
    });
  }
  child.on("exit", (code, signal) => process.exit(stopping || signal ? 0 : code ?? 0));

  if (await waitUntilAnswering(port, 180000)) {
    console.log(`\nPR Review Desk is running at ${url}  (Ctrl+C to stop; \`npx pr-review-desk start\` runs it in the background)\n`);
    if (opts.open) openBrowser(url);
  }
}

// ---------------------------------------------------------------- in the background

const notInstalled = () => {
  console.log("PR Review Desk isn't set up to run in the background. Start it with: npx pr-review-desk start");
  process.exit(1);
};

async function bgStart(opts) {
  requireReady();
  const previous = service.readState();
  const backend = previous?.backend || service.detectBackend();
  const impl = service.BACKENDS[backend];
  if (!impl) fail(`Unknown background mode: ${backend}`);

  const port = String(opts.port || previous?.port || process.env.PRR_PORT || "8484");
  const dataDir = opts.dataDir || previous?.dataDir || path.resolve(defaultDataDir());

  // Free the port if our own service holds it (for example, a restart with new settings).
  if (previous && impl.status(previous).running) impl.stop(previous);
  if (await portInUse(port)) fail(`Something else is already running on port ${port}. Stop it, or use --port to pick another port.`);

  fs.mkdirSync(dataDir, { recursive: true });
  const runtimeDir = service.installRuntime(PACKAGE_ROOT, dataDir, version);
  const state = { backend, port, dataDir, runtimeDir, version };
  service.writeEnvFile(service.serviceEnv());
  service.writeState(state);
  impl.install(state);
  const r = impl.start(state);
  if (!r.ok) fail(`Couldn't start the background service: ${r.out}`);

  console.log(`Starting PR Review Desk ${version} in the background (the first start installs Python packages)…`);
  const url = `http://127.0.0.1:${port}`;
  if (await waitUntilAnswering(port, 180000)) {
    console.log(`\nPR Review Desk is running at ${url}`);
    console.log(backend === "process" ? "  It won't start again by itself after a restart of your computer." : "  It starts again automatically when you log in.");
    console.log("  npx pr-review-desk status | logs | restart | stop\n");
    if (opts.open) openBrowser(url);
  } else {
    console.error(`\nIt didn't answer on ${url} within 3 minutes. See what happened with: npx pr-review-desk logs`);
    process.exit(1);
  }
}

async function bgStatus() {
  const state = service.readState();
  if (!state) notInstalled();
  const s = service.BACKENDS[state.backend].status(state);
  const url = `http://127.0.0.1:${state.port}`;
  const ok = s.running && (await answers(state.port, 2000));
  const mode = { systemd: "systemd user service", launchd: "launchd agent", process: "background process" }[state.backend];
  const failing = !s.running && /activating|auto-restart|failed/.test(s.state);
  const summary = s.running ? (ok ? "running" : "running, but not answering yet") : failing ? `not running: it keeps failing (${s.state}); see: npx pr-review-desk logs` : "stopped";
  console.log(`PR Review Desk ${state.version}: ${summary}`);
  console.log(`  Dashboard:        ${url}${s.running ? (ok ? "" : "  (still starting? see: npx pr-review-desk logs)") : ""}`);
  if (s.pid) console.log(`  Process:          ${s.pid}${s.since ? `, since ${s.since}` : ""}`);
  console.log(`  Starts at login:  ${s.atLogin ? "yes" : "no"}`);
  console.log(`  Data:             ${state.dataDir}`);
  console.log(`  Runs as:          ${mode}`);
  if (state.version !== version) console.log(`\n  This is version ${version}; run \`npx pr-review-desk@${version} start\` to switch the background server to it.`);
  process.exit(s.running ? 0 : 3);
}

function bgSimple(action, done) {
  const state = service.readState();
  if (!state) notInstalled();
  const r = service.BACKENDS[state.backend][action](state);
  if (r && !r.ok) fail(r.out || `${action} failed`);
  console.log(done(state));
}

function bgLogs(opts) {
  const state = service.readState();
  if (!state) notInstalled();
  const child = service.BACKENDS[state.backend].logs(state, opts);
  if (child?.on) child.on?.("exit", (code) => process.exit(code ?? 0));
}

// ---------------------------------------------------------------- main

const opts = parseArgs(process.argv.slice(2));
switch (opts.command) {
  case "help":
    console.log(HELP);
    break;
  case "version":
    console.log(version);
    break;
  case "doctor": {
    console.log(`PR Review Desk ${version}\n`);
    const results = checks();
    printChecks(results);
    console.log(`\n  Data folder: ${opts.dataDir || path.resolve(defaultDataDir())}`);
    process.exit(results.every((r) => r.ok) ? 0 : 1);
  }
  case "start":
    bgStart(opts);
    break;
  case "status":
    bgStatus();
    break;
  case "logs":
    bgLogs(opts);
    break;
  case "restart":
    bgSimple("restart", (s) => `Restarted PR Review Desk at http://127.0.0.1:${s.port}`);
    break;
  case "stop":
    bgSimple("stop", () => "Stopped PR Review Desk. It stays stopped until you run: npx pr-review-desk start");
    break;
  case "uninstall": {
    const state = service.readState();
    if (!state) notInstalled();
    service.BACKENDS[state.backend].uninstall(state);
    for (const f of [service.paths.state(), service.paths.env(), service.paths.pid()]) fs.rmSync(f, { force: true });
    console.log(`Removed the background service. Your data is still in ${state.dataDir}.`);
    break;
  }
  default:
    runForeground(opts);
}
