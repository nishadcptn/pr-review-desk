#!/usr/bin/env node
// Runs PR Reviewer on this machine with your own gh and Claude Code logins.
// The server is Python; uv (https://docs.astral.sh/uv/) installs it and the right Python
// version on first run. Everything else is in this package.

"use strict";

const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");

const PACKAGE_ROOT = path.resolve(__dirname, "..");
const { version } = require(path.join(PACKAGE_ROOT, "package.json"));

const HELP = `PR Reviewer ${version}: Claude Code reviews your GitHub pull requests; you approve every comment.

Usage:
  npx pr-review-desk [options]     Start the dashboard
  npx pr-review-desk doctor        Check that gh, Claude Code and uv are ready

Options:
  --port <number>      Port for the dashboard (default 8484)
  --data-dir <path>    Where the database and repository clones are kept
                       (default ${defaultDataDir()})
  --no-open            Don't open the dashboard in your browser
  -v, --version        Show the version
  -h, --help           Show this help

Comments and approvals are posted as the account gh is logged in as. Reviews use your
Claude Code login. Every other setting is an environment variable; see
https://github.com/nishadcptn/pr-reviewer#configuration`;

function defaultDataDir() {
  if (process.env.PRR_DATA_DIR) return process.env.PRR_DATA_DIR;
  if (process.platform === "darwin") return path.join(os.homedir(), "Library", "Application Support", "pr-review-desk");
  if (process.platform === "win32") return path.join(process.env.LOCALAPPDATA || os.homedir(), "pr-review-desk");
  return path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share"), "pr-review-desk");
}

function parseArgs(argv) {
  const opts = { command: "start", port: process.env.PRR_PORT || "8484", dataDir: defaultDataDir(), open: true };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    const value = () => {
      const v = argv[++i];
      if (!v) fail(`${arg} needs a value`);
      return v;
    };
    if (arg === "doctor") opts.command = "doctor";
    else if (arg === "--port") opts.port = value();
    else if (arg.startsWith("--port=")) opts.port = arg.slice(7);
    else if (arg === "--data-dir") opts.dataDir = value();
    else if (arg.startsWith("--data-dir=")) opts.dataDir = arg.slice(11);
    else if (arg === "--no-open") opts.open = false;
    else if (arg === "-v" || arg === "--version") opts.command = "version";
    else if (arg === "-h" || arg === "--help") opts.command = "help";
    else fail(`Unknown option: ${arg}\nRun with --help to see the options.`);
  }
  if (!/^\d+$/.test(opts.port) || Number(opts.port) < 1 || Number(opts.port) > 65535) fail(`--port must be a number between 1 and 65535`);
  opts.dataDir = path.resolve(opts.dataDir.replace(/^~(?=$|\/)/, os.homedir()));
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

// ---------------------------------------------------------------- start

function waitForServer(port, timeoutMs) {
  const started = Date.now();
  return new Promise((resolve) => {
    const attempt = () => {
      const req = http.get({ host: "127.0.0.1", port, path: "/api/auth/config", timeout: 2000 }, (res) => {
        res.resume();
        resolve(true);
      });
      req.on("error", () => (Date.now() - started > timeoutMs ? resolve(false) : setTimeout(attempt, 500)));
      req.on("timeout", () => req.destroy());
    };
    attempt();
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

function openBrowser(url) {
  const [cmd, args] =
    process.platform === "darwin" ? ["open", [url]] : process.platform === "win32" ? ["cmd", ["/c", "start", "", url]] : ["xdg-open", [url]];
  try {
    spawn(cmd, args, { stdio: "ignore", detached: true }).on("error", () => {}).unref();
  } catch {
    /* no browser available; the URL is printed anyway */
  }
}

async function start(opts) {
  const results = checks();
  const blocking = results.filter((r) => !r.ok && r.name !== "Claude Code");
  if (blocking.length) {
    console.error("PR Reviewer can't start yet:\n");
    printChecks(results);
    process.exit(1);
  }
  if (results.some((r) => !r.ok)) {
    console.warn("Warning: Claude Code isn't installed, so reviews will fail until it is.\n");
    printChecks(results.filter((r) => !r.ok));
    console.warn("");
  }

  const url = `http://127.0.0.1:${opts.port}`;
  if (await portInUse(opts.port)) fail(`Something is already running on ${url}. Is PR Reviewer already open? Use --port to pick another port.`);

  fs.mkdirSync(opts.dataDir, { recursive: true });
  console.log(`PR Reviewer ${version}`);
  console.log(`  Data:      ${opts.dataDir}`);
  console.log(`  Dashboard: ${url}  (starting; the first run installs Python packages)\n`);

  const env = {
    ...process.env,
    PRR_PORT: opts.port,
    PRR_HOST: "127.0.0.1",
    PRR_DATA_DIR: opts.dataDir,
    // Keep the Python environment with the data, so it survives npx clearing its cache.
    UV_PROJECT_ENVIRONMENT: path.join(opts.dataDir, "venv"),
  };
  const child = spawn("uv", ["run", "--project", PACKAGE_ROOT, "--frozen", "--no-dev", "--quiet", "pr-reviewer"], {
    stdio: "inherit",
    env,
    shell: process.platform === "win32",
  });

  for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
  child.on("exit", (code, signal) => process.exit(signal ? 0 : code ?? 0));

  if (await waitForServer(opts.port, 180000)) {
    console.log(`\nPR Reviewer is running at ${url}  (Ctrl+C to stop)\n`);
    if (opts.open) openBrowser(url);
  }
}

// ---------------------------------------------------------------- main

const opts = parseArgs(process.argv.slice(2));
if (opts.command === "help") console.log(HELP);
else if (opts.command === "version") console.log(version);
else if (opts.command === "doctor") {
  console.log(`PR Reviewer ${version}\n`);
  const results = checks();
  printChecks(results);
  console.log(`\n  Data folder: ${opts.dataDir}`);
  process.exit(results.every((r) => r.ok) ? 0 : 1);
} else start(opts);
