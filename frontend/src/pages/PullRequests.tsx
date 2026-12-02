import { useEffect, useMemo, useRef } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { GitMerge, GitPullRequest, GitPullRequestClosed, GitPullRequestDraft, Search, Sparkles, X } from "lucide-react";
import { useApi, withProject, type PullRequest, type Repo } from "../api";
import { AuthorChip, Badge, Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, ReviewStatusBadge, SeverityCounts, cx, inputClass } from "../components/ui";
import { timeAgo } from "../format";
import { PrStateChips } from "../components/activity";
import { useSession } from "../session";

const FILTERS = {
  all: { label: "Everything", test: () => true },
  pending: { label: "Needs my decision", test: (pr: PullRequest) => pr.pending_high + pr.pending_medium + pr.pending_low > 0 },
  review: { label: "New review", test: (pr: PullRequest) => pr.new_review > 0 },
  activity: { label: "New activity", test: (pr: PullRequest) => pr.new_activity > 0 },
  approved: { label: "Approved", test: (pr: PullRequest) => pr.approved_by.length > 0 && !pr.merged },
  changes: { label: "Changes requested", test: (pr: PullRequest) => pr.changes_requested_by.length > 0 },
  merged: { label: "Merged", test: (pr: PullRequest) => !!pr.merged },
};
type FilterKey = keyof typeof FILTERS;

// The list's filters live in the URL. The last set is remembered so that leaving the
// page (to open a PR, or via the sidebar) and coming back restores them.
const SAVED_KEY = "prr.pulls.search";

/** Link back to the pull request list with the filters it was last left with. */
export function pullsLink(): string {
  try {
    const saved = localStorage.getItem(SAVED_KEY);
    return saved ? `/pulls?${saved}` : "/pulls";
  } catch {
    return "/pulls";
  }
}

