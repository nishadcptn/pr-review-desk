import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { GitMerge, GitPullRequest, GitPullRequestClosed, GitPullRequestDraft, Search, Sparkles, X } from "lucide-react";
import { useApi, withProject, type PullRequest, type Repo } from "../api";
import { AuthorChip, Badge, Button, Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, ReviewStatusBadge, SeverityCounts, cx, inputClass } from "../components/ui";
import { timeAgo } from "../format";
import { PrStateChips } from "../components/activity";
import { useSession } from "../session";

const FILTERS = {
  all: "Everything",
  pending: "Needs my decision",
  review: "New review",
  activity: "New activity",
  approved: "Approved",
  changes: "Changes requested",
  merged: "Merged",
};

interface InboxPage {
  items: PullRequest[];
  authors: { author: string; count: number }[];
  page: number;
  has_next: boolean;
}

// The list's filters live in the URL. The last set is remembered so that leaving the
// page (to open a PR, or via the sidebar) and coming back restores them.
const SAVED_KEY = "prr.pulls.search";

function readViews(key: string): { name: string; query: string }[] {
  try {
    const views: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
    return Array.isArray(views) ? views.filter((view) =>
      view && typeof view.name === "string" && typeof view.query === "string").slice(0, 20) : [];
  } catch {
    return [];
  }
}

