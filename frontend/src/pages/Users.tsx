import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Plus, ShieldCheck, Trash2, Users as UsersIcon } from "lucide-react";
import { api, useApi, type UserRow } from "../api";
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, LoadingBlock, Modal, PageHeader, Toggle, cx, inputClass, useToast } from "../components/ui";
import { timeAgo } from "../format";
import { useSession } from "../session";
import { ROLE_LABEL } from "./Projects";

export default function Users() {
  const { me } = useSession();
  const { data: users, error, reload } = useApi<UserRow[]>("/users", 0);
  const [adding, setAdding] = useState(false);
  const toast = useToast();

  if (!me.auth_enabled || !me.user.is_admin) return <ErrorBanner>Only administrators can manage users.</ErrorBanner>;

  const update = async (u: UserRow, changes: Partial<{ is_admin: boolean; disabled: boolean }>) => {
    try {
      await api(`/users/${u.id}`, { method: "PATCH", body: changes });
      reload();
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };

  const remove = async (u: UserRow) => {
    if (!confirm(`Remove ${u.email}? They'll lose access to every project.`)) return;
    try {
      await api(`/users/${u.id}`, { method: "DELETE" });
      reload();
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };

  return (
    <>
      <PageHeader
        title="Users"
        description="People who can sign in. Give them a role in each project from the project's page."
        actions={
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setAdding(true)}>
            Add user
          </Button>
        }
      />
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <Card>
        {!users ? (
          <LoadingBlock />
        ) : users.length === 0 ? (
          <EmptyState icon={<UsersIcon className="size-5" />} title="No users yet" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs tracking-wide text-muted uppercase">
                  <th className="px-5 py-3 font-medium">Person</th>
                  <th className="px-3 py-3 font-medium">Projects</th>
                  <th className="px-3 py-3 font-medium">GitHub</th>
                  <th className="px-3 py-3 font-medium">Last sign-in</th>
                  <th className="px-3 py-3 font-medium">Admin</th>
                  <th className="px-3 py-3 font-medium">Active</th>
                  <th className="px-5 py-3" />
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {users.map((u) => {
                  const self = u.id === me.user.id;
                  return (
                    <tr key={u.id} className={cx("hover:bg-subtle/60", !!u.disabled && "opacity-60")}>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-2.5">
                          {u.avatar_url ? <img src={u.avatar_url} alt="" className="size-7 rounded-full bg-subtle" /> : <span className="size-7 rounded-full bg-subtle" />}
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5 font-medium">
                              {u.name || u.email}
                              {!!u.is_admin && <ShieldCheck className="size-3.5 text-accent" aria-label="Administrator" />}
                              {self && <span className="text-xs font-normal text-muted">(you)</span>}
                            </div>
                            <div className="text-xs text-muted">{u.email}</div>
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex max-w-xs flex-wrap gap-1">
                          {u.is_admin ? (
                            <span className="text-xs text-muted">All projects</span>
                          ) : u.projects?.length ? (
                            u.projects.map((p) => (
                              <Link key={p.project_id} to={`/projects/${p.project_id}`}>
                                <Badge className="bg-subtle text-muted hover:text-fg">
                                  {p.project_name}: {ROLE_LABEL[p.role]}
                                </Badge>
                              </Link>
                            ))
                          ) : (
                            <span className="text-xs text-muted">None yet</span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-3 text-xs text-muted">{u.github_connected ? u.github_login : "Not connected"}</td>
                      <td className="px-3 py-3 text-xs whitespace-nowrap text-muted">{u.last_login_at ? timeAgo(u.last_login_at) : "Never"}</td>
                      <td className="px-3 py-3">
                        <Toggle checked={!!u.is_admin} disabled={self} label={`Administrator: ${u.email}`} onChange={(v) => update(u, { is_admin: v })} />
                      </td>
                      <td className="px-3 py-3">
                        <Toggle checked={!u.disabled} disabled={self} label={`Active: ${u.email}`} onChange={(v) => update(u, { disabled: !v })} />
                      </td>
                      <td className="px-5 py-3 text-right">
                        {!self && (
                          <Button variant="ghost" size="sm" onClick={() => remove(u)} aria-label={`Remove ${u.email}`}>
                            <Trash2 className="size-4" />
                          </Button>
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
      <AddUserModal open={adding} onClose={() => setAdding(false)} onAdded={reload} />
    </>
  );
}

function AddUserModal({ open, onClose, onAdded }: { open: boolean; onClose: () => void; onAdded: () => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await api("/users", { method: "POST", body: { email, name, is_admin: isAdmin } });
      setEmail("");
      setName("");
      setIsAdmin(false);
      onAdded();
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Add user">
      <form onSubmit={submit} className="space-y-4">
        {error && <ErrorBanner>{error}</ErrorBanner>}
        <Field label="Email" hint="They sign in with any configured provider using this verified email address.">
          <input autoFocus type="email" className={inputClass} value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Name" hint="Optional; filled in from their account when they sign in.">
          <input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border p-3">
          <input type="checkbox" className="mt-0.5 size-4 accent-[var(--accent)]" checked={isAdmin} onChange={(e) => setIsAdmin(e.target.checked)} />
          <span>
            <span className="block text-sm font-medium">Administrator</span>
            <span className="block text-[13px] text-muted">Can do everything in every project, and manage users and settings.</span>
          </span>
        </label>
        <div className="flex justify-end gap-2 pt-1">
          <Button type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={saving} disabled={!email.includes("@")}>
            Add user
          </Button>
        </div>
      </form>
    </Modal>
  );
}
