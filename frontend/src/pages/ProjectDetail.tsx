import { ReviewRulesEditor } from "../components/ReviewRulesEditor";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, FolderGit2, Trash2, UserPlus, Users } from "lucide-react";
import { api, useApi, type Member, type Project, type Repo, type Role, type Settings, type UserRow } from "../api";
import { Button, Card, CardHeader, EmptyState, ErrorBanner, Field, LoadingBlock, PageHeader, Toggle, cx, inputClass, useToast } from "../components/ui";
import { useSession } from "../session";
import { ROLE_LABEL } from "./Projects";

const EFFORTS = ["", "low", "medium", "high", "xhigh", "max"];

export const ROLE_HELP: Record<Role, string> = {
  viewer: "See pull requests, findings and charts",
  reviewer: "Also decline findings and request reviews",
  approver: "Also post comments and approve PRs on GitHub",
  admin: "Also manage repositories, members and settings",
};

export default function ProjectDetail() {
  const { id } = useParams();
  const projectId = Number(id);
  const { me, reload: reloadSession } = useSession();
  const { data: projects, error, setData, reload } = useApi<Project[]>("/projects", 0);
  const { data: globals } = useApi<Settings>("/settings", 0);
  const project = projects?.find((p) => p.id === projectId);
  const toast = useToast();
  const navigate = useNavigate();

  if (error) return <ErrorBanner>{error}</ErrorBanner>;
  if (!projects) return <LoadingBlock />;
  if (!project) return <ErrorBanner>Project not found.</ErrorBanner>;

  const canManage = project.permissions.includes("manage");

  const update = async (changes: Partial<Record<keyof Project, unknown>>, message?: string) => {
    try {
      const saved = await api<Project>(`/projects/${project.id}`, { method: "PATCH", body: changes });
      setData(projects.map((p) => (p.id === saved.id ? saved : p)));
      if (message) toast("success", message);
      reloadSession();
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };

  const remove = async () => {
    if (!confirm(`Delete the ${project.name} project?`)) return;
    try {
      await api(`/projects/${project.id}`, { method: "DELETE" });
      toast("success", `Deleted ${project.name}`);
      await reloadSession();
      navigate("/projects");
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };

  return (
    <>
      <Link to="/projects" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4" /> Projects
      </Link>
      <PageHeader
        title={project.name}
        description={project.description || undefined}
        actions={
          (!me.auth_enabled || me.user.is_admin) && (
            <Button variant="danger" icon={<Trash2 className="size-4" />} onClick={remove} disabled={project.repos > 0} title={project.repos > 0 ? "Move or remove its repositories first" : undefined}>
              Delete
            </Button>
          )
        }
      />

      <div className="grid gap-6 lg:grid-cols-5">
        <div className={cx("space-y-6", me.auth_enabled ? "lg:col-span-3" : "lg:col-span-5")}>
          <Card>
            <CardHeader title="Settings" description={canManage ? undefined : "Only project admins can change these."} />
            <div className="divide-y divide-border">
              <SettingRow title="Paused" help="Stop checking this project's repositories and reviewing their pull requests. Nothing is deleted.">
                <Toggle checked={!!project.paused} disabled={!canManage} label="Paused" onChange={(v) => update({ paused: v }, v ? "Project paused" : "Project resumed")} />
              </SettingRow>
              <SettingRow title="Review automatically" help="When off, pull requests are only reviewed when someone clicks Review now.">
                <Toggle checked={!!project.auto_review} disabled={!canManage} label="Review automatically" onChange={(v) => update({ auto_review: v })} />
              </SettingRow>
              {me.auth_enabled && (
                <>
                  <SettingRow
                    title="Use roles"
                    help="When off, everyone who can sign in can see this project, post comments and approve PRs. Only administrators can turn this off."
                  >
                    <Toggle checked={!!project.roles_enabled} disabled={!canManage || (!!project.roles_enabled && !me.user.is_admin)} label="Use roles" onChange={(v) => update({ roles_enabled: v })} />
                  </SettingRow>
                  <SettingRow title="Approvals from people's own GitHub accounts" help="Approving a PR needs a connected GitHub account, so the approval counts as that person's. Comments can still be posted from the service's account.">
                    <Toggle checked={!!project.require_own_github} disabled={!canManage} label="Require own GitHub for approvals" onChange={(v) => update({ require_own_github: v })} />
                  </SettingRow>
                </>
              )}
              <ReviewOverrides project={project} globals={globals} disabled={!canManage} onSave={(c) => update(c, "Review settings saved")} />
              {canManage && project.review_rules && (
                <div className="border-t border-border px-5 py-4">
                  <ReviewRulesEditor key={project.id} endpoint={`/projects/${project.id}`} initial={project.review_rules}
                    onSaved={() => { reload(); toast("success", "Review rules saved"); }} />
                </div>
              )}
            </div>
          </Card>
          <ProjectRepos project={project} />
        </div>

        {me.auth_enabled && (
          <div className="lg:col-span-2">
            <MembersCard project={project} canManage={canManage} />
          </div>
        )}
      </div>
    </>
  );
}

function SettingRow({ title, help, children }: { title: string; help: string; children: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 px-5 py-3.5">
      <div>
        <div className="text-sm font-medium">{title}</div>
        <div className="text-[13px] text-muted">{help}</div>
      </div>
      <div className="pt-0.5">{children}</div>
    </div>
  );
}

/** Model, effort and draft reviews: blank means "use the global setting". */
function ReviewOverrides({ project, globals, disabled, onSave }: { project: Project; globals: Settings | null; disabled: boolean; onSave: (c: Record<string, unknown>) => void }) {
  const [model, setModel] = useState(project.model ?? "");
  const [effort, setEffort] = useState(project.effort ?? "inherit");
  const [drafts, setDrafts] = useState(project.review_drafts == null ? "inherit" : project.review_drafts ? "yes" : "no");

  useEffect(() => {
    setModel(project.model ?? "");
    setEffort(project.effort ?? "inherit");
    setDrafts(project.review_drafts == null ? "inherit" : project.review_drafts ? "yes" : "no");
  }, [project]);

  const g = globals;
  const save = () =>
    onSave({
      model: model.trim() || null,
      effort: effort === "inherit" ? null : effort,
      review_drafts: drafts === "inherit" ? null : drafts === "yes",
    });

  return (
    <div className="space-y-4 px-5 py-4">
      <div className="text-sm font-medium">Reviews in this project</div>
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Model">
          <input className={inputClass} disabled={disabled} placeholder={`Global: ${g?.model || "default"}`} value={model} onChange={(e) => setModel(e.target.value)} />
        </Field>
        <Field label="Effort">
          <select className={inputClass} disabled={disabled} value={effort} onChange={(e) => setEffort(e.target.value)}>
            <option value="inherit">Global: {g?.effort || "default"}</option>
            {EFFORTS.map((x) => (
              <option key={x} value={x}>
                {x || "Claude Code default"}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Review drafts">
          <select className={inputClass} disabled={disabled} value={drafts} onChange={(e) => setDrafts(e.target.value)}>
            <option value="inherit">Global: {g ? (g.review_drafts ? "yes" : "no") : "…"}</option>
            <option value="yes">Yes</option>
            <option value="no">No</option>
          </select>
        </Field>
      </div>
      {!disabled && (
        <div className="flex justify-end">
          <Button size="sm" variant="primary" onClick={save}>
            Save review settings
          </Button>
        </div>
      )}
    </div>
  );
}

function ProjectRepos({ project }: { project: Project }) {
  const { data: repos } = useApi<Repo[]>(`/repos?project_id=${project.id}`, 0);
  return (
    <Card>
      <CardHeader
        title="Repositories"
        action={
          <Link to="/repos" className="text-sm text-accent hover:underline">
            Manage
          </Link>
        }
      />
      {!repos ? (
        <LoadingBlock />
      ) : repos.length === 0 ? (
        <EmptyState icon={<FolderGit2 className="size-5" />} title="No repositories">
          Add repositories on the Repositories page.
        </EmptyState>
      ) : (
        <ul className="divide-y divide-border text-sm">
          {repos.map((r) => (
            <li key={r.id} className="flex items-center justify-between gap-3 px-5 py-2.5">
              <span className={cx("truncate font-medium", !r.enabled && "text-muted")}>{r.full_name}</span>
              <span className="shrink-0 text-xs text-muted">
                {r.open_prs} open · {r.pending_findings} waiting{!r.enabled && " · not watched"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function MembersCard({ project, canManage }: { project: Project; canManage: boolean }) {
  const { me } = useSession();
  const { data: members, reload } = useApi<Member[]>(`/projects/${project.id}/members`, 0);
  const { data: users } = useApi<UserRow[]>(canManage ? "/users" : null, 0);
  const [adding, setAdding] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const toast = useToast();

  const setMember = async (userId: number, newRole: Role) => {
    try {
      await api(`/projects/${project.id}/members/${userId}`, { method: "PUT", body: { role: newRole } });
      reload();
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };

  const removeMember = async (m: Member) => {
    if (!confirm(`Remove ${m.name || m.email} from ${project.name}?`)) return;
    try {
      await api(`/projects/${project.id}/members/${m.id}`, { method: "DELETE" });
      reload();
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };

  const candidates = (users ?? []).filter((u) => !u.disabled && !members?.some((m) => m.id === u.id));

  return (
    <Card>
      <CardHeader
        title="Members"
        description={project.roles_enabled ? "Roles apply to this project only. Administrators can do everything." : "Roles are off: everyone who can sign in can post here."}
      />
      {canManage && (
        <div className="flex flex-wrap gap-2 border-b border-border px-5 py-3">
          <select className={cx(inputClass, "min-w-0 flex-1")} value={adding} onChange={(e) => setAdding(e.target.value)}>
            <option value="">Add a person…</option>
            {candidates.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name || u.email} ({u.email})
              </option>
            ))}
          </select>
          <select className={cx(inputClass, "!w-auto")} value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {Object.entries(ROLE_LABEL).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
          <Button
            icon={<UserPlus className="size-4" />}
            disabled={!adding}
            onClick={async () => {
              await setMember(Number(adding), role);
              setAdding("");
            }}
          >
            Add
          </Button>
          {me.user.is_admin && (
            <p className="w-full text-xs text-muted">
              Not listed? Add them on the <Link to="/users" className="text-accent hover:underline">Users</Link> page first.
            </p>
          )}
        </div>
      )}
      {!members ? (
        <LoadingBlock />
      ) : members.length === 0 ? (
        <EmptyState icon={<Users className="size-5" />} title="No members yet" />
      ) : (
        <ul className="divide-y divide-border">
          {members.map((m) => (
            <li key={m.id} className="flex items-center gap-3 px-5 py-3">
              {m.avatar_url ? <img src={m.avatar_url} alt="" className="size-7 rounded-full bg-subtle" /> : <span className="size-7 rounded-full bg-subtle" />}
              <div className="min-w-0 flex-1">
                <div className={cx("truncate text-sm font-medium", !!m.disabled && "text-muted line-through")}>{m.name || m.email}</div>
                <div className="truncate text-xs text-muted">{m.github_login ? `GitHub: ${m.github_login}` : m.email}</div>
              </div>
              {canManage ? (
                <>
                  <select title={ROLE_HELP[m.role]} className="h-8 rounded-md border border-border bg-panel px-2 text-[13px]" value={m.role} onChange={(e) => setMember(m.id, e.target.value as Role)}>
                    {Object.entries(ROLE_LABEL).map(([k, label]) => (
                      <option key={k} value={k}>
                        {label}
                      </option>
                    ))}
                  </select>
                  <button onClick={() => removeMember(m)} className="rounded-md p-1.5 text-muted hover:bg-subtle hover:text-high" aria-label={`Remove ${m.email}`}>
                    <Trash2 className="size-4" />
                  </button>
                </>
              ) : (
                <span className="text-xs text-muted" title={ROLE_HELP[m.role]}>
                  {ROLE_LABEL[m.role]}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      <dl className="space-y-1 border-t border-border px-5 py-3 text-xs text-muted">
        {(Object.keys(ROLE_HELP) as Role[]).map((r) => (
          <div key={r}>
            <dt className="inline font-medium text-fg">{ROLE_LABEL[r]}:</dt> <dd className="inline">{ROLE_HELP[r]}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