function SavedInboxViews({ storageKey, params, apply }: {
  storageKey: string;
  params: URLSearchParams;
  apply: (params: URLSearchParams) => void;
}) {
  const [views, setViews] = useState(() => readViews(storageKey));
  const [name, setName] = useState("");
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");
  const label = name.trim();

  function save(next: typeof views) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
      setViews(next);
      setError("");
      return true;
    } catch {
      setError("Saved views could not be stored in this browser.");
      return false;
    }
  }

  return (
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <select className={cx(inputClass, "!w-auto max-w-full")} aria-label="Saved inbox view" value={selected}
        onChange={(event) => setSelected(event.target.value)}>
        <option value="">Saved views</option>
        {views.map((view) => <option key={view.name}>{view.name}</option>)}
      </select>
      {selected && <Button size="sm" onClick={() => {
        const view = views.find((item) => item.name === selected);
        if (view) apply(new URLSearchParams(view.query));
      }}>Apply view</Button>}
      <form className="flex flex-wrap items-center gap-2" onSubmit={(event) => {
        event.preventDefault();
        if (!label) return;
        const query = new URLSearchParams(params);
        query.delete("page");
        const remaining = views.filter((view) => view.name !== label);
        if (remaining.length >= 20) {
          setError("Remove a saved view before adding another.");
          return;
        }
        if (save([...remaining, { name: label, query: query.toString() }])) {
          setSelected(label);
          setName("");
        }
      }}>
        <input className={cx(inputClass, "!w-auto max-w-full")} aria-label="Inbox view name" placeholder="Name this view"
          maxLength={60} value={name} onChange={(event) => setName(event.target.value)} />
        <Button type="submit" size="sm" disabled={!label}>Save view</Button>
      </form>
      {selected && <Button size="sm" onClick={() => {
        if (save(views.filter((view) => view.name !== selected))) setSelected("");
      }}>Remove view</Button>}
      {error && <p role="alert" className="text-sm text-muted">{error}</p>}
    </div>
  );
}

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
  const filter = params.get("filter") ?? "all";
  const reviewStatus = params.get("review_status") ?? "";
  const sort = params.get("sort") ?? "updated";
  const page = Math.max(1, Math.min(100000, Number.parseInt(params.get("page") ?? "1", 10) || 1));
  const [search, setSearch] = useState(query);
  useEffect(() => {
    const timer = setTimeout(() => setSearch(query), 250);
    return () => clearTimeout(timer);
  }, [query]);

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
  const inbox = new URLSearchParams({ state, page: String(page), q: search, author, filter, sort });
  if (repoId) inbox.set("repo_id", repoId);
  if (reviewStatus) inbox.set("review_status", reviewStatus);
  const path = withProject(`/prs?${inbox}`, session.projectId);
  const { data: result, error } = useApi<InboxPage>(path, 5000);
  const me = session.me.auth_enabled ? session.me.user.github_login : session.me.service_github_user;

  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (key !== "page") next.delete("page");
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const previousProject = useRef(session.projectId);
  useEffect(() => {
    if (previousProject.current !== session.projectId) {
      previousProject.current = session.projectId;
      if (params.has("page")) {
        const next = new URLSearchParams(params);
        next.delete("page");
        setParams(next, { replace: true });
      }
    }
  }, [session.projectId, params, setParams]);

  const viewsKey = `prr.pulls.views.${session.me.user.id}.${session.projectId ?? "all"}`;
  const authors = result?.authors ?? [];
  const filtered = params.toString() !== "";

  return (
    <>
      <PageHeader title="Pull requests" description="Every pull request in your watched repositories, with their review status." />
      {error && <ErrorBanner>{error}</ErrorBanner>}

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative min-w-56 flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" />
          <input className={cx(inputClass, "pl-9")} aria-label="Search pull requests" maxLength={200} placeholder="Search title, repo, author…" value={query} onChange={(e) => setParam("q", e.target.value)} />
        </div>
        <select className={cx(inputClass, "!w-auto")} aria-label="Repository" value={repoId} onChange={(e) => setParam("repo", e.target.value)}>
          <option value="">All repositories</option>
          {repos?.map((r) => (
            <option key={r.id} value={r.id}>
              {r.full_name}
            </option>
          ))}
        </select>
        <select className={cx(inputClass, "!w-auto")} aria-label="Author" value={author} onChange={(e) => setParam("author", e.target.value)}>
          <option value="">All authors</option>
          {author && !authors.some((entry) => entry.author === author) && <option value={author}>{author}</option>}
          {authors.map(({ author: a, count: n }) => (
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
        <select className={cx(inputClass, "!w-auto")} aria-label="Finding and activity filter" value={filter} onChange={(e) => setParam("filter", e.target.value === "all" ? "" : e.target.value)}>
          {Object.entries(FILTERS).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
        <select aria-label="Review status" className={cx(inputClass, "!w-auto")} value={reviewStatus}
          onChange={(event) => setParam("review_status", event.target.value)}>
          <option value="">All review states</option>
          {["new", "queued", "reviewing", "done", "failed", "skipped"].map((status) => (
            <option key={status} value={status}>{status[0].toUpperCase() + status.slice(1)}</option>
          ))}
        </select>
        <select aria-label="Sort pull requests" className={cx(inputClass, "!w-auto")} value={sort}
          onChange={(event) => setParam("sort", event.target.value === "updated" ? "" : event.target.value)}>
          <option value="updated">Recently updated</option>
          <option value="oldest">Oldest update</option>
          <option value="title">Title</option>
          <option value="risk">Elevated risk first</option>
          <option value="urgency">Review urgency</option>
        </select>
        {filtered && (
          <button onClick={() => setParams(new URLSearchParams(), { replace: true })} className="inline-flex h-9 items-center gap-1 rounded-lg px-2.5 text-sm text-muted hover:bg-subtle hover:text-fg">
            <X className="size-3.5" /> Clear
          </button>
        )}
      </div>

      <SavedInboxViews key={viewsKey} storageKey={viewsKey} params={params}
        apply={(view) => setParams(view, { replace: true })} />

      <Card>
        {!result ? (
          <LoadingBlock />
        ) : result.items.length === 0 ? (
          <EmptyState icon={<GitPullRequest className="size-5" />} title="No pull requests">
            {filtered ? "Nothing matches these filters." : "When someone opens a pull request in a watched repository, it appears here."}
          </EmptyState>
        ) : (
          <ul className="divide-y divide-border">
            {result.items.map((pr) => (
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
                      {pr.merge_risk?.level === "elevated" && (
                        <span className="text-xs font-medium">Elevated merge risk</span>
                      )}
                    </div>
                    {pr.merge_risk?.level === "elevated" && pr.merge_risk.reasons[0] && (
                      <p className="mt-1 break-words text-xs text-muted">{pr.merge_risk.reasons[0]}</p>
                    )}
                    <div className="mt-1 flex min-w-0 items-center gap-2 text-xs text-muted">
                      {pr.provider && pr.provider !== "github" ? <span>{pr.author}</span> : <AuthorChip login={pr.author} me={me} />}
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
      {result?.page === page && (page > 1 || result.has_next) && (
        <nav aria-label="Pull request pages" className="mt-4 flex items-center justify-between gap-2">
          <Button size="sm" disabled={page === 1} onClick={() => setParam("page", page === 2 ? "" : String(page - 1))}>
            Previous
          </Button>
          <span className="text-sm text-muted" aria-live="polite">Page {page}</span>
          <Button size="sm" disabled={!result.has_next} onClick={() => setParam("page", String(page + 1))}>
            Next
          </Button>
        </nav>
      )}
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
