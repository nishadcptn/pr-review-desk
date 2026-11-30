import { Link } from "react-router-dom";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { CircleCheck, CircleX, CornerDownRight, ExternalLink, GitMerge, MessageSquare, MessageSquareReply } from "lucide-react";
import type { Activity, PullRequest } from "../api";
import { timeAgo } from "../format";
import { Badge, cx } from "./ui";

type PrState = Pick<PullRequest, "state" | "merged" | "review_decision" | "approved_by" | "changes_requested_by" | "new_activity">;

/** What other people have done on the PR: merged, approved, changes requested, new comments. */
export function PrStateChips({ pr, showNew = true }: { pr: PrState; showNew?: boolean }) {
  const chips = [];
  if (pr.merged) {
    chips.push(
      <Badge key="merged" className="bg-merged-soft text-merged">
        <GitMerge className="size-3" /> Merged
      </Badge>,
    );
  } else if (pr.state === "closed") {
    chips.push(<Badge key="closed" className="bg-subtle text-muted">Closed</Badge>);
  }
  if (pr.changes_requested_by.length) {
    chips.push(
      <Badge key="changes" className="bg-high-soft text-high">
        <span title={`Changes requested by ${pr.changes_requested_by.join(", ")}`} className="inline-flex items-center gap-1">
          <CircleX className="size-3" /> Changes requested
        </span>
      </Badge>,
    );
  }
  if (pr.approved_by.length && !pr.merged) {
    chips.push(
      <Badge key="approved" className="bg-ok-soft text-ok">
        <span title={`Approved by ${pr.approved_by.join(", ")}`} className="inline-flex items-center gap-1">
          <CircleCheck className="size-3" /> Approved{pr.approved_by.length > 1 ? ` ×${pr.approved_by.length}` : ""}
        </span>
      </Badge>,
    );
  }
  if (showNew && pr.new_activity > 0) {
    chips.push(
      <Badge key="new" className="bg-accent text-white">
        <MessageSquare className="size-3" /> {pr.new_activity} new
      </Badge>,
    );
  }
  return chips.length ? <div className="flex flex-wrap items-center gap-1">{chips}</div> : null;
}

const REVIEW_VERB: Record<string, { text: string; className: string; icon: typeof CircleCheck }> = {
  APPROVED: { text: "approved", className: "text-ok", icon: CircleCheck },
  CHANGES_REQUESTED: { text: "requested changes", className: "text-high", icon: CircleX },
  DISMISSED: { text: "left a review (dismissed)", className: "text-muted", icon: MessageSquare },
  COMMENTED: { text: "reviewed", className: "text-muted", icon: MessageSquare },
};

function describe(a: Activity) {
  if (a.kind === "review") return REVIEW_VERB[a.state ?? "COMMENTED"] ?? REVIEW_VERB.COMMENTED;
  if (a.reply_to_mine) return { text: "replied to your comment", className: "text-accent", icon: MessageSquareReply };
  if (a.kind === "review_comment") return { text: "commented on", className: "text-muted", icon: CornerDownRight };
  return { text: "commented", className: "text-muted", icon: MessageSquare };
}

export function ActivityItem({
  a,
  highlight,
  pr,
}: {
  a: Activity;
  highlight: boolean;
  pr?: { id: number; number: number; title: string; full_name: string };
}) {
  const verb = describe(a);
  const Icon = verb.icon;
  const mine = !!a.is_mine;
  return (
    <li className={cx("relative flex gap-3 px-5 py-3.5", highlight && "bg-accent-soft/50")}>
      {highlight && <span className="absolute top-0 bottom-0 left-0 w-0.5 bg-accent" />}
      <img src={`https://github.com/${a.author}.png?size=64`} alt="" className="size-7 shrink-0 rounded-full bg-subtle" loading="lazy" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-sm">
          <span className="font-medium">{mine ? "You" : a.author}</span>
          {a.is_bot ? <Badge className="bg-subtle px-1 py-0 text-[10px] text-muted">bot</Badge> : null}
          <span className={cx("inline-flex items-center gap-1", verb.className)}>
            <Icon className="size-3.5" />
            {verb.text}
          </span>
          {a.kind === "review_comment" && a.path && (
            <code className="truncate font-mono text-xs text-muted">
              {a.path}
              {a.line ? `:${a.line}` : ""}
            </code>
          )}
          {a.thread_resolved ? <Badge className="bg-subtle px-1 py-0 text-[10px] text-muted">resolved</Badge> : null}
          <span className="text-xs text-muted">· {timeAgo(a.created_at)}</span>
          {highlight && <Badge className="bg-accent px-1.5 py-0 text-[10px] text-white">New</Badge>}
        </div>
        {pr && (
          <Link to={`/pulls/${pr.id}`} className="mt-0.5 block truncate text-xs text-muted hover:text-accent">
            {pr.full_name.split("/")[1]} #{pr.number} · {pr.title}
          </Link>
        )}
        {a.body.trim() && (
          <div className="prose-comment mt-1.5 line-clamp-4 text-sm leading-relaxed text-fg/90">
            <Markdown remarkPlugins={[remarkGfm]}>{a.body}</Markdown>
          </div>
        )}
      </div>
      {a.url && (
        <a href={a.url} target="_blank" rel="noreferrer" className="mt-0.5 shrink-0 text-muted hover:text-fg" aria-label="Open on GitHub">
          <ExternalLink className="size-3.5" />
        </a>
      )}
    </li>
  );
}
