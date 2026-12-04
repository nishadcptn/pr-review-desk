import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ArrowLeft, Check, CircleAlert, CircleCheck, ExternalLink, FileCode, GitBranch, Inbox, MessageSquare, Pencil, RefreshCw, Sparkles, Undo2, X } from "lucide-react";
import { api, useApi, type Activity, type Finding, type FindingStatus, type JiraAssessment, type Permission, type PullRequest, type QaCheck, type Review, type ReviewImpact, type Severity } from "../api";
import { AuthorChip, Badge, Button, Card, EmptyState, ErrorBanner, LoadingBlock, Modal, ReviewStatusBadge, SeverityBadge, cx, inputClass, useToast } from "../components/ui";
import { formatCost, formatDuration, shortSha, timeAgo } from "../format";
import { NewReviewBadge, PrIcon, pullsLink } from "./PullRequests";
import { ActivityItem, PrStateChips } from "../components/activity";
import { useSession } from "../session";
import { FixProposals } from "../components/FixProposals";
import { PullRequestChat } from "../components/PullRequestChat";
import { ReviewDraft } from "../components/ReviewDraft";
import { PullRequestDiff } from "../components/PullRequestDiff";

interface Detail {
  pr: PullRequest;
  findings: Finding[];
  reviews: Review[];
  activity: Activity[];
  project: { id: number; name: string; require_own_github: boolean };
  permissions: Permission[];
  chat_enabled?: boolean;
  fix_proposals_enabled?: boolean;
  related_pull_requests?: { id: number; number: number; title: string; overlap_count: number; paths: string[]; dependency_paths?: string[] }[];
}

const TABS: { key: FindingStatus; label: string }[] = [
  { key: "pending", label: "Needs decision" },
  { key: "posted", label: "Posted" },
  { key: "declined", label: "Declined" },
  { key: "outdated", label: "Outdated" },
];

