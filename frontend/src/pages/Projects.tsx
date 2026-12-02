import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Boxes, ChevronRight, Pause, Plus } from "lucide-react";
import { api, useApi, type Project } from "../api";
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, LoadingBlock, Modal, PageHeader, inputClass, useToast } from "../components/ui";
import { useSession } from "../session";

export const ROLE_LABEL: Record<string, string> = {
  viewer: "Viewer",
  reviewer: "Reviewer",
  approver: "Approver",
  admin: "Admin",
};

export default function Projects() {
  const { me } = useSession();
  const { data: projects, error } = useApi<Project[]>("/projects", 0);
  const [creating, setCreating] = useState(false);
  const canCreate = !me.auth_enabled || me.user.is_admin;

  return (
    <>
      <PageHeader
        title="Projects"
        description="Each project groups repositories, with its own dashboard, settings and members."
        actions={
          canCreate && (
            <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setCreating(true)}>
              New project
            </Button>
          )
        }
      />
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <Card>
        {!projects ? (
          <LoadingBlock />
        ) : projects.length === 0 ? (
          <EmptyState icon={<Boxes className="size-5" />} title="No projects">
            {canCreate ? "Create a project, then add repositories to it." : "Ask an administrator to add you to a project."}
          </EmptyState>
        ) : (
          <ul className="divide-y divide-border">
            {projects.map((p) => (
              <li key={p.id}>
                <Link to={`/projects/${p.id}`} className="flex items-center gap-4 px-5 py-4 transition hover:bg-subtle">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{p.name}</span>
                      {me.auth_enabled && p.role && <Badge className="bg-subtle text-muted">{ROLE_LABEL[p.role]}</Badge>}
                      {!!p.paused && (
                        <Badge className="bg-medium-soft text-medium">
                          <Pause className="size-3" /> Paused
                        </Badge>
                      )}
                      {!p.auto_review && !p.paused && <Badge className="bg-subtle text-muted">Manual reviews</Badge>}
                      {me.auth_enabled && !p.roles_enabled && <Badge className="bg-subtle text-muted">Roles off</Badge>}
                    </div>
                    {p.description && <p className="mt-0.5 truncate text-sm text-muted">{p.description}</p>}
                    <p className="mt-1 text-xs text-muted">
                      {p.repos} {p.repos === 1 ? "repository" : "repositories"} · {p.open_prs} open PRs · {p.pending} findings waiting
                      {me.auth_enabled && ` · ${p.members} ${p.members === 1 ? "member" : "members"}`}
                    </p>
                  </div>
                  <ChevronRight className="size-4 shrink-0 text-muted" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <NewProjectModal open={creating} onClose={() => setCreating(false)} />
    </>
  );
}

function NewProjectModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { reload } = useSession();
  const navigate = useNavigate();
  const toast = useToast();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const project = await api<Project>("/projects", { method: "POST", body: { name, description } });
      toast("success", `Created ${project.name}`);
      await reload();
      navigate(`/projects/${project.id}`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="New project">
      <form onSubmit={submit} className="space-y-4">
        {error && <ErrorBanner>{error}</ErrorBanner>}
        <Field label="Name">
          <input autoFocus className={inputClass} placeholder="e.g. Telehealth" value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Description" hint="Optional">
          <input className={inputClass} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <div className="flex justify-end gap-2 pt-1">
          <Button type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={saving} disabled={!name.trim()}>
            Create project
          </Button>
        </div>
      </form>
    </Modal>
  );
}
