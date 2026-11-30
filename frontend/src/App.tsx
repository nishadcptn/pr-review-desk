import { NavLink, Route, Routes } from "react-router-dom";
import { CircleAlert, FolderGit2, GitPullRequest, History as HistoryIcon, LayoutDashboard, LoaderCircle, Settings as SettingsIcon } from "lucide-react";
import { useApi, type Status } from "./api";
import { cx } from "./components/ui";
import { timeAgo } from "./format";
import Overview from "./pages/Overview";
import Repositories from "./pages/Repositories";
import PullRequests from "./pages/PullRequests";
import PullRequestDetail from "./pages/PullRequestDetail";
import History from "./pages/History";
import Settings from "./pages/Settings";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/pulls", label: "Pull requests", icon: GitPullRequest },
  { to: "/repos", label: "Repositories", icon: FolderGit2 },
  { to: "/history", label: "History", icon: HistoryIcon },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
];

export default function App() {
  const { data: status } = useApi<Status>("/status", 4000);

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
        <nav className="flex flex-col gap-0.5 px-3">
          {NAV.map(({ to, label, icon: Icon, end }) => (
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
        <div className="mt-auto border-t border-border p-4">
          <StatusPanel status={status} />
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
          </Routes>
        </main>
      </div>
    </div>
  );
}

function StatusPanel({ status }: { status: Status | null }) {
  if (!status) return null;
  return (
    <div className="space-y-2.5 text-xs">
      {status.gh_user ? (
        <div className="flex items-center gap-2">
          <img src={`https://github.com/${status.gh_user}.png?size=48`} alt="" className="size-6 rounded-full bg-subtle" />
          <div className="min-w-0">
            <div className="truncate font-medium text-fg">{status.gh_user}</div>
            <div className="text-muted">Comments post as you</div>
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
  return (
    <div className="flex gap-1 overflow-x-auto border-b border-border bg-sidebar px-3 py-2 md:hidden">
      {NAV.map(({ to, label, end }) => (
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
