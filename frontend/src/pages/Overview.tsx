import { useState } from "react";
import { Link } from "react-router-dom";
import { CircleCheck, CircleX, Inbox, LoaderCircle, MessageSquare, RefreshCw } from "lucide-react";
import { api, useApi, withProject, type Overview as OverviewData } from "../api";
import { AuthorChip, Badge, Button, Card, CardHeader, EmptyState, ErrorBanner, LoadingBlock, PageHeader, SeverityCounts, cx, useToast } from "../components/ui";
import { DailyChart, RepoBars, StackedBar } from "../components/charts";
import { NewReviewBadge } from "./PullRequests";
import { useSession } from "../session";
import { formatCost, formatDuration, timeAgo } from "../format";
import { ActivityItem } from "../components/activity";

export default function Overview() {
  const { me, projectId, can } = useSession();
  const project = me.projects.find((p) => p.id === projectId);
  const [limits, setLimits] = useState({ attention: 10, reviews: 8, activity: 12 });
  const { data, error } = useApi<OverviewData>(
    withProject(`/overview?attention_limit=${limits.attention}&reviews_limit=${limits.reviews}&activity_limit=${limits.activity}`, projectId),
    5000,
    true,
  );
  const myGithub = me.auth_enabled ? me.user.github_login : me.service_github_user;
  const more = (key: keyof typeof limits, by: number) => setLimits((l) => ({ ...l, [key]: l[key] + by }));
  const toast = useToast();
  const [checking, setChecking] = useState(false);

  const checkNow = async () => {
    setChecking(true);
    try {
      await api("/poll", { method: "POST" });
      toast("success", "Checking all repositories for new pull requests");
    } finally {
      setTimeout(() => setChecking(false), 1500);
    }
  };

  return (
    <>
      <PageHeader
        title={project ? project.name : me.projects.length > 1 ? "All projects" : "Overview"}
        description={
          project?.paused
            ? "This project is paused: its repositories aren't being checked or reviewed."
            : "New pull requests are reviewed automatically. Nothing is posted to GitHub until someone approves it."
        }
        actions={
          can("triage") && (
            <Button icon={<RefreshCw className="size-4" />} loading={checking} onClick={checkNow}>
              Check now
            </Button>
          )
        }
      />
      {error && <ErrorBanner>{error}</ErrorBanner>}
      {!data ? (
        <LoadingBlock />
      ) : (
        <>
          <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat
              label="Awaiting your decision"
              value={data.totals.pending_high + data.totals.pending_medium + data.totals.pending_low}
              footer={<SeverityCounts high={data.totals.pending_high} medium={data.totals.pending_medium} low={data.totals.pending_low} />}
              highlight
            />
            <Stat label="Open pull requests" value={data.totals.open_prs} footer={<span>across {data.totals.repos} watched {data.totals.repos === 1 ? "repo" : "repos"}</span>} />
            <Stat label="Comments posted" value={data.totals.posted_count} footer={<span>{data.totals.declined_count} declined</span>} />
            <Stat label="Reviews, last 7 days" value={data.totals.reviews_7d} footer={<span>{formatCost(data.totals.cost_7d)} estimated usage</span>} />
          </div>

          <div className="mb-6 grid gap-6 lg:grid-cols-5">
            <Card className="p-5 lg:col-span-3">
              <h2 className="mb-3 text-sm font-semibold tracking-tight">Review activity by day</h2>
              <DailyChart daily={data.charts.daily} />
            </Card>
            <Card className="p-5 lg:col-span-2">
              <h2 className="text-sm font-semibold tracking-tight">Findings by severity</h2>
              <p className="mb-3 text-[13px] text-muted">Everything Claude has found, except outdated findings</p>
              <StackedBar
                empty="No findings yet."
                segments={[
                  { key: "high", label: "High", value: data.charts.severity.high ?? 0, className: "bg-high" },
                  { key: "medium", label: "Medium", value: data.charts.severity.medium ?? 0, className: "bg-medium" },
                  { key: "low", label: "Low", value: data.charts.severity.low ?? 0, className: "bg-low" },
                ]}
              />
              <h2 className="mt-6 text-sm font-semibold tracking-tight">Your decisions</h2>
              <p className="mb-3 text-[13px] text-muted">What happened to those findings</p>
              <StackedBar
                empty="No findings yet."
                segments={[
                  { key: "pending", label: "Waiting", value: data.totals.pending_high + data.totals.pending_medium + data.totals.pending_low, className: "bg-accent" },
                  { key: "posted", label: "Posted", value: data.totals.posted_count, className: "bg-ok" },
                  { key: "declined", label: "Declined", value: data.totals.declined_count, className: "bg-muted/50" },
                ]}
              />
            </Card>
          </div>

          <Card className="mb-6 p-5">
            <h2 className="text-sm font-semibold tracking-tight">Waiting by repository</h2>
            <p className="mb-3 text-[13px] text-muted">Findings that need your decision. Click a repository to see its pull requests.</p>
            <RepoBars repos={data.charts.by_repo} />
          </Card>

          <div className="grid gap-6 lg:grid-cols-5">
            <Card className="lg:col-span-3">
              <CardHeader title="Needs your review" description="Pull requests with findings you haven't accepted or declined" />
              {data.attention.length === 0 ? (
                <EmptyState icon={<Inbox className="size-5" />} title="You're all caught up">
                  New findings show up here as soon as a review finishes.
                </EmptyState>
              ) : (
                <ul className="divide-y divide-border">
                  {data.attention.map((pr) => (
                    <li key={pr.id} className="relative">
                      {!!pr.new_review && <span className="absolute top-0 bottom-0 left-0 w-0.5 bg-accent" />}
                      <Link to={`/pulls/${pr.id}`} className={cx("flex items-center gap-4 px-5 py-3.5 transition hover:bg-subtle", !!pr.new_review && "bg-accent-soft/40")}>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="truncate text-sm font-medium">{pr.title}</span>
                            {!!pr.new_review && <NewReviewBadge />}
                          </div>
                          <div className="mt-1 flex min-w-0 items-center gap-2 text-xs text-muted">
                            <AuthorChip login={pr.author} me={myGithub} />
                            <span className="truncate">
                              {pr.full_name} #{pr.number} · updated {timeAgo(pr.updated_at)}
                            </span>
                          </div>
                        </div>
                        <SeverityCounts high={pr.pending_high} medium={pr.pending_medium} low={pr.pending_low} />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
              {data.more.attention && <ShowMore onClick={() => more("attention", 20)} />}
            </Card>

            <Card className="lg:col-span-2">
              <CardHeader title="Review activity" />
              {data.queue.length > 0 && (
                <ul className="divide-y divide-border border-b border-border">
                  {data.queue.map((q) => (
                    <li key={q.id}>
                      <Link to={`/pulls/${q.id}`} className="flex items-center gap-3 px-5 py-3 hover:bg-subtle">
                        {q.review_status === "reviewing" ? (
                          <LoaderCircle className="size-4 shrink-0 animate-spin text-accent" />
                        ) : (
                          <span className="size-4 shrink-0 rounded-full border-2 border-dashed border-muted/50" />
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-sm">{q.title}</div>
                          <div className="text-xs text-muted">
                            {q.full_name} #{q.number} · {q.review_status === "reviewing" ? "reviewing now" : "queued"}
                          </div>
                        </div>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
              {data.recent_reviews.length === 0 && data.queue.length === 0 ? (
                <EmptyState icon={<RefreshCw className="size-5" />} title="No reviews yet">
                  Add a repository and open a pull request to see it here.
                </EmptyState>
              ) : (
                <ul className="divide-y divide-border">
                  {data.recent_reviews.map((r) => (
                    <li key={r.id} className="relative">
                      {!!r.is_new && <span className="absolute top-0 bottom-0 left-0 w-0.5 bg-accent" />}
                      <Link to={`/pulls/${r.pr_id}`} className={cx("flex items-center gap-3 px-5 py-3 hover:bg-subtle", !!r.is_new && "bg-accent-soft/40")}>
                        {r.status === "done" ? (
                          <CircleCheck className="size-4 shrink-0 text-ok" />
                        ) : (
                          <CircleX className="size-4 shrink-0 text-high" />
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate text-sm">{r.title}</span>
                            {!!r.is_new && <Badge className="bg-accent px-1.5 py-0 text-[10px] text-white">New</Badge>}
                          </div>
                          <div className="truncate text-xs text-muted">
                            {r.full_name.split("/")[1]} #{r.number} · {r.author} ·{" "}
                            {r.status === "done"
                              ? `${r.finding_count ?? 0} findings · ${formatDuration(r.duration_ms)}${r.claude_auth === "api_key" ? " · API key" : ""}`
                              : r.error ?? "failed"}
                          </div>
                        </div>
                        <span className="shrink-0 text-xs text-muted">{timeAgo(r.finished_at)}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
              {data.more.reviews && <ShowMore onClick={() => more("reviews", 20)} />}
            </Card>
          </div>

          <Card className="mt-6">
            <CardHeader
              title="Activity from others"
              description="Latest reviews, approvals and comments by other people on watched pull requests"
            />
            {data.recent_activity.length === 0 ? (
              <EmptyState icon={<MessageSquare className="size-5" />} title="No activity yet">
                Approvals, change requests and comments from your team show up here.
              </EmptyState>
            ) : (
              <ul className="divide-y divide-border">
                {data.recent_activity.map((a) => (
                  <ActivityItem key={a.id} a={a} highlight={!!a.is_new} pr={{ id: a.pr_id, number: a.number, title: a.title, full_name: a.full_name }} />
                ))}
              </ul>
            )}
            {data.more.activity && <ShowMore onClick={() => more("activity", 20)} />}
          </Card>
        </>
      )}
    </>
  );
}

function ShowMore({ onClick }: { onClick: () => void }) {
  return (
    <div className="border-t border-border px-5 py-2.5">
      <Button size="sm" variant="ghost" onClick={onClick}>
        Show more
      </Button>
    </div>
  );
}

function Stat({ label, value, footer, highlight }: { label: string; value: number; footer: React.ReactNode; highlight?: boolean }) {
  return (
    <Card className="p-5">
      <div className="text-[13px] font-medium text-muted">{label}</div>
      <div className={`mt-1.5 text-3xl font-semibold tracking-tight tabular-nums ${highlight && value ? "text-accent" : ""}`}>{value}</div>
      <div className="mt-3 text-xs text-muted">{footer}</div>
    </Card>
  );
}