export default function PullRequestDetail() {
  const { id } = useParams();
  const { data, error, reload } = useApi<Detail>(`/prs/${id}`, 5000);
  const [tab, setTab] = useState<FindingStatus>("pending");
  const [severity, setSeverity] = useState<Severity | "all">("all");
  const [bulkPosting, setBulkPosting] = useState(false);
  const [requesting, setRequesting] = useState(false);
  const [approving, setApproving] = useState(false);
  const session = useSession();
  const me = session.me.auth_enabled ? session.me.user.github_login : session.me.service_github_user;
  const toast = useToast();

  // Remember what was new when you opened the PR, then mark it seen. The highlights
  // stay for this visit even though the next refresh no longer reports them as new.
  const [newIds, setNewIds] = useState<Set<number>>(new Set());
  const [lastViewed, setLastViewed] = useState<{ at: string | null; newReview: boolean }>({ at: null, newReview: false });
  const seenFor = useRef<string | null>(null);
  useEffect(() => {
    if (!data || data.pr.id !== Number(id) || seenFor.current === id) return;
    seenFor.current = id ?? null;
    setNewIds(new Set(data.activity.filter((a) => a.is_new && !a.is_mine).map((a) => a.id)));
    setLastViewed({ at: data.pr.last_viewed_at, newReview: !!data.pr.new_review });
    api(`/prs/${data.pr.id}/seen`, { method: "POST" }).catch(() => {});
  }, [data, id]);

  const counts = useMemo(() => {
    const c: Record<FindingStatus, number> = { pending: 0, posted: 0, declined: 0, outdated: 0 };
    data?.findings.forEach((f) => c[f.status]++);
    return c;
  }, [data]);

  if (error && !data) return <ErrorBanner>{error}</ErrorBanner>;
  if (!data) return <LoadingBlock />;

  const { pr, reviews } = data;
  const hostLabel = pr.provider === "gitlab" ? "GitLab" : pr.provider === "bitbucket" ? "Bitbucket" : "GitHub";
  const can = (p: Permission) => data.permissions.includes(p);
  const latest = reviews[0];
  const shown = data.findings.filter((f) => f.status === tab && (severity === "all" || f.severity === severity));
  const busy = pr.review_status === "queued" || pr.review_status === "reviewing";
  const mine = !!me && !!pr.author && pr.author.toLowerCase() === me.toLowerCase();
  const approvedByMe = !!me && pr.approved_by.some((a) => a.toLowerCase() === me.toLowerCase());
  // Findings from a review that finished after your previous visit.
  const isNewFinding = (f: Finding) => lastViewed.newReview && f.status === "pending" && f.created_at > (lastViewed.at ?? "");

  const requestReview = async () => {
    setRequesting(true);
    try {
      await api(`/prs/${pr.id}/review`, { method: "POST" });
      toast("success", "Review queued");
      reload();
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setRequesting(false);
    }
  };

  const postAllShown = async () => {
    if (!confirm(`Post ${shown.length} comment${shown.length === 1 ? "" : "s"} to GitHub as you?`)) return;
    setBulkPosting(true);
    let ok = 0;
    for (const f of shown) {
      try {
        await api(`/findings/${f.id}/accept`, { method: "POST", body: {} });
        ok++;
      } catch (e) {
        toast("error", `${f.title}: ${(e as Error).message}`);
      }
    }
    setBulkPosting(false);
    if (ok) toast("success", `Posted ${ok} comment${ok === 1 ? "" : "s"}`);
    reload();
  };

  return (
    <>
      <Link to={pullsLink()} className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4" /> Pull requests
      </Link>

      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex items-start gap-2.5">
            <div className="mt-1.5">
              <PrIcon pr={pr} />
            </div>
            <h1 className="text-[22px] leading-snug font-semibold tracking-tight">
              {pr.title} <span className="font-normal text-muted">#{pr.number}</span>
            </h1>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 pl-7 text-sm text-muted">
            {hostLabel === "GitHub" ? <AuthorChip login={pr.author} me={me} size="md" /> : <span>{pr.author}</span>}
            <span>{pr.full_name}</span>
            <span className="inline-flex items-center gap-1">
              <GitBranch className="size-3.5" />
              <code className="font-mono text-xs">{pr.head_ref}</code> → <code className="font-mono text-xs">{pr.base_ref}</code>
            </span>
            <ReviewStatusBadge status={pr.review_status} />
            <PrStateChips pr={pr} showNew={false} />
            {lastViewed.newReview && <NewReviewBadge />}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <a href={pr.url} target="_blank" rel="noreferrer">
            <Button icon={<ExternalLink className="size-4" />}>{hostLabel}</Button>
          </a>
          {pr.state === "open" && can("triage") && (
            <Button icon={<RefreshCw className="size-4" />} onClick={requestReview} loading={requesting} disabled={busy}>
              {pr.review_status === "skipped" || pr.review_status === "new" ? "Review now" : "Re-review"}
            </Button>
          )}
          {pr.state === "open" && can("approve") && (
            <Button
              variant="success"
              icon={<CircleCheck className="size-4" />}
              disabled={mine}
              title={mine ? "GitHub doesn't let you approve your own pull request" : approvedByMe ? "You've already approved this; approving again adds another approval at the latest commit" : undefined}
              onClick={() => setApproving(true)}
            >
              {approvedByMe ? "Approve again" : "Approve"}
            </Button>
          )}
        </div>
      </div>

      <ApproveDialog key={`${session.me.user.id}-${data.project.id}-${pr.id}`} open={approving} onClose={() => setApproving(false)} pr={pr} project={data.project} pending={counts.pending} onDone={reload} />
      <ReviewDraft key={`draft-${pr.id}`} endpoint={`/prs/${pr.id}/description-draft`} />
      <GitHubStatus pr={pr} pending={counts.pending} />
      <ReviewSummary pr={pr} latest={latest} />
      {!!data.related_pull_requests?.length && (
        <details className="mt-4 rounded-lg border border-border bg-panel p-4 text-sm">
          <summary className="cursor-pointer font-medium">Overlapping pull requests</summary>
          <p className="mt-2 text-muted">These open pull requests changed some of the same paths in their latest reviewed commits.</p>
          <ul className="mt-2 space-y-2">
            {data.related_pull_requests.map((related) => (
              <li key={related.id}>
                <Link className="text-accent hover:underline" to={`/pulls/${related.id}`}>
                  #{related.number} {related.title}
                </Link>
                <p className="break-words text-xs text-muted">
                  {related.overlap_count} {related.overlap_count === 1 ? "shared path" : "shared paths"} · {related.paths.join(", ")}
                  {!!related.dependency_paths?.length && ` · Shared dependency files: ${related.dependency_paths.join(", ")}`}
                </p>
              </li>
            ))}
          </ul>
        </details>
      )}
      <PullRequestDiff key={pr.id} pr={pr} findings={data.findings} />
      {can("triage") && <PrivateReviewNote key={`note-${data.project.id}-${pr.id}`} prId={pr.id} />}
      {data.chat_enabled && <PullRequestChat key={`chat-${pr.id}`} prId={pr.id} headSha={pr.head_sha} />}
      {data.fix_proposals_enabled && <FixProposals key={`fix-${pr.id}`} pr={pr} findings={data.findings} />}

      <div className="mt-8 mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex gap-1 border-b border-border">
          {TABS.map((t) => (
            <button
              key={t.key}
              onClick={() => setTab(t.key)}
              className={cx(
                "-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm transition",
                tab === t.key ? "border-accent font-medium text-fg" : "border-transparent text-muted hover:text-fg",
              )}
            >
              {t.label}
              <span className={cx("rounded-full px-1.5 text-xs tabular-nums", tab === t.key && t.key === "pending" && counts.pending ? "bg-accent text-white" : "bg-subtle text-muted")}>
                {counts[t.key]}
              </span>
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2">
          <div className="flex h-8 rounded-lg border border-border bg-panel p-0.5">
            {(["all", "high", "medium", "low"] as const).map((s) => (
              <button
                key={s}
                onClick={() => setSeverity(s)}
                className={cx("rounded-md px-2.5 text-[13px] capitalize transition", severity === s ? "bg-subtle font-medium text-fg" : "text-muted hover:text-fg")}
              >
                {s}
              </button>
            ))}
          </div>
          {tab === "pending" && shown.length > 1 && can("post") && (
            <Button size="sm" variant="success" icon={<Check className="size-4" />} loading={bulkPosting} onClick={postAllShown}>
              Post all {shown.length}
            </Button>
          )}
        </div>
      </div>

      {shown.length === 0 ? (
        <Card>
          <EmptyState icon={<Inbox className="size-5" />} title={tab === "pending" ? "Nothing waiting for you" : `No ${tab} findings`}>
            {tab === "pending" && pr.review_status === "done" && counts.posted + counts.declined === 0
              ? "Claude didn't find anything worth commenting on in this pull request."
              : null}
          </EmptyState>
        </Card>
      ) : (
        <div className="space-y-3">
          {shown.map((f) => (
            <FindingCard key={f.id} finding={f} pr={pr} isNew={isNewFinding(f)} permissions={data.permissions} onChange={reload} />
          ))}
        </div>
      )}

      <ActivitySection activity={data.activity} newIds={newIds} url={pr.url} />

      {reviews.length > 0 && <ReviewHistory reviews={reviews} />}
    </>
  );
}

function ReviewSummary({ pr, latest }: { pr: PullRequest; latest: Review | undefined }) {
  if (pr.review_status === "skipped" && !latest) {
    return (
      <Card className="flex items-start gap-3 p-5">
        <CircleAlert className="mt-0.5 size-5 shrink-0 text-muted" />
        <div className="text-sm text-muted">
          This pull request wasn't reviewed automatically, either because it was already open when you added the repository or because it's a draft. Use{" "}
          <span className="font-medium text-fg">Review now</span> to review it.
        </div>
      </Card>
    );
  }
  if (!latest) return null;
  return (
    <Card className="p-5">
      <div className="flex items-start gap-3">
        <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent">
          <Sparkles className="size-4" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-muted">
            <span className="font-medium text-fg">AI review estimate</span>
            {latest.head_sha && <span>at <code className="font-mono">{shortSha(latest.head_sha)}</code></span>}
            {latest.status === "running" ? <span>in progress…</span> : <span>{timeAgo(latest.finished_at)}</span>}
            {latest.duration_ms != null && <span>{formatDuration(latest.duration_ms)}</span>}
            {latest.cost_usd != null && <span>{formatCost(latest.cost_usd)}</span>}
          </div>
          {latest.status === "failed" ? (
            <p className="mt-1.5 text-sm break-words text-high">{latest.error}</p>
          ) : latest.status === "running" ? (
            <p className="mt-1.5 text-sm text-muted">The review provider is reading the changes. Findings will appear here when it finishes.</p>
          ) : (
            <p className="prose-comment mt-1.5 text-sm leading-relaxed"><InlineCode text={latest.summary || "No summary."} /></p>
          )}
          {latest.verification && (
            <p className="mt-2 text-xs text-muted">
              {latest.verification.status === "done"
                ? `Verification checked ${latest.verification.checked} findings and withheld ${latest.verification.withheld}.`
                : latest.verification.status === "skipped_large_diff"
                  ? "Verification skipped because the diff exceeded its context limit."
                  : "Independent verification unavailable. Original findings retained."}
            </p>
          )}
          {latest.status === "done" && latest.impact && <ImpactSummary impact={latest.impact} />}
          {latest.status === "done" && latest.jira_assessment && <JiraCriteria data={latest.jira_assessment} />}
          {latest.status === "done" && latest.qa_plan && <QaPlan checks={latest.qa_plan} />}
          {pr.reviewed_sha && pr.head_sha !== pr.reviewed_sha && pr.state === "open" && (
            <p className="mt-2 text-[13px] text-medium">New commits were pushed after this review. A new review starts automatically.</p>
          )}
        </div>
      </div>
    </Card>
  );
}

const APPROVE_PRESETS = ["Looks good to me!", "LGTM 🚀", "Looks good, thanks for the changes!"];

function QaPlan({ checks }: { checks: QaCheck[] }) {
  return (
    <details className="mt-3 rounded-lg border border-border bg-subtle p-3 text-sm">
      <summary className="cursor-pointer font-medium">Proposed QA test plan</summary>
      <p className="mt-2 text-muted">These tests have not been run.</p>
      {!checks.length && <p className="mt-2 text-muted">No concrete test scenarios were available for this review.</p>}
      <ol className="mt-3 space-y-3">
        {checks.map((check) => (
          <li key={check.scenario} className="space-y-2 rounded-lg border border-border p-3 break-words">
            <p className="text-xs text-muted">{check.category}</p>
            <h3 className="font-medium">{check.scenario}</h3>
            {check.setup && <p><strong className="font-medium">Setup</strong> — {check.setup}</p>}
            {!!check.steps?.length && (
              <ol className="list-decimal space-y-1 ps-5">
                {check.steps.map((step, index) => <li key={index}>{step}</li>)}
              </ol>
            )}
            <p>
              <strong className="font-medium">
                {check.category === "Needs confirmation" ? "What to confirm" : "Expected result"}
              </strong> — {check.expected}
            </p>
            {!!check.paths.length && (
              <details className="text-xs text-muted">
                <summary className="cursor-pointer">Technical references</summary>
                <ul className="mt-1 space-y-1">
                  {check.paths.map((path) => <li key={path}><code>{path}</code></li>)}
                </ul>
              </details>
            )}
          </li>
        ))}
      </ol>
    </details>
  );
}

function JiraCriteria({ data }: { data: JiraAssessment }) {
  return (
    <details className="mt-3 rounded-lg border border-border bg-subtle p-3 text-sm">
      <summary className="cursor-pointer font-medium">Jira acceptance criteria</summary>
      <ul className="mt-3 space-y-3">
        {data.issues.map((issue) => (
          <li key={issue.key}>
            <p className="font-medium">{issue.key}</p>
            <p className="whitespace-pre-wrap break-words text-muted">
              {issue.status === "available" ? issue.criteria :
                issue.status === "missing" ? "No acceptance criteria found." : "Jira issue unavailable."}
            </p>
          </li>
        ))}
      </ul>
      <div className="mt-3">
        <p className="font-medium">AI assessment</p>
        <p className="whitespace-pre-wrap break-words text-muted">{data.assessment || "No assessment available."}</p>
      </div>
    </details>
  );
}

function ImpactSummary({ impact }: { impact: ReviewImpact }) {
  if (!impact.file_count) return null;
  const testImports = impact.python_test_imports;
  return (
    <details className="mt-3 rounded-lg border border-border bg-subtle p-3 text-sm">
      <summary className="cursor-pointer font-medium">Change impact</summary>
      <div className="mt-3 space-y-3">
        <div>
          <p className="font-medium">Changed areas from the diff</p>
          <p className="text-muted">{impact.file_count} files across {impact.component_count} areas</p>
          <ul className="mt-1 space-y-1">
            {impact.components.map(({ name, files }) => (
              <li key={name} className="break-words"><code className="font-mono text-xs">{name}</code> · {files}</li>
            ))}
          </ul>
        </div>
        {impact.merge_risk && (
          <div>
            <p className="font-medium">{impact.merge_risk.level === "elevated" ? "Elevated merge risk" : "No elevated risk signals"}</p>
            <ul className="mt-1 list-disc space-y-1 ps-5 text-muted">
              {impact.merge_risk.reasons.map((reason) => <li key={reason}>{reason}</li>)}
            </ul>
          </div>
        )}
        {!!impact.documentation_drift?.length && (
          <div>
            <p className="font-medium">Documentation to check for drift</p>
            <p className="text-muted">These unchanged docs reference changed code or settings.</p>
            <ul className="mt-1 space-y-1">
              {impact.documentation_drift.map(({ path, line, changed_path, reference }) => (
                <li key={JSON.stringify([path, line, reference])} className="break-words">
                  <code>{path}:{line}</code> references <code>{reference}</code>
                  {reference !== changed_path && <> from <code>{changed_path}</code></>}
                </li>
              ))}
            </ul>
          </div>
        )}
        {testImports && (
          <div>
            <p className="font-medium">Python test evidence</p>
            <p className="text-muted">
              Direct imports connect test files to changed modules. Test execution and line coverage are unknown.
              {testImports.limited && " The bounded scan may have missed references."}
            </p>
            <ul className="mt-1 space-y-2">
              {testImports.modules.map((module) => {
                const matches = testImports.references.filter((reference) => reference.changed_path === module);
                return <li key={module} className="break-words">
                  <code>{module}</code>
                  {matches.length ? (
                    <ul className="list-disc ps-5 text-muted">
                      {matches.map(({ path, line }) => <li key={JSON.stringify([path, line])}><code>{path}:{line}</code></li>)}
                    </ul>
                  ) : <p className="text-muted">No direct test imports found in the scanned files.</p>}
                </li>;
              })}
            </ul>
          </div>
        )}
        {impact.python_imports && (
          <div>
            <p className="font-medium">Direct Python imports in unchanged files</p>
            <p className="text-muted">
              {impact.python_imports.limited
                ? "The scan was limited. Additional imports may exist."
                : "Matches show where changed modules are imported."}
            </p>
            {impact.python_imports.references.length ? (
              <ul className="mt-1 space-y-1">
                {impact.python_imports.references.map(({ path, line, changed_path }) => (
                  <li key={JSON.stringify([path, line, changed_path])} className="break-words">
                    <code>{path}:{line}</code> imports <code>{changed_path}</code>
                  </li>
                ))}
              </ul>
            ) : <p className="text-muted">No matching imports found in the scanned files.</p>}
          </div>
        )}
        {impact.signals.length > 0 && (
          <div>
            <p className="font-medium">Potential impact based on paths</p>
            <ul className="mt-1 space-y-2">
              {impact.signals.map(({ label, paths }) => (
                <li key={label}>
                  {label}
                  <ul className="mt-0.5 space-y-0.5 text-muted">
                    {paths.map((path) => <li key={path}><code className="break-all font-mono text-xs">{path}</code></li>)}
                  </ul>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </details>
  );
}

function PrivateReviewNote({ prId }: { prId: number }) {
  const { me } = useSession();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const path = `/prs/${prId}/private-note`;
  const { data, error, reload } = useApi<{ body: string }>(open ? path : null, 0);

  async function save() {
    if (draft === null) return;
    setBusy(true);
    try {
      await api(path, { method: "PUT", body: { body: draft } });
      await reload();
      setDraft(null);
      toast("success", "Private note saved");
    } catch (failure) {
      toast("error", (failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="mt-4 rounded-lg border border-border bg-subtle p-3" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-sm font-medium">Private review note</summary>
      <p className="mt-2 text-sm text-muted">{me.auth_enabled ? "Visible only to you in this project." : "Stored in this local PR Review Desk instance."}</p>
      {error && <ErrorBanner>{error}</ErrorBanner>}
      {data && (
        <form className="mt-2 space-y-2" onSubmit={(event) => { event.preventDefault(); void save(); }}>
          <textarea className={cx(inputClass, "h-auto resize-y")} aria-label="Private review note text"
            rows={4} value={draft ?? data.body} maxLength={8000} disabled={busy}
            onChange={(event) => setDraft(event.target.value)} />
          <Button size="sm" type="submit" loading={busy} disabled={draft === null || draft === data.body}>Save note</Button>
        </form>
      )}
    </details>
  );
}

function readApprovalTemplates(key: string): string[] {
  try {
    const data: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
    return Array.isArray(data) ? data.filter((item) => typeof item === "string").slice(0, 12) : [];
  } catch {
    return [];
  }
}

function ApproveDialog({
  open, onClose, pr, project, pending, onDone,
}: { open: boolean; onClose: () => void; pr: PullRequest; project: Detail["project"]; pending: number; onDone: () => void }) {
  const [text, setText] = useState(APPROVE_PRESETS[0]);
  const [busy, setBusy] = useState(false);
  const { me } = useSession();
  const toast = useToast();
  const asSelf = me.auth_enabled && me.user.can_post_as_self;
  const blocked = me.auth_enabled && project.require_own_github && !asSelf;
  const templateKey = `prr.approval-templates.${me.user.id}.${project.id}`;
  const [templates, setTemplates] = useState(() => readApprovalTemplates(templateKey));
  const saved = templates.includes(text.trim());

  function updateTemplates() {
    const value = text.trim();
    const next = saved ? templates.filter((template) => template !== value) : [...templates, value];
    try {
      localStorage.setItem(templateKey, JSON.stringify(next));
      setTemplates(next);
    } catch {
      toast("error", "Templates could not be stored in this browser");
    }
  }

  const submit = async () => {
    setBusy(true);
    try {
      const res = await api<{ posted_as: string | null }>(`/prs/${pr.id}/approve`, { method: "POST", body: { body: text } });
      toast("success", `Approved #${pr.number} on GitHub${res.posted_as ? ` as ${res.posted_as}` : ""}`);
      onClose();
      onDone();
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={() => !busy && onClose()} title={`Approve #${pr.number}`}>
      <div className="mb-2 flex flex-wrap gap-1.5">
        {APPROVE_PRESETS.map((p) => (
          <button
            key={p}
            onClick={() => setText(p)}
            className={cx(
              "rounded-full border px-2.5 py-1 text-xs transition",
              text === p ? "border-ok/40 bg-ok-soft text-ok" : "border-border text-muted hover:bg-subtle hover:text-fg",
            )}
          >
            {p}
          </button>
        ))}
      </div>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={4}
        autoFocus
        placeholder="Optional comment"
        className="w-full resize-y rounded-lg border border-border bg-bg p-3 text-sm leading-relaxed outline-none focus:border-accent focus:ring-3 focus:ring-accent/15"
      />
      <div className="my-2 flex flex-wrap items-center gap-2">
        {!!templates.length && (
          <select className={cx(inputClass, "!w-auto max-w-full")} aria-label="Approval comment template"
            value={saved ? text.trim() : ""} onChange={(event) => { if (event.target.value) setText(event.target.value); }}>
            <option value="">Use a saved template</option>
            {templates.map((template) => <option key={template} value={template}>{template.slice(0, 72)}</option>)}
          </select>
        )}
        <Button size="sm" type="button" onClick={updateTemplates}
          disabled={!text.trim() || (!saved && templates.length >= 12) || text.trim().length > 5000}>
          {saved ? "Remove template" : "Save as template"}
        </Button>
      </div>
      <p className="mt-1 text-xs text-muted">
        {!me.auth_enabled ? (
          <>Submitted as an approving review under your GitHub account</>
        ) : asSelf ? (
          <>Submitted as an approving review from your GitHub account, {me.user.github_login}</>
        ) : (
          <>
            Submitted from the service's GitHub account{me.service_github_user ? ` (${me.service_github_user})` : ""}, with "Posted by {me.user.name}" added
          </>
        )}
        , at commit <code className="font-mono">{shortSha(pr.head_sha)}</code>. GitHub Markdown.
      </p>
      {blocked && (
        <p className="mt-3 rounded-lg border border-high/30 bg-high-soft px-3 py-2 text-[13px] text-high">
          {project.name} needs approvals from your own GitHub account. <a href="/account" className="underline">Connect GitHub</a> first.
        </p>
      )}
      {pending > 0 && (
        <p className="mt-3 rounded-lg border border-medium/30 bg-medium-soft px-3 py-2 text-[13px] text-medium">
          {pending} finding{pending === 1 ? " is" : "s are"} still waiting for your decision.
        </p>
      )}
      <div className="mt-4 flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        <Button variant="success" icon={<CircleCheck className="size-4" />} loading={busy} disabled={blocked} onClick={submit}>
          Approve
        </Button>
      </div>
    </Modal>
  );
}

function FindingCard({
  finding: f, pr, isNew, permissions, onChange,
}: { finding: Finding; pr: PullRequest; isNew: boolean; permissions: Permission[]; onChange: () => void }) {
  const canPost = permissions.includes("post");
  const canTriage = permissions.includes("triage");
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(f.draft_comment ?? "");
  const [busy, setBusy] = useState<"accept" | "decline" | "dismiss" | "restore" | null>(null);
  const [reason, setReason] = useState("");
  const toast = useToast();

  const act = async (action: "accept" | "decline" | "dismiss" | "restore", body?: unknown) => {
    setBusy(action);
    try {
      await api(`/findings/${f.id}/${action}`, { method: "POST", body: body ?? (reason && (action === "decline" || action === "dismiss") ? { reason } : {}) });
      toast("success", action === "accept" ? "Comment posted to GitHub" : action === "decline" ? "Finding declined" : action === "dismiss" ? "Finding dismissed" : "Moved back to Needs decision");
      setEditing(false);
      onChange();
    } catch (e) {
      toast("error", (e as Error).message);
      onChange();
    } finally {
      setBusy(null);
    }
  };

  const location = f.path ? `${f.path}${f.line ? `:${f.line}` : ""}` : null;
  const path = f.path?.split("/").map(encodeURIComponent).join("/");
  const fileUrl = path ? (
    pr.provider === "gitlab" ? `https://${pr.full_name}/-/blob/${f.head_sha}/${path}${f.line ? `#L${f.line}` : ""}` :
      pr.provider === "bitbucket" ? `https://${pr.full_name}/src/${f.head_sha}/${path}${f.line ? `#lines-${f.line}` : ""}` :
        `https://github.com/${pr.full_name}/blob/${f.head_sha}/${path}${f.line ? `#L${f.line}` : ""}`
  ) : null;

  return (
    <Card className={cx("overflow-hidden", f.status === "outdated" && "opacity-70", isNew && "border-accent/50 ring-1 ring-accent/20")}>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2 px-5 pt-4">
        <SeverityBadge severity={f.severity} />
        {isNew && <Badge className="bg-accent text-white">New</Badge>}
        <h3 className="prose-comment min-w-0 flex-1 text-[15px] leading-snug font-medium"><InlineCode text={f.title} /></h3>
        {f.category && <Badge className="bg-subtle text-muted">{f.category}</Badge>}
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 px-5 text-xs text-muted">
        {location && fileUrl && (
          <a href={fileUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono hover:text-accent">
            <FileCode className="size-3.5" />
            {location}
          </a>
        )}
        <span
          className="inline-flex items-center gap-1"
          title={f.in_diff ? "Posted on the line in the PR's Files changed view" : "This line isn't in the diff, so it's posted as a PR comment that links to the line"}
        >
          <MessageSquare className="size-3.5" />
          {pr.provider && pr.provider !== "github" ? (f.in_diff ? "Changed line" : "Review finding") :
            f.in_diff ? "Inline comment" : "General PR comment"}
        </span>
      </div>

      <div className="px-5 py-4">
        {editing ? (
          <div>
            <textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={Math.min(18, Math.max(6, text.split("\n").length + 1))}
              className="w-full resize-y rounded-lg border border-border bg-bg p-3 font-mono text-[13px] leading-relaxed outline-none focus:border-accent focus:ring-3 focus:ring-accent/15"
            />
            <p className="mt-1 text-xs text-muted">GitHub Markdown. This exact text is posted under your name.</p>
          </div>
        ) : (
          <div className="prose-comment text-sm leading-relaxed">
            <Markdown remarkPlugins={[remarkGfm]}>{f.status === "posted" && f.posted_body ? stripHeading(f.posted_body) : f.body}</Markdown>
            {f.status !== "posted" && f.suggestion && (
              <div className="mt-3">
                <div className="mb-1 text-xs font-medium text-muted">Suggested replacement{f.line ? ` for line ${f.line}` : ""}</div>
                <pre className="!m-0">
                  <code>{f.suggestion}</code>
                </pre>
              </div>
            )}
          </div>
        )}
        {f.error && f.status === "pending" && <p className="mt-3 text-[13px] text-high">Last attempt failed: {f.error}</p>}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-subtle/50 px-5 py-2.5">
        <FindingMeta f={f} />
        <div className="flex gap-2">
          {f.status === "pending" &&
            canTriage &&
            (editing ? (
              <>
                <Button size="sm" variant="ghost" onClick={() => { setEditing(false); setText(f.draft_comment ?? ""); }}>
                  Cancel
                </Button>
                <Button size="sm" variant="success" icon={<Check className="size-4" />} loading={busy === "accept"} disabled={!text.trim()} onClick={() => act("accept", { body: text })}>
                  Post edited comment
                </Button>
              </>
            ) : (
              <>
                {canTriage && (
                  <select aria-label="Feedback reason" className="h-8 rounded-md border border-border bg-panel px-2 text-[13px]"
                    value={reason} disabled={!!busy} onChange={(event) => setReason(event.target.value)}>
                    <option value="">Reason (optional)</option>
                    <option value="incorrect">Incorrect finding</option>
                    <option value="duplicate">Duplicate</option>
                    <option value="out_of_scope">Out of scope</option>
                    <option value="low_value">Low value</option>
                  </select>
                )}
                <Button size="sm" variant="ghost" icon={<X className="size-4" />} loading={busy === "decline"} disabled={!!busy} onClick={() => act("decline")}>
                  Decline
                </Button>
                {canTriage && (
                  <Button size="sm" variant="ghost" loading={busy === "dismiss"} disabled={!!busy} onClick={() => act("dismiss")}>
                    Dismiss
                  </Button>
                )}
                {canPost && (
                  <>
                    <Button size="sm" icon={<Pencil className="size-3.5" />} disabled={!!busy} onClick={() => { setText(f.draft_comment ?? ""); setEditing(true); }}>
                      Edit
                    </Button>
                    <Button size="sm" variant="success" icon={<Check className="size-4" />} loading={busy === "accept"} disabled={!!busy} onClick={() => act("accept")}>
                      Accept &amp; post
                    </Button>
                  </>
                )}
              </>
            ))}
          {f.status === "posted" && f.comment_url && (
            <a href={f.comment_url} target="_blank" rel="noreferrer">
              <Button size="sm" icon={<ExternalLink className="size-3.5" />}>View on GitHub</Button>
            </a>
          )}
          {f.status === "declined" && canTriage && (
            <Button size="sm" variant="ghost" icon={<Undo2 className="size-3.5" />} loading={busy === "restore"} onClick={() => act("restore")}>
              Restore
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}

function FindingMeta({ f }: { f: Finding }) {
  const text = {
    pending: `Found ${timeAgo(f.created_at)} at ${shortSha(f.head_sha)}`,
    posted: `Posted ${timeAgo(f.decided_at)}${f.decided_by ? ` by ${f.decided_by}` : ""}${f.posted_as ? ` as ${f.posted_as}` : ""}`,
    declined: `${f.feedback_decision === "dismissed" ? "Dismissed" : "Declined"} ${timeAgo(f.decided_at)}${f.decided_by ? ` by ${f.decided_by}` : ""}`,
    outdated: `Observed at ${shortSha(f.head_sha)}`,
  }[f.status];
  const lifecycle = { new: "New in this review", persistent: "Also found in the previous review",
    resolved: "No longer reported" };
  return <span className="text-xs text-muted">{text}{f.lifecycle && ` · ${lifecycle[f.lifecycle]}`}</span>;
}

/** The posted comment starts with a bold "[Severity] title" line that the card already shows. */
function stripHeading(body: string) {
  return body.replace(/^(\[`[^\]]*`\]\([^)]*\)\n\n)?\*\*\[(High|Medium|Low)\][^\n]*\*\*\n\n/, "$1");
}

function ReviewHistory({ reviews }: { reviews: Review[] }) {
  return (
    <details className="group mt-8">
      <summary className="cursor-pointer text-sm text-muted select-none hover:text-fg">Review runs ({reviews.length})</summary>
      <Card className="mt-3">
        <ul className="divide-y divide-border text-sm">
          {reviews.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-2.5">
              <span className={cx("font-medium", r.status === "failed" ? "text-high" : r.status === "running" ? "text-accent" : "text-ok")}>{r.status}</span>
              <code className="font-mono text-xs text-muted">{shortSha(r.head_sha)}</code>
              <span className="text-muted">{timeAgo(r.started_at)}</span>
              <span className="text-muted">{formatDuration(r.duration_ms)}</span>
              <span className="text-muted">{formatCost(r.cost_usd)}</span>
              {r.claude_auth === "api_key" && <Badge className="bg-medium-soft text-medium">API key</Badge>}
              {r.finding_count != null && <span className="text-muted">{r.finding_count} new findings</span>}
              {r.error && <span className="w-full truncate text-xs text-high">{r.error}</span>}
            </li>
          ))}
        </ul>
      </Card>
    </details>
  );
}

/** Renders `code` spans in short one-line text such as titles and summaries. */
function InlineCode({ text }: { text: string }) {
  return (
    <>
      {text.split(/(`[^`]+`)/).map((part, i) =>
        part.startsWith("`") && part.endsWith("`") && part.length > 2 ? <code key={i}>{part.slice(1, -1)}</code> : part,
      )}
    </>
  );
}

/** Tells you what happened on GitHub that might change whether to post: merged, closed, approved. */
function GitHubStatus({ pr, pending }: { pr: PullRequest; pending: number }) {
  const notes: { tone: string; text: React.ReactNode }[] = [];
  if (pr.merged) {
    notes.push({
      tone: "border-merged/30 bg-merged-soft text-merged",
      text: <>Merged{pr.merged_by ? ` by ${pr.merged_by}` : ""} {timeAgo(pr.merged_at)}.{pending > 0 && " Comments you post now go on a merged pull request."}</>,
    });
  } else if (pr.state === "closed") {
    notes.push({
      tone: "border-border bg-subtle text-muted",
      text: <>Closed without merging {timeAgo(pr.closed_at)}.{pending > 0 && " Comments you post now go on a closed pull request."}</>,
    });
  }
  if (pr.changes_requested_by.length) {
    notes.push({ tone: "border-high/30 bg-high-soft text-high", text: <>Changes requested by {pr.changes_requested_by.join(", ")}.</> });
  }
  if (pr.approved_by.length && !pr.merged) {
    notes.push({
      tone: "border-ok/30 bg-ok-soft text-ok",
      text: (
        <>
          Approved by {pr.approved_by.join(", ")}.{pending > 0 && ` You still have ${pending} finding${pending === 1 ? "" : "s"} waiting, so post anything important before it's merged.`}
        </>
      ),
    });
  }
  if (!notes.length) return null;
  return (
    <div className="mb-4 space-y-2">
      {notes.map((n, i) => (
        <div key={i} className={cx("rounded-lg border px-4 py-2.5 text-sm", n.tone)}>
          {n.text}
        </div>
      ))}
    </div>
  );
}

function ActivitySection({ activity, newIds, url }: { activity: Activity[]; newIds: Set<number>; url: string }) {
  const [showAll, setShowAll] = useState(false);
  const others = activity.filter((a) => !a.is_mine).length;
  const visible = showAll ? activity : activity.slice(0, 15);
  return (
    <Card className="mt-8">
      <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
        <div>
          <h2 className="text-sm font-semibold tracking-tight">Activity on GitHub</h2>
          <p className="mt-0.5 text-[13px] text-muted">
            {activity.length === 0
              ? "No reviews or comments yet."
              : `${others} from others${newIds.size ? `, ${newIds.size} new since you last looked` : ""}. Checked each time the service polls GitHub.`}
          </p>
        </div>
        <a href={url} target="_blank" rel="noreferrer">
          <Button size="sm" icon={<ExternalLink className="size-3.5" />}>Conversation</Button>
        </a>
      </div>
      {activity.length > 0 && (
        <ul className="divide-y divide-border">
          {visible.map((a) => (
            <ActivityItem key={a.id} a={a} highlight={newIds.has(a.id)} />
          ))}
        </ul>
      )}
      {activity.length > visible.length && (
        <div className="border-t border-border px-5 py-2.5">
          <Button size="sm" variant="ghost" onClick={() => setShowAll(true)}>
            Show all {activity.length}
          </Button>
        </div>
      )}
    </Card>
  );
}
