import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import { ChevronsUpDown, CircleAlert, GitPullRequest, LogOut, Monitor, Moon, Sun, UserRound } from "lucide-react";
import { api, useApi, withProject, type Status } from "./api";
import { Avatar, cx } from "./components/ui";
import { timeAgo } from "./format";
import { useSession } from "./session";
import Overview from "./pages/Overview";
import Repositories from "./pages/Repositories";
import PullRequests from "./pages/PullRequests";
import PullRequestDetail from "./pages/PullRequestDetail";
import History from "./pages/History";
import Settings from "./pages/Settings";
import Projects from "./pages/Projects";
import ProjectDetail from "./pages/ProjectDetail";
import Users from "./pages/Users";
import AuditLog from "./pages/AuditLog";
import Account from "./pages/Account";

function useTabs() {
  const { me, can } = useSession();
  const auth = me.auth_enabled;
  return [
    { to: "/", label: "Overview", end: true },
    { to: "/pulls", label: "Pull requests" },
    { to: "/repos", label: "Repositories" },
    { to: "/history", label: "History" },
    { to: "/projects", label: "Projects" },
    ...(auth && me.user.is_admin ? [{ to: "/users", label: "Users" }] : []),
    ...(auth && (me.user.is_admin || can("manage")) ? [{ to: "/audit", label: "Audit log" }] : []),
    { to: "/settings", label: "Settings" },
  ].map((tab) => ({ end: false, ...tab }));
}

