import { NavLink, Route, Routes } from "react-router-dom";
import {
  Boxes, CircleAlert, FolderGit2, GitPullRequest, History as HistoryIcon, LayoutDashboard, LoaderCircle, LogOut,
  ScrollText, Settings as SettingsIcon, Users as UsersIcon,
} from "lucide-react";
import { api, useApi, withProject, type Status } from "./api";
import { Avatar, cx } from "./components/ui";
import { useSession } from "./session";
import { timeAgo } from "./format";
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

function useNav() {
  const { me, can } = useSession();
  const auth = me.auth_enabled;
  return [
    { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
    { to: "/pulls", label: "Pull requests", icon: GitPullRequest },
    { to: "/repos", label: "Repositories", icon: FolderGit2 },
    { to: "/history", label: "History", icon: HistoryIcon },
    { to: "/projects", label: "Projects", icon: Boxes },
    ...(auth && me.user.is_admin ? [{ to: "/users", label: "Users", icon: UsersIcon }] : []),
    ...(auth && (me.user.is_admin || can("manage")) ? [{ to: "/audit", label: "Audit log", icon: ScrollText }] : []),
    { to: "/settings", label: "Settings", icon: SettingsIcon },
  ].map((item) => ({ end: false, ...item }));
}

export default function App() {
  const { projectId } = useSession();
  const { data: status } = useApi<Status>(withProject("/status", projectId), 4000, true);
  const nav = useNav();

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-border bg-sidebar md:flex">
        <div className="flex items-center gap-2.5 px-5 py-5">
          <div className="flex size-8 items-center justify-center rounded-lg bg-accent text-white shadow-sm">
            <GitPullRequest className="size-4.5" />
          </div>
          <div>
            <div className="text-[15px] leading-tight font-semibold">PR Reviewer</div>
            <div className="text-xs text-muted">You approve every comment</div>
          </div>
        </div>
        <ProjectSwitcher />
        <nav className="flex flex-col gap-0.5 px-3">
          {nav.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cx(
                  "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition",
                  isActive ? "bg-accent-soft text-accent" : "text-muted hover:bg-subtle hover:text-fg",
                )
              }
            >
              <Icon className="size-4" />
              {label}
              {to === "/pulls" && !!status?.prs_with_new_activity && (
                <span
                  title={`${status.prs_with_new_activity} pull request${status.prs_with_new_activity === 1 ? " has" : "s have"} new activity`}
                  className="ml-auto rounded-full bg-accent px-1.5 text-xs leading-5 font-semibold text-white tabular-nums"
                >
                  {status.prs_with_new_activity}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto space-y-3 border-t border-border p-4">
          <StatusPanel status={status} />
          <AccountBox />
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <MobileNav />
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-8">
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
    </div>
  );
}

function ProjectSwitcher() {
  const { me, projectId, setProjectId } = useSession();
  if (me.projects.length < 2 && projectId == null) return null;
  return (
    <div className="mb-3 px-3">
      <label className="mb-1 block px-1 text-[11px] font-medium tracking-wide text-muted uppercase">Project</label>
      <select
        value={projectId ?? ""}
        onChange={(e) => setProjectId(e.target.value ? Number(e.target.value) : null)}
        className="h-9 w-full rounded-lg border border-border bg-panel px-2.5 text-sm outline-none focus:border-accent"
      >
        <option value="">All projects</option>
        {me.projects.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
            {p.paused ? " (paused)" : ""}
          </option>
        ))}
      </select>
    </div>
  );
}

function AccountBox() {
  const { me } = useSession();
  if (!me.auth_enabled) return null;
  const signOut = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => {});
    window.location.href = "/";
  };
  return (
    <div className="flex items-center gap-2 text-xs">
      <NavLink to="/account" className="flex min-w-0 flex-1 items-center gap-2 rounded-md p-1 -m-1 hover:bg-subtle">
        {me.user.avatar_url ? (
          <img src={me.user.avatar_url} alt="" className="size-7 shrink-0 rounded-full bg-subtle" />
        ) : (
          <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-accent-soft font-semibold text-accent">
            {me.user.name.slice(0, 1).toUpperCase()}
          </span>
        )}
        <span className="min-w-0">
          <span className="block truncate font-medium text-fg">{me.user.name}</span>
          <span className="block truncate text-muted">{me.user.is_admin ? "Administrator" : me.user.email}</span>
        </span>
      </NavLink>
      <button onClick={signOut} className="rounded-md p-1.5 text-muted hover:bg-subtle hover:text-fg" aria-label="Sign out" title="Sign out">
        <LogOut className="size-4" />
      </button>
    </div>
  );
}

function StatusPanel({ status }: { status: Status | null }) {
  const { me } = useSession();
  if (!status) return null;
  return (
    <div className="space-y-2.5 text-xs">
      {status.gh_user ? (
        <div className="flex items-center gap-2">
          <Avatar login={status.gh_user} className="size-6" />
          <div className="min-w-0">
            <div className="truncate font-medium text-fg">{status.gh_user}</div>
            <div className="text-muted">{me.auth_enabled ? "Service GitHub account" : "Comments post as you"}</div>
          </div>
        </div>
      ) : (
        <div className="flex items-start gap-1.5 text-high">
          <CircleAlert className="mt-px size-3.5 shrink-0" />
          <span>gh is not logged in. Run gh auth login.</span>
        </div>
      )}
      <div className="rounded-lg bg-subtle px-2.5 py-2 text-muted">
        {status.current_review ? (
          <div className="flex items-start gap-1.5">
            <LoaderCircle className="mt-px size-3.5 shrink-0 animate-spin text-accent" />
            <span className="min-w-0">
              Reviewing <span className="font-medium text-fg">{status.current_review.full_name.split("/")[1]}#{status.current_review.number}</span>
              {status.queued > 0 && <> · {status.queued} queued</>}
            </span>
          </div>
        ) : (
          <div className="flex items-center gap-1.5">
            <span className="size-1.5 rounded-full bg-ok" />
            {status.polling ? "Checking GitHub…" : `Watching · checked ${timeAgo(status.last_poll_at)}`}
          </div>
        )}
      </div>
    </div>
  );
}

function MobileNav() {
  const nav = useNav();
  return (
    <div className="flex gap-1 overflow-x-auto border-b border-border bg-sidebar px-3 py-2 md:hidden">
      {nav.map(({ to, label, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          className={({ isActive }) =>
            cx("rounded-md px-2.5 py-1.5 text-sm whitespace-nowrap", isActive ? "bg-accent-soft text-accent" : "text-muted")
          }
        >
          {label}
        </NavLink>
      ))}
    </div>
  );
}
