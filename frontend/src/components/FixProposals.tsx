import { useState } from "react";
import type { Finding, PullRequest } from "../api";
import { api, useApi } from "../api";
import { Button, Card, CardHeader, ErrorBanner } from "./ui";

interface Proposal {
  id: string;
  head_sha: string;
  patch: string;
  branch: string;
  applied_sha: string | null;
  rolled_back: number;
  follow_up_number?: number | null;
}

export function FixProposals({ pr, findings }: { pr: PullRequest; findings: Finding[] }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="mt-4">
      <Button aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide fix proposals" : "Fix proposals"}</Button>
      {open && <ProposalPanel pr={pr} findings={findings} />}
    </section>
  );
}

function ProposalPanel({ pr, findings }: { pr: PullRequest; findings: Finding[] }) {
  const endpoint = `/prs/${pr.id}/fix-proposals`;
  const { data, error, reload } = useApi<Proposal[]>(endpoint, 0);
  const [selected, setSelected] = useState<number[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const candidates = findings.filter((item) =>
    item.status === "pending" && item.head_sha === pr.head_sha && item.in_diff && item.suggestion &&
    item.suggestion.length <= 4000 && item.suggestion.split("\n").length <= 20 && !/\r/.test(item.suggestion));

  async function submit(path: string, body: object) {
    setBusy(true);
    setMessage("");
    try {
      await api(path, { method: "POST", body });
      setSelected([]);
      await reload();
    } catch (failure) {
      setMessage((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="mt-3 min-w-0">
      <CardHeader title="Fix proposals" description="Preview selected suggestions before creating a separate GitHub branch." />
      <div className="space-y-4 p-4">
        {(message || error) && <ErrorBanner>{message || error}</ErrorBanner>}
        {pr.state === "open" && candidates.length > 0 && (
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Suggestions for this commit</legend>
            {candidates.map((item) => (
              <label key={item.id} className="flex items-start gap-2 text-sm">
                <input type="checkbox" checked={selected.includes(item.id)} disabled={busy}
                  onChange={(event) => setSelected(event.target.checked ? [...selected, item.id] :
                    selected.filter((id) => id !== item.id))} />
                <span className="break-words">{item.path}:{item.line} · {item.title}</span>
              </label>
            ))}
            <Button disabled={!selected.length || selected.length > 15 || busy} onClick={() => submit(endpoint, { finding_ids: selected })}>
              Preview selected fixes
            </Button>
          </fieldset>
        )}
        {!candidates.length && !data?.length && <p className="text-sm text-muted">No compatible suggestions on this commit.</p>}
        {data?.map((proposal) => (
          <details key={proposal.id} className="rounded-lg border border-border bg-subtle p-3">
            <summary className="cursor-pointer break-all text-sm">{proposal.branch}{proposal.rolled_back ? " · Reverted" : proposal.applied_sha ? " · Applied" : " · Preview"}</summary>
            <pre tabIndex={0} aria-label="Proposed diff" className="mt-2 max-h-72 overflow-auto rounded border border-border bg-panel p-2 font-mono text-xs">
              {proposal.patch}
            </pre>
            <div className="mt-3 flex flex-wrap gap-2">
              {proposal.applied_sha ? (
                <>
                  <a className="text-sm text-accent hover:underline" href={`https://github.com/${pr.full_name}/tree/${proposal.branch}`}
                    target="_blank" rel="noreferrer">Open branch on GitHub</a>
                  {proposal.follow_up_number ? (
                    <a className="text-sm text-accent hover:underline"
                      href={`https://github.com/${pr.full_name}/pull/${proposal.follow_up_number}`}
                      target="_blank" rel="noreferrer">Open follow-up PR</a>
                  ) : !proposal.rolled_back && pr.state === "open" && proposal.head_sha === pr.head_sha && (
                    <Button size="sm" disabled={busy} onClick={() => {
                      if (window.confirm(`Open a draft follow-up PR targeting ${pr.head_ref}?`))
                        void submit(`${endpoint}/${proposal.id}/follow-up`, { confirmed: true });
                    }}>Approve and open follow-up PR</Button>
                  )}
                  {!proposal.rolled_back && <Button size="sm" disabled={busy} onClick={() => {
                    if (window.confirm("Revert this proposal on its separate GitHub branch?"))
                      void submit(`${endpoint}/${proposal.id}/rollback`, { confirmed: true });
                  }}>Revert proposal</Button>}
                </>
              ) : <Button size="sm" variant="primary" disabled={busy || proposal.head_sha !== pr.head_sha || pr.state !== "open"}
                onClick={() => {
                  if (window.confirm("Apply this reviewed diff to a new GitHub branch?"))
                    void submit(`${endpoint}/${proposal.id}/apply`, { confirmed: true });
                }}>Approve and create branch</Button>}
            </div>
          </details>
        ))}
      </div>
    </Card>
  );
}
