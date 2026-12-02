// Running PR Review Desk in the background: a systemd user service on Linux, a launchd agent on
// macOS, and a detached process with a PID file anywhere else. `start` registers it to start at
// login (except the plain-process fallback), `stop` stops it and keeps it stopped.

"use strict";

const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const NAME = "pr-review-desk";
const LAUNCHD_LABEL = "dev.pr-review-desk";

function escapeRegExp(s) {
  return String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function configDir() {
  if (process.platform === "darwin") return path.join(os.homedir(), "Library", "Application Support", NAME);
  if (process.platform === "win32") return path.join(process.env.APPDATA || os.homedir(), NAME);
  return path.join(process.env.XDG_CONFIG_HOME || path.join(os.homedir(), ".config"), NAME);
}

const paths = {
  state: () => path.join(configDir(), "service.json"),
  env: () => path.join(configDir(), "service.env"),
  pid: () => path.join(configDir(), "service.pid"),
  systemdUnit: () => path.join(process.env.XDG_CONFIG_HOME || path.join(os.homedir(), ".config"), "systemd", "user", `${NAME}.service`),
  launchdPlist: () => path.join(os.homedir(), "Library", "LaunchAgents", `${LAUNCHD_LABEL}.plist`),
};

function sh(cmd, args, opts = {}) {
  const res = spawnSync(cmd, args, { encoding: "utf8", ...opts });
  return { ok: res.status === 0, out: `${res.stdout || ""}${res.stderr || ""}`.trim(), missing: res.error?.code === "ENOENT" };
}

/** Which way of running in the background this machine supports. */
function detectBackend() {
  const forced = process.env.PRR_SERVICE_BACKEND;
  if (forced) return forced;
  if (process.platform === "darwin") return "launchd";
  if (process.platform === "linux" && sh("systemctl", ["--user", "show-environment"]).ok) return "systemd";
  return "process";
}

function readState() {
  try {
    return JSON.parse(fs.readFileSync(paths.state(), "utf8"));
  } catch {
    return null;
  }
}

function writeState(state) {
  fs.mkdirSync(configDir(), { recursive: true, mode: 0o700 });
  fs.writeFileSync(paths.state(), JSON.stringify(state, null, 2) + "\n", { mode: 0o600 });
}

// ---------------------------------------------------------------- what the service runs

// Settings that follow the service: PATH (to find gh, claude, uv), PR Review Desk's own settings
// and credentials. Kept in a file only you can read.
function serviceEnv() {
  const keep = (k) =>
    k === "PATH" || (k.startsWith("PRR_") && !["PRR_PORT", "PRR_DATA_DIR", "PRR_SERVICE_BACKEND"].includes(k)) ||
    ["ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR", "GH_TOKEN", "GH_HOST"].includes(k);
  return Object.fromEntries(Object.entries(process.env).filter(([k, v]) => keep(k) && v != null && !v.includes("\n")));
}

function writeEnvFile(env) {
  const quote = (v) => `"${v.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
  fs.mkdirSync(configDir(), { recursive: true, mode: 0o700 });
  fs.writeFileSync(paths.env(), Object.entries(env).map(([k, v]) => `${k}=${quote(v)}`).join("\n") + "\n", { mode: 0o600 });
  fs.chmodSync(paths.env(), 0o600);
}

/**
 * Copy this package into the data folder so the service keeps working after npx clears its cache.
 * Returns the copy's folder.
 */
function installRuntime(packageRoot, dataDir, version) {
  const target = path.join(dataDir, "runtime", version);
  if (path.resolve(packageRoot) !== path.resolve(target)) {
    fs.rmSync(target, { recursive: true, force: true });
    const parts = ["bin", "app", "frontend/dist", "pyproject.toml", "uv.lock", "package.json", "README.md", "LICENSE"];
    for (const part of parts) {
      const from = path.join(packageRoot, part);
      if (!fs.existsSync(from)) continue;
      fs.cpSync(from, path.join(target, part), {
        recursive: true,
        filter: (src) => !src.includes("__pycache__") && !src.endsWith(".pyc"),
      });
    }
  }
  // Remove copies of older versions.
  for (const old of fs.readdirSync(path.join(dataDir, "runtime"))) {
    if (old !== version) fs.rmSync(path.join(dataDir, "runtime", old), { recursive: true, force: true });
  }
  return target;
}

function command(state) {
  return [process.execPath, path.join(state.runtimeDir, "bin", "pr-review-desk.js"), "run", "--no-open", "--port", String(state.port), "--data-dir", state.dataDir];
}

function logFile(state) {
  return path.join(state.dataDir, "server.log");
}

// ---------------------------------------------------------------- systemd (Linux)

const systemd = {
  install(state) {
    const q = (s) => `"${s.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
    const unit = `# Created by \`${NAME} start\`. Remove with \`${NAME} uninstall\`.
[Unit]
Description=PR Review Desk (${NAME})
After=network-online.target

[Service]
EnvironmentFile=${paths.env()}
ExecStart=${command(state).map(q).join(" ")}
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
`;
    fs.mkdirSync(path.dirname(paths.systemdUnit()), { recursive: true });
    fs.writeFileSync(paths.systemdUnit(), unit);
    sh("systemctl", ["--user", "daemon-reload"]);
  },
  start() {
    const r = sh("systemctl", ["--user", "enable", NAME]);
    if (!r.ok) return r;
    // restart picks up a new version or settings if it was already running.
    return sh("systemctl", ["--user", "restart", NAME]);
  },
  stop: () => sh("systemctl", ["--user", "disable", "--now", NAME]),
  restart: () => sh("systemctl", ["--user", "restart", NAME]),
  status() {
    const r = sh("systemctl", ["--user", "show", NAME, "-p", "ActiveState,SubState,MainPID,ActiveEnterTimestamp,UnitFileState"]);
    const p = Object.fromEntries(r.out.split("\n").map((l) => l.split(/=(.*)/s).slice(0, 2)));
    return {
      running: p.ActiveState === "active",
      state: `${p.ActiveState || "unknown"}${p.SubState && p.SubState !== p.ActiveState ? ` (${p.SubState})` : ""}`,
      pid: Number(p.MainPID) || null,
      since: p.ActiveState === "active" ? p.ActiveEnterTimestamp : null,
      atLogin: p.UnitFileState === "enabled",
    };
  },
  logs(state, { follow, lines }) {
    const args = ["--user", "-u", NAME, "-n", String(lines), "--no-pager"];
    if (follow) args.push("-f");
    return spawn("journalctl", args, { stdio: "inherit" });
  },
  uninstall() {
    sh("systemctl", ["--user", "disable", "--now", NAME]);
    fs.rmSync(paths.systemdUnit(), { force: true });
    sh("systemctl", ["--user", "daemon-reload"]);
  },
};