export default function App() {
  const { projectId } = useSession();
  const { data: status } = useApi<Status>(withProject("/status", projectId), 4000, true);
  const tabs = useTabs();

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-40 border-b border-border bg-panel/85 backdrop-blur-md">
        <div className="mx-auto flex h-14 w-full max-w-6xl items-center gap-3 px-4 sm:px-6">
          <Link to="/" className="flex shrink-0 items-center gap-2" aria-label="PR Reviewer home">
            <span className="flex size-7 items-center justify-center rounded-md bg-fg text-inverse">
              <GitPullRequest className="size-4" />
            </span>
            <span className="hidden text-sm font-semibold tracking-tight sm:inline">PR Reviewer</span>
          </Link>
          <ProjectSwitcher />
          <div className="ml-auto flex items-center gap-2">
            <StatusPill status={status} />
            <ThemeSwitch />
            <AccountMenu />
          </div>
        </div>
        <nav className="mx-auto flex w-full max-w-6xl gap-1 overflow-x-auto overflow-y-hidden px-2 [scrollbar-width:none] sm:px-4 [&::-webkit-scrollbar]:hidden" aria-label="Sections">
          {tabs.map(({ to, label, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cx(
                  "relative flex shrink-0 items-center gap-1.5 px-3 py-3 text-sm transition-colors",
                  isActive ? "text-fg after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full after:bg-fg" : "text-muted hover:text-fg",
                )
              }
            >
              {label}
              {to === "/pulls" && !!status?.prs_with_new_activity && (
                <span
                  title={`${status.prs_with_new_activity} pull request${status.prs_with_new_activity === 1 ? " has" : "s have"} new activity`}
                  className="rounded-full bg-accent px-1.5 text-[11px] leading-[18px] font-medium text-white tabular-nums"
                >
                  {status.prs_with_new_activity}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
      </header>

      {status && !status.gh_user && (
        <div className="border-b border-high/20 bg-high-soft">
          <div className="mx-auto flex max-w-6xl items-start gap-2 px-4 py-2 text-[13px] text-high sm:px-6">
            <CircleAlert className="mt-0.5 size-4 shrink-0" />
            <span>
              The service can't reach GitHub: {status.gh_error || "gh is not logged in"}. Run <code className="font-mono">gh auth login</code> or set
              <code className="font-mono"> GH_TOKEN</code>.
            </span>
          </div>
        </div>
      )}

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 sm:px-6">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/pulls" element={<PullRequests />} />
          <Route path="/pulls/:id" element={<PullRequestDetail />} />
          <Route path="/repos" element={<Repositories />} />
          <Route path="/history" element={<History />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/projects" element={<Projects />} />
          <Route path="/projects/:id" element={<ProjectDetail />} />
          <Route path="/users" element={<Users />} />
          <Route path="/audit" element={<AuditLog />} />
          <Route path="/account" element={<Account />} />
        </Routes>
      </main>
    </div>
  );
}

/** "/ Project" breadcrumb that switches which project the dashboard shows. */
function ProjectSwitcher() {
  const { me, projectId, setProjectId } = useSession();
  if (me.projects.length < 2 && projectId == null) return null;
  return (
    <>
      <span className="text-xl font-light text-border-strong select-none" aria-hidden="true">
        /
      </span>
      <label className="relative flex min-w-0 items-center">
        <span className="sr-only">Project</span>
        <select
          value={projectId ?? ""}
          onChange={(e) => setProjectId(e.target.value ? Number(e.target.value) : null)}
          className="h-8 max-w-56 min-w-0 cursor-pointer appearance-none truncate rounded-md bg-transparent py-0 pr-7 pl-2 text-sm font-medium outline-none hover:bg-subtle"
        >
          <option value="">All projects</option>
          {me.projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
              {p.paused ? " (paused)" : ""}
            </option>
          ))}
        </select>
        <ChevronsUpDown className="pointer-events-none absolute right-2 size-3.5 text-muted" />
      </label>
    </>
  );
}

function StatusPill({ status }: { status: Status | null }) {
  if (!status) return null;
  const reviewing = status.current_review;
  const label = reviewing
    ? `Reviewing ${reviewing.full_name.split("/")[1]}#${reviewing.number}${status.queued ? ` · ${status.queued} queued` : ""}`
    : status.polling
      ? "Checking GitHub"
      : `Checked ${timeAgo(status.last_poll_at)}`;
  return (
    <span
      title={label}
      className="hidden h-8 max-w-64 items-center gap-2 rounded-full border border-border px-3 text-xs text-muted md:inline-flex"
    >
      <span className={cx("size-2 shrink-0 rounded-full", reviewing || status.polling ? "animate-pulse bg-medium" : "bg-ok")} />
      <span className="truncate">{label}</span>
    </span>
  );
}

type Theme = "system" | "light" | "dark";
const THEME_KEY = "prr.theme";

export function applySavedTheme() {
  try {
    const t = localStorage.getItem(THEME_KEY);
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  } catch {
    /* storage unavailable */
  }
}

function ThemeSwitch() {
  const [theme, setTheme] = useState<Theme>(() => {
    const t = document.documentElement.dataset.theme;
    return t === "light" || t === "dark" ? t : "system";
  });
  const pick = (t: Theme) => {
    setTheme(t);
    if (t === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = t;
    try {
      if (t === "system") localStorage.removeItem(THEME_KEY);
      else localStorage.setItem(THEME_KEY, t);
    } catch {
      /* storage unavailable */
    }
  };
  const options: { value: Theme; icon: typeof Sun; label: string }[] = [
    { value: "system", icon: Monitor, label: "System theme" },
    { value: "light", icon: Sun, label: "Light theme" },
    { value: "dark", icon: Moon, label: "Dark theme" },
  ];
  return (
    <div className="hidden h-8 items-center rounded-full border border-border p-0.5 sm:flex" role="radiogroup" aria-label="Theme">
      {options.map(({ value, icon: Icon, label }) => (
        <button
          key={value}
          role="radio"
          aria-checked={theme === value}
          aria-label={label}
          title={label}
          onClick={() => pick(value)}
          className={cx("flex size-6.5 items-center justify-center rounded-full transition-colors", theme === value ? "bg-subtle text-fg" : "text-muted hover:text-fg")}
        >
          <Icon className="size-3.5" />
        </button>
      ))}
    </div>
  );
}

function AccountMenu() {
  const { me } = useSession();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  if (!me.auth_enabled) {
    return me.service_github_user ? (
      <span title={`Posting as ${me.service_github_user}`}>
        <Avatar login={me.service_github_user} className="size-8 border border-border" />
      </span>
    ) : null;
  }

  const signOut = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => {});
    window.location.href = "/";
  };

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label="Account"
        className="flex size-8 items-center justify-center overflow-hidden rounded-full border border-border bg-subtle text-xs font-semibold"
      >
        {me.user.avatar_url ? <img src={me.user.avatar_url} alt="" className="size-full object-cover" /> : me.user.name.slice(0, 1).toUpperCase()}
      </button>
      {open && (
        <div role="menu" className="absolute right-0 mt-2 w-60 rounded-lg border border-border bg-panel p-1 shadow-[0_8px_30px_rgba(0,0,0,0.12)]">
          <div className="px-3 py-2.5">
            <div className="truncate text-sm font-medium">{me.user.name}</div>
            <div className="truncate text-xs text-muted">{me.user.email}</div>
            {me.user.is_admin && <div className="mt-1 text-xs text-muted">Administrator</div>}
          </div>
          <div className="my-1 h-px bg-border" />
          <Link role="menuitem" to="/account" onClick={() => setOpen(false)} className="flex items-center gap-2 rounded-md px-3 py-2 text-sm hover:bg-subtle">
            <UserRound className="size-4 text-muted" /> Account
          </Link>
          <button role="menuitem" onClick={signOut} className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-subtle">
            <LogOut className="size-4 text-muted" /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}
