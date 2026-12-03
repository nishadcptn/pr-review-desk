import { ReviewDraft } from "../components/ReviewDraft";
import { ReviewRulesEditor } from "../components/ReviewRulesEditor";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { CircleAlert, ExternalLink, FolderGit2, Plus, Trash2 } from "lucide-react";
import { api, useApi, withProject, type Repo } from "../api";
import { Button, Card, EmptyState, ErrorBanner, Field, LoadingBlock, Modal, PageHeader, Toggle, inputClass, useToast } from "../components/ui";
import { timeAgo } from "../format";
import { useSession } from "../session";

export default function Repositories() {
  const { me, projectId, can } = useSession();
  const { data: repos, error, reload } = useApi<Repo[]>(withProject("/repos", projectId), 8000, true);
  const [adding, setAdding] = useState(false);
  const [editingRules, setEditingRules] = useState<Repo | null>(null);
  const toast = useToast();
  const manageable = me.projects.filter((p) => p.permissions.includes("manage"));
  const showProject = projectId == null && me.projects.length > 1;

  const move = async (repo: Repo, toProject: number) => {
    try {
      await api(`/repos/${repo.id}`, { method: "PATCH", body: { project_id: toProject } });
      toast("success", `Moved ${repo.full_name}`);
      reload();
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };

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
        description={`Repositories checked for new pull requests. Access uses the configured source-control credentials.`}
        actions={
          manageable.length > 0 && (
            <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setAdding(true)}>
              Add repository
            </Button>
          )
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
                <tr className="border-b border-border bg-subtle/60 text-left text-[13px] text-muted">
                  <th className="px-5 py-3 font-medium">Repository</th>
                  {showProject && <th className="px-3 py-3 font-medium">Project</th>}
                  <th className="px-3 py-3 text-right font-medium">Open PRs</th>
                  <th className="px-3 py-3 text-right font-medium">Pending</th>
                  <th className="px-3 py-3 text-right font-medium">Posted</th>
                  <th className="px-3 py-3 font-medium">Last checked</th>
                  <th className="px-3 py-3 font-medium">Watching</th>
                  <th className="px-5 py-3" />
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {repos.map((repo) => {
                  const canManage = can("manage", repo.project_id);
                  return (
                  <tr key={repo.id} className="hover:bg-subtle/60">
                    <td className="px-5 py-3.5">
                      <div className="flex items-center gap-2">
                        <Link to={`/pulls?repo=${repo.id}`} className="font-medium hover:text-accent">
                          {repo.full_name}
                        </Link>
                        <a href={repo.provider && repo.provider !== "github" ? `https://${repo.full_name}` : `https://github.com/${repo.full_name}`} target="_blank" rel="noreferrer" className="text-muted hover:text-fg" aria-label="Open repository">
                          <ExternalLink className="size-3.5" />
                        </a>
                      </div>
                      <ReviewDraft release endpoint={`/repos/${repo.id}/release-notes`} />
                      {repo.last_error && (
                        <div className="mt-1 flex items-start gap-1 text-xs text-high">
                          <CircleAlert className="mt-px size-3.5 shrink-0" />
                          <span className="line-clamp-2">{repo.last_error}</span>
                        </div>
                      )}
                    </td>
                    {showProject && (
                      <td className="px-3 py-3.5">
                        {canManage && manageable.length > 1 ? (
                          <select
                            className="h-8 rounded-md border border-border bg-panel px-2 text-[13px]"
                            value={repo.project_id}
                            onChange={(e) => move(repo, Number(e.target.value))}
                            aria-label={`Project of ${repo.full_name}`}
                          >
                            {manageable.map((p) => (
                              <option key={p.id} value={p.id}>
                                {p.name}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <span className="text-muted">{repo.project_name}</span>
                        )}
                      </td>
                    )}
                    <td className="px-3 py-3.5 text-right tabular-nums">{repo.open_prs}</td>
                    <td className="px-3 py-3.5 text-right tabular-nums">
                      {repo.pending_findings ? <span className="font-semibold text-accent">{repo.pending_findings}</span> : <span className="text-muted">0</span>}
                    </td>
                    <td className="px-3 py-3.5 text-right tabular-nums text-muted">{repo.posted_findings}</td>
                    <td className="px-3 py-3.5 whitespace-nowrap text-muted">{timeAgo(repo.last_polled_at)}</td>
                    <td className="px-3 py-3.5">
                      <Toggle checked={!!repo.enabled} disabled={!canManage} onChange={(v) => setEnabled(repo, v)} label={`Watch ${repo.full_name}`} />
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      {canManage && (
                        <div className="flex justify-end gap-1">
                          <Button size="sm" onClick={() => setEditingRules(repo)}>Review rules</Button>
                          <Button variant="ghost" size="sm" onClick={() => remove(repo)} aria-label={`Remove ${repo.full_name}`}>
                            <Trash2 className="size-4" />
                          </Button>
                        </div>
                      )}
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {editingRules && (
        <Modal open onClose={() => setEditingRules(null)} title={`Review rules for ${editingRules.full_name}`}>
          <ReviewRulesEditor endpoint={`/repos/${editingRules.id}`} initial={editingRules.review_rules}
            onSaved={() => { setEditingRules(null); reload(); toast("success", "Review rules saved"); }} />
        </Modal>
      )}
      <AddRepoModal
        open={adding}
        onClose={() => setAdding(false)}
        onAdded={reload}
        projects={manageable}
        defaultProject={projectId != null && manageable.some((p) => p.id === projectId) ? projectId : manageable[0]?.id}
      />
    </>
  );
}

function AddRepoModal({
  open, onClose, onAdded, projects, defaultProject,
}: { open: boolean; onClose: () => void; onAdded: () => void; projects: { id: number; name: string }[]; defaultProject?: number }) {
  const [repo, setRepo] = useState("");
  const [project, setProject] = useState<number | undefined>(defaultProject);
  const [reviewExisting, setReviewExisting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const added = await api<Repo>("/repos", { method: "POST", body: { repo, project_id: project ?? defaultProject, review_existing: reviewExisting } });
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
        <Field label="Repository" hint="owner/repo or a GitHub, GitLab, or Bitbucket Cloud URL">
          <input autoFocus className={inputClass} placeholder="octocat/hello-world" value={repo} onChange={(e) => setRepo(e.target.value)} />
        </Field>
        {projects.length > 1 && (
          <Field label="Project">
            <select className={inputClass} value={project ?? defaultProject} onChange={(e) => setProject(Number(e.target.value))}>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </Field>
        )}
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
