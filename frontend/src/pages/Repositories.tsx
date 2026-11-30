import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { CircleAlert, ExternalLink, FolderGit2, Plus, Trash2 } from "lucide-react";
import { api, useApi, type Repo } from "../api";
import { Button, Card, EmptyState, ErrorBanner, Field, LoadingBlock, Modal, PageHeader, Toggle, inputClass, useToast } from "../components/ui";
import { timeAgo } from "../format";

export default function Repositories() {
  const { data: repos, error, reload } = useApi<Repo[]>("/repos", 8000);
  const [adding, setAdding] = useState(false);
  const toast = useToast();

  const setEnabled = async (repo: Repo, enabled: boolean) => {
    try {
      await api(`/repos/${repo.id}`, { method: "PATCH", body: { enabled } });
      toast("success", `${enabled ? "Watching" : "Paused"} ${repo.full_name}`);
      reload();
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };

  const remove = async (repo: Repo) => {
    if (!confirm(`Stop watching ${repo.full_name}? Its pull requests and findings will be removed from this dashboard. Nothing changes on GitHub.`)) return;
    try {
      await api(`/repos/${repo.id}`, { method: "DELETE" });
      toast("success", `Removed ${repo.full_name}`);
      reload();
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };

  return (
    <>
      <PageHeader
        title="Repositories"
        description="Repositories checked for new pull requests. Nothing is installed in them; access uses your gh login."
        actions={
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setAdding(true)}>
            Add repository
          </Button>
        }
      />
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <Card>
        {!repos ? (
          <LoadingBlock />
        ) : repos.length === 0 ? (
          <EmptyState icon={<FolderGit2 className="size-5" />} title="No repositories yet">
            Add a repository you can access with your GitHub account to start reviewing its pull requests.
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs font-medium tracking-wide text-muted uppercase">
                  <th className="px-5 py-3 font-medium">Repository</th>
                  <th className="px-3 py-3 text-right font-medium">Open PRs</th>
                  <th className="px-3 py-3 text-right font-medium">Pending</th>
                  <th className="px-3 py-3 text-right font-medium">Posted</th>
                  <th className="px-3 py-3 font-medium">Last checked</th>
                  <th className="px-3 py-3 font-medium">Watching</th>
                  <th className="px-5 py-3" />
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {repos.map((repo) => (
                  <tr key={repo.id} className="hover:bg-subtle/60">
                    <td className="px-5 py-3.5">
                      <div className="flex items-center gap-2">
                        <Link to={`/pulls?repo=${repo.id}`} className="font-medium hover:text-accent">
                          {repo.full_name}
                        </Link>
                        <a href={`https://github.com/${repo.full_name}`} target="_blank" rel="noreferrer" className="text-muted hover:text-fg" aria-label="Open on GitHub">
                          <ExternalLink className="size-3.5" />
                        </a>
                      </div>
                      {repo.last_error && (
                        <div className="mt-1 flex items-start gap-1 text-xs text-high">
                          <CircleAlert className="mt-px size-3.5 shrink-0" />
                          <span className="line-clamp-2">{repo.last_error}</span>
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-3.5 text-right tabular-nums">{repo.open_prs}</td>
                    <td className="px-3 py-3.5 text-right tabular-nums">
                      {repo.pending_findings ? <span className="font-semibold text-accent">{repo.pending_findings}</span> : <span className="text-muted">0</span>}
                    </td>
                    <td className="px-3 py-3.5 text-right tabular-nums text-muted">{repo.posted_findings}</td>
                    <td className="px-3 py-3.5 whitespace-nowrap text-muted">{timeAgo(repo.last_polled_at)}</td>
                    <td className="px-3 py-3.5">
                      <Toggle checked={!!repo.enabled} onChange={(v) => setEnabled(repo, v)} label={`Watch ${repo.full_name}`} />
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <Button variant="ghost" size="sm" onClick={() => remove(repo)} aria-label={`Remove ${repo.full_name}`}>
                        <Trash2 className="size-4" />
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <AddRepoModal open={adding} onClose={() => setAdding(false)} onAdded={reload} />
    </>
  );
}

function AddRepoModal({ open, onClose, onAdded }: { open: boolean; onClose: () => void; onAdded: () => void }) {
  const [repo, setRepo] = useState("");
  const [reviewExisting, setReviewExisting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const added = await api<Repo>("/repos", { method: "POST", body: { repo, review_existing: reviewExisting } });
      toast("success", `Now watching ${added.full_name}`);
      setRepo("");
      setReviewExisting(false);
      onAdded();
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Add repository">
      <form onSubmit={submit} className="space-y-4">
        {error && <ErrorBanner>{error}</ErrorBanner>}
        <Field label="Repository" hint="owner/repo or a github.com URL">
          <input autoFocus className={inputClass} placeholder="octocat/hello-world" value={repo} onChange={(e) => setRepo(e.target.value)} />
        </Field>
        <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border p-3">
          <input type="checkbox" className="mt-0.5 size-4 accent-[var(--accent)]" checked={reviewExisting} onChange={(e) => setReviewExisting(e.target.checked)} />
          <span>
            <span className="block text-sm font-medium">Also review pull requests that are already open</span>
            <span className="block text-[13px] text-muted">
              Off by default: only PRs opened or updated from now on are reviewed. You can still start a review on any PR by hand.
            </span>
          </span>
        </label>
        <div className="flex justify-end gap-2 pt-1">
          <Button type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={saving} disabled={!repo.trim()}>
            Add repository
          </Button>
        </div>
      </form>
    </Modal>
  );
}