export default function PullRequests() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const repoId = params.get("repo") ?? "";
  const state = params.get("state") ?? "open";
  const query = params.get("q") ?? "";
  const author = params.get("author") ?? "";
  const filter = (params.get("filter") ?? "all") as FilterKey;

  // Restore the saved filters when the page is opened without any.
  const restored = useRef(false);
  useEffect(() => {
    if (!restored.current) {
      restored.current = true;
      const saved = pullsLink().split("?")[1];
      if (!location.search && saved) {
        setParams(new URLSearchParams(saved), { replace: true });
        return;
      }
    }
    try {
      localStorage.setItem(SAVED_KEY, params.toString());
    } catch {
      /* storage unavailable */
    }
  }, [params, location.search, setParams]);

  const session = useSession();
  const { data: repos } = useApi<Repo[]>(withProject("/repos", session.projectId), 0, true);
  const path = withProject(`/prs?state=${state}${repoId ? `&repo_id=${repoId}` : ""}`, session.projectId);
  const { data: prs, error } = useApi<PullRequest[]>(path, 5000, true);
  const me = session.me.auth_enabled ? session.me.user.github_login : session.me.service_github_user;

  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const authors = useMemo(() => {
    const counts = new Map<string, number>();
    prs?.forEach((pr) => pr.author && counts.set(pr.author, (counts.get(pr.author) ?? 0) + 1));
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [prs]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (prs ?? []).filter((pr) => {
      if (!(FILTERS[filter] ?? FILTERS.all).test(pr)) return false;
      if (author && pr.author !== author) return false;
      if (!q) return true;
      return `${pr.title} ${pr.full_name} #${pr.number} ${pr.author}`.toLowerCase().includes(q);
    });
  }, [prs, query, filter, author]);

  const filtered = params.toString() !== "";

  return (
    <>
      <PageHeader title="Pull requests" description="Every pull request in your watched repositories, with Claude's review status." />
      {error && <ErrorBanner>{error}</ErrorBanner>}

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative min-w-56 flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" />
          <input className={cx(inputClass, "pl-9")} placeholder="Search title, repo, author…" value={query} onChange={(e) => setParam("q", e.target.value)} />
        </div>
        <select className={cx(inputClass, "!w-auto")} value={repoId} onChange={(e) => setParam("repo", e.target.value)}>
          <option value="">All repositories</option>
          {repos?.map((r) => (
            <option key={r.id} value={r.id}>
              {r.full_name}
            </option>
          ))}
        </select>
        <select className={cx(inputClass, "!w-auto")} value={author} onChange={(e) => setParam("author", e.target.value)}>
          <option value="">All authors</option>
          {author && !authors.some(([a]) => a === author) && <option value={author}>{author}</option>}
          {authors.map(([a, n]) => (
            <option key={a} value={a}>
              {a}
              {me && a.toLowerCase() === me.toLowerCase() ? " (you)" : ""} · {n}
            </option>
          ))}
        </select>
        <div className="flex h-9 rounded-lg border border-border bg-panel p-0.5">
          {["open", "closed", "all"].map((s) => (
            <button
              key={s}
              onClick={() => setParam("state", s === "open" ? "" : s)}
              className={cx("rounded-md px-3 text-sm capitalize transition", state === s ? "bg-subtle font-medium text-fg" : "text-muted hover:text-fg")}
            >
              {s}
            </button>
          ))}
        </div>
        <select className={cx(inputClass, "!w-auto")} value={filter} onChange={(e) => setParam("filter", e.target.value === "all" ? "" : e.target.value)}>
          {Object.entries(FILTERS).map(([key, f]) => (
            <option key={key} value={key}>
              {f.label}
            </option>
          ))}
        </select>
        {filtered && (
          <button onClick={() => setParams(new URLSearchParams(), { replace: true })} className="inline-flex h-9 items-center gap-1 rounded-lg px-2.5 text-sm text-muted hover:bg-subtle hover:text-fg">
            <X className="size-3.5" /> Clear
          </button>
        )}
      </div>

      <Card>
        {!prs ? (
          <LoadingBlock />
        ) : visible.length === 0 ? (
          <EmptyState icon={<GitPullRequest className="size-5" />} title="No pull requests">
            {prs.length ? "Nothing matches these filters." : "When someone opens a pull request in a watched repository, it appears here."}
          </EmptyState>
        ) : (
          <ul className="divide-y divide-border">
            {visible.map((pr) => (
              <li key={pr.id} className="relative">
                {!!pr.new_review && <span className="absolute top-0 bottom-0 left-0 w-0.5 bg-accent" />}
                <Link
                  to={`/pulls/${pr.id}`}
                  className={cx("flex items-center gap-4 px-5 py-3.5 transition hover:bg-subtle", !!pr.new_review && "bg-accent-soft/40")}
                >
                  <PrIcon pr={pr} />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="truncate text-sm font-medium">{pr.title}</span>
                      {!!pr.new_review && <NewReviewBadge />}
                      <PrStateChips pr={pr} />
                    </div>
                    <div className="mt-1 flex min-w-0 items-center gap-2 text-xs text-muted">
                      <AuthorChip login={pr.author} me={me} />
                      <span className="truncate">
                        {pr.full_name} #{pr.number} · {pr.head_ref} → {pr.base_ref} · updated {timeAgo(pr.updated_at)}
                      </span>
                    </div>
                  </div>
                  <div className="hidden sm:block">
                    <ReviewStatusBadge status={pr.review_status} />
                  </div>
                  <SeverityCounts high={pr.pending_high} medium={pr.pending_medium} low={pr.pending_low} />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

/** A review finished since you last opened the pull request. */
export function NewReviewBadge() {
  return (
    <Badge className="bg-accent text-white">
      <span title="Claude finished a review since you last opened this pull request" className="inline-flex items-center gap-1">
        <Sparkles className="size-3" /> New review
      </span>
    </Badge>
  );
}

export function PrIcon({ pr }: { pr: Pick<PullRequest, "state" | "is_draft" | "merged"> }) {
  if (pr.merged) return <GitMerge className="size-4.5 shrink-0 text-merged" />;
  if (pr.state === "closed") return <GitPullRequestClosed className="size-4.5 shrink-0 text-muted" />;
  if (pr.is_draft) return <GitPullRequestDraft className="size-4.5 shrink-0 text-muted" />;
  return <GitPullRequest className="size-4.5 shrink-0 text-ok" />;
}
