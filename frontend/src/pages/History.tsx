import { Link } from "react-router-dom";
import { ExternalLink, History as HistoryIcon } from "lucide-react";
import { useApi, withProject, type HistoryItem } from "../api";
import { Badge, Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, SeverityBadge } from "../components/ui";
import { timeAgo } from "../format";
import { useSession } from "../session";

export default function History() {
  const { me, projectId } = useSession();
  const { data, error } = useApi<HistoryItem[]>(withProject("/history", projectId), 15000, true);

  return (
    <>
      <PageHeader title="History" description={`Every finding ${me.auth_enabled ? "that was" : "you"} accepted or declined.`} />
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <Card>
        {!data ? (
          <LoadingBlock />
        ) : data.length === 0 ? (
          <EmptyState icon={<HistoryIcon className="size-5" />} title="No decisions yet">
            Findings you accept or decline appear here.
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs tracking-wide text-muted uppercase">
                  <th className="px-5 py-3 font-medium">Decision</th>
                  <th className="px-3 py-3 font-medium">Finding</th>
                  <th className="px-3 py-3 font-medium">Pull request</th>
                  {me.auth_enabled && <th className="px-3 py-3 font-medium">By</th>}
                  <th className="px-3 py-3 font-medium">When</th>
                  <th className="px-5 py-3" />
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data.map((h) => (
                  <tr key={h.id} className="hover:bg-subtle/60">
                    <td className="px-5 py-3">
                      {h.status === "posted" ? <Badge className="bg-ok-soft text-ok">Posted</Badge> : <Badge className="bg-subtle text-muted">Declined</Badge>}
                    </td>
                    <td className="max-w-md px-3 py-3">
                      <div className="flex items-center gap-2">
                        <SeverityBadge severity={h.severity} />
                        <span className="truncate">{h.title.replace(/`/g, "")}</span>
                      </div>
                      {h.path && (
                        <div className="mt-0.5 truncate font-mono text-xs text-muted">
                          {h.path}
                          {h.line ? `:${h.line}` : ""}
                        </div>
                      )}
                    </td>
                    <td className="max-w-xs px-3 py-3">
                      <Link to={`/pulls/${h.pr_id}`} className="block truncate hover:text-accent">
                        {h.pr_title}
                      </Link>
                      <div className="text-xs text-muted">
                        {h.full_name} #{h.number}
                      </div>
                    </td>
                    {me.auth_enabled && (
                      <td className="px-3 py-3 text-muted">
                        <div className="whitespace-nowrap">{h.decided_by ?? "—"}</div>
                        {h.posted_as && <div className="text-xs whitespace-nowrap">as {h.posted_as}</div>}
                      </td>
                    )}
                    <td className="px-3 py-3 whitespace-nowrap text-muted">{timeAgo(h.decided_at)}</td>
                    <td className="px-5 py-3 text-right">
                      {h.comment_url && (
                        <a href={h.comment_url} target="_blank" rel="noreferrer" className="inline-flex text-muted hover:text-fg" aria-label="View comment on GitHub">
                          <ExternalLink className="size-4" />
                        </a>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
