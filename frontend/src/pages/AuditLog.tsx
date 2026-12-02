import { useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, ScrollText } from "lucide-react";
import { api, useApi, withProject, type AuditEntry } from "../api";
import { Button, Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader } from "../components/ui";
import { timeAgo } from "../format";
import { useSession } from "../session";

const ACTIONS: Record<string, string> = {
  login: "signed in",
  "github.connect": "connected GitHub",
  "github.disconnect": "disconnected GitHub",
  "finding.post": "posted a comment",
  "finding.decline": "declined a finding",
  "finding.restore": "restored a finding",
  "pr.approve": "approved a pull request",
  "pr.review": "requested a review",
  "repo.add": "added a repository",
  "repo.remove": "removed a repository",
  "repo.move": "moved a repository",
  "repo.pause": "stopped watching a repository",
  "repo.enable": "started watching a repository",
  "project.create": "created a project",
  "project.update": "changed project settings",
  "project.delete": "deleted a project",
  "member.set": "set a member's role",
  "member.remove": "removed a member",
  "user.add": "added a user",
  "user.update": "changed a user",
  "user.remove": "removed a user",
  "settings.update": "changed global settings",
};

export default function AuditLog() {
  const { projectId } = useSession();
  const { data, error } = useApi<AuditEntry[]>(withProject("/audit", projectId), 10000, true);
  const [older, setOlder] = useState<AuditEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const rows = [...(data ?? []), ...older.filter((o) => !data?.some((d) => d.id === o.id))];

  const loadMore = async () => {
    const last = rows[rows.length - 1];
    if (!last) return;
    setLoading(true);
    try {
      setOlder([...older, ...(await api<AuditEntry[]>(withProject(`/audit?before=${last.id}`, projectId)))]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <PageHeader title="Audit log" description="Who did what: sign-ins, comments, approvals, declines and changes to projects and users." />
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <Card>
        {!data ? (
          <LoadingBlock />
        ) : rows.length === 0 ? (
          <EmptyState icon={<ScrollText className="size-5" />} title="Nothing recorded yet" />
        ) : (
          <ul className="divide-y divide-border">
            {rows.map((e) => (
              <li key={e.id} className="flex items-start gap-3 px-5 py-3 text-sm">
                <div className="min-w-0 flex-1">
                  <span className="font-medium">{e.actor}</span> {ACTIONS[e.action] ?? e.action}
                  {e.pr_id && e.full_name && (
                    <>
                      {" on "}
                      <Link to={`/pulls/${e.pr_id}`} className="text-accent hover:underline">
                        {e.full_name.split("/")[1]}#{e.pr_number}
                      </Link>
                    </>
                  )}
                  {e.project_name && <span className="text-muted"> · {e.project_name}</span>}
                  <Detail e={e} />
                </div>
                <span className="shrink-0 text-xs whitespace-nowrap text-muted" title={e.at}>
                  {timeAgo(e.at)}
                </span>
                {typeof e.detail?.url === "string" && (
                  <a href={e.detail.url} target="_blank" rel="noreferrer" className="mt-0.5 shrink-0 text-muted hover:text-fg" aria-label="Open on GitHub">
                    <ExternalLink className="size-3.5" />
                  </a>
                )}
              </li>
            ))}
          </ul>
        )}
        {data && data.length >= 200 && (
          <div className="border-t border-border px-5 py-2.5">
            <Button size="sm" variant="ghost" loading={loading} onClick={loadMore}>
              Show older
            </Button>
          </div>
        )}
      </Card>
    </>
  );
}

function Detail({ e }: { e: AuditEntry }) {
  const d = e.detail;
  if (!d) return null;
  const parts: string[] = [];
  if (typeof d.posted_as === "string") parts.push(`as ${d.posted_as}`);
  if (typeof d.repo === "string") parts.push(d.repo);
  if (typeof d.role === "string") parts.push(`role: ${d.role}`);
  if (typeof d.email === "string") parts.push(d.email);
  if (typeof d.provider === "string") parts.push(`with ${d.provider}`);
  if (e.action === "project.update" || e.action === "settings.update" || e.action === "user.update") {
    parts.push(Object.entries(d).filter(([k]) => k !== "user_id" && k !== "email").map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(", "));
  }
  return parts.length ? <div className="mt-0.5 truncate text-xs text-muted">{parts.join(" · ")}</div> : null;
}
