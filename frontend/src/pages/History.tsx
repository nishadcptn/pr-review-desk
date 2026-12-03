import { useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, History as HistoryIcon } from "lucide-react";
import { useApi, withProject, type HistoryItem, type Repo } from "../api";
import { Badge, Button, Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, SeverityBadge, inputClass } from "../components/ui";
import { timeAgo } from "../format";
import { useSession } from "../session";

interface HistoricalCandidate {
  id: number;
  number: number;
  title: string;
  merged_at: string | null;
  head_sha: string;
  paths: string[];
}

function HistoricalInvestigation({ projectId }: { projectId: number | null }) {
  const { data: repos } = useApi<Repo[]>(withProject("/repos", projectId), 0);
  const [repo, setRepo] = useState("");
  const [paths, setPaths] = useState("");
  const [before, setBefore] = useState("");
  const [query, setQuery] = useState<string | null>(null);
  const { data, error } = useApi<HistoricalCandidate[]>(query, 0);
  const files = paths.split("\n").map((path) => path.trim()).filter(Boolean);
  return (
    <details className="mb-4 rounded-lg border border-border bg-panel p-4 text-sm">
      <summary className="cursor-pointer font-medium">Investigate a regression</summary>
      <p className="mt-2 text-muted">Find merged PRs that touched the affected files. A path match identifies a candidate for investigation. Results cover reviewed commits recorded by PR Review Desk.</p>
      <form className="mt-3 space-y-2" onSubmit={(event) => {
        event.preventDefault();
        if (!repo || !files.length || files.length > 5) return;
        const params = new URLSearchParams();
        files.forEach((path) => params.append("paths", path));
        if (before) params.set("before", before);
        setQuery(`/repos/${repo}/historical-candidates?${params}`);
      }}>
        <div className="flex flex-wrap gap-2">
          <label>
            Repository
            <select className={inputClass} value={repo} onChange={(event) => { setRepo(event.target.value); setQuery(null); }}>
              <option value="">Choose a repository</option>
              {repos?.map((item) => <option key={item.id} value={item.id}>{item.full_name}</option>)}
            </select>
          </label>
          <label>
            Regression observed by
            <input className={inputClass} type="date" value={before} onChange={(event) => setBefore(event.target.value)} />
          </label>
        </div>
        <label className="block">
          Affected files, one per line (up to five)
          <textarea className={inputClass} rows={3} maxLength={2560} value={paths} onChange={(event) => setPaths(event.target.value)} />
        </label>
        <Button type="submit" size="sm" disabled={!repo || !files.length || files.length > 5 || files.some((file) => file.length > 512)}>
          Find candidate PRs
        </Button>
      </form>
      {error && <ErrorBanner>{error}</ErrorBanner>}
      {query && !data && !error && <LoadingBlock />}
      {data?.length === 0 && <p className="mt-2 text-muted">No indexed merged PRs matched these paths.</p>}
      {!!data?.length && <ul className="mt-3 space-y-2">
        {data.map((candidate) => (
          <li key={candidate.id} className="break-words">
            <Link className="font-medium hover:text-accent" to={`/pulls/${candidate.id}`}>#{candidate.number} {candidate.title}</Link>
            <p className="text-xs text-muted">Reviewed commit {candidate.head_sha.slice(0, 8)} · {candidate.merged_at ? `merged ${timeAgo(candidate.merged_at)}` : "merge date unavailable"}</p>
            <ul className="text-xs text-muted">{candidate.paths.map((path) => <li key={path}><code>{path}</code></li>)}</ul>
          </li>
        ))}
      </ul>}
    </details>
  );
}

export default function History() {
  const { me, projectId } = useSession();
  const { data, error } = useApi<HistoryItem[]>(withProject("/history", projectId), 15000, true);

  return (
    <>
      <PageHeader title="History" description={`Every finding ${me.auth_enabled ? "that was" : "you"} accepted or declined.`} />
      <HistoricalInvestigation key={projectId ?? "all"} projectId={projectId} />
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
                <tr className="border-b border-border bg-subtle/60 text-left text-[13px] text-muted">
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