// ---------------------------------------------------------------- launchd (macOS)

const domain = () => `gui/${process.getuid()}`;
const xml = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

const launchd = {
  install(state) {
    const env = serviceEnv();
    const plist = `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<!-- Created by \`${NAME} start\`. Remove with \`${NAME} uninstall\`. -->
<plist version="1.0">
<dict>
  <key>Label</key><string>${LAUNCHD_LABEL}</string>
  <key>ProgramArguments</key>
  <array>
${command(state).map((a) => `    <string>${xml(a)}</string>`).join("\n")}
  </array>
  <key>EnvironmentVariables</key>
  <dict>
${Object.entries(env).map(([k, v]) => `    <key>${xml(k)}</key><string>${xml(v)}</string>`).join("\n")}
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>StandardOutPath</key><string>${xml(logFile(state))}</string>
  <key>StandardErrorPath</key><string>${xml(logFile(state))}</string>
</dict>
</plist>
`;
    fs.mkdirSync(path.dirname(paths.launchdPlist()), { recursive: true });
    fs.writeFileSync(paths.launchdPlist(), plist, { mode: 0o600 });
  },
  start() {
    sh("launchctl", ["bootout", `${domain()}/${LAUNCHD_LABEL}`]);
    sh("launchctl", ["enable", `${domain()}/${LAUNCHD_LABEL}`]);
    return sh("launchctl", ["bootstrap", domain(), paths.launchdPlist()]);
  },
  stop() {
    // Disabled agents aren't loaded at login either, so it stays stopped.
    sh("launchctl", ["disable", `${domain()}/${LAUNCHD_LABEL}`]);
    const r = sh("launchctl", ["bootout", `${domain()}/${LAUNCHD_LABEL}`]);
    return { ok: true, out: r.out };
  },
  restart: () => sh("launchctl", ["kickstart", "-k", `${domain()}/${LAUNCHD_LABEL}`]),
  status() {
    const r = sh("launchctl", ["print", `${domain()}/${LAUNCHD_LABEL}`]);
    const pid = Number(r.out.match(/\bpid = (\d+)/)?.[1]) || null;
    const disabled = new RegExp(`"${escapeRegExp(LAUNCHD_LABEL)}" => (disabled|true)`).test(sh("launchctl", ["print-disabled", domain()]).out);
    return { running: r.ok && !!pid, state: r.ok ? r.out.match(/\bstate = (\S+)/)?.[1] || "loaded" : "not loaded", pid, since: null, atLogin: r.ok && !disabled };
  },
  logs: (state, opts) => tailFile(logFile(state), opts),
  uninstall() {
    sh("launchctl", ["bootout", `${domain()}/${LAUNCHD_LABEL}`]);
    fs.rmSync(paths.launchdPlist(), { force: true });
  },
};

// ---------------------------------------------------------------- plain background process

function readPid() {
  try {
    const pid = Number(fs.readFileSync(paths.pid(), "utf8"));
    if (pid) process.kill(pid, 0);
    return pid || null;
  } catch {
    return null;
  }
}

const proc = {
  install() {},
  start(state) {
    if (readPid()) proc.stop();
    const log = logFile(state);
    fs.mkdirSync(path.dirname(log), { recursive: true });
    // Start a fresh log when it grows past 10 MB.
    if (fs.existsSync(log) && fs.statSync(log).size > 10 * 1024 * 1024) fs.renameSync(log, `${log}.old`);
    const fd = fs.openSync(log, "a");
    const [cmd, ...args] = command(state);
    const child = spawn(cmd, args, { detached: true, stdio: ["ignore", fd, fd], env: { ...process.env, ...serviceEnv() } });
    child.unref();
    fs.writeFileSync(paths.pid(), String(child.pid), { mode: 0o600 });
    return { ok: true, out: "" };
  },
  stop() {
    const pid = readPid();
    if (pid) {
      try {
        process.kill(-pid, "SIGTERM"); // the whole group: the launcher, uv and the server
      } catch {
        try {
          process.kill(pid, "SIGTERM");
        } catch {
          /* already gone */
        }
      }
    }
    fs.rmSync(paths.pid(), { force: true });
    return { ok: true, out: "" };
  },
  restart(state) {
    proc.stop();
    return proc.start(state);
  },
  status() {
    const pid = readPid();
    return { running: !!pid, state: pid ? "running" : "stopped", pid, since: null, atLogin: false };
  },
  logs: (state, opts) => tailFile(logFile(state), opts),
  uninstall: () => proc.stop(),
};

function tailFile(file, { follow, lines }) {
  if (!fs.existsSync(file)) {
    console.log(`No logs yet (${file}).`);
    return null;
  }
  const text = fs.readFileSync(file, "utf8").split("\n");
  process.stdout.write(text.slice(-lines - 1).join("\n"));
  if (!follow) return null;
  let size = fs.statSync(file).size;
  fs.watchFile(file, { interval: 500 }, (cur) => {
    if (cur.size < size) size = 0; // the file was started over
    if (cur.size > size) {
      const fd = fs.openSync(file, "r");
      const buf = Buffer.alloc(cur.size - size);
      fs.readSync(fd, buf, 0, buf.length, size);
      fs.closeSync(fd);
      process.stdout.write(buf);
      size = cur.size;
    }
  });
  return { on: () => {} };
}

const BACKENDS = { systemd, launchd, process: proc };

module.exports = { NAME, BACKENDS, detectBackend, readState, writeState, writeEnvFile, serviceEnv, installRuntime, paths, configDir, logFile };
