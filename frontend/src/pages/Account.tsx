import { useState } from "react";
import { CircleCheck, CircleAlert, Unlink } from "lucide-react";
import { api } from "../api";
import { Button, Card, CardHeader, ErrorBanner, PageHeader, useToast } from "../components/ui";
import { useSession } from "../session";
import { ROLE_LABEL } from "./Projects";
import { GitHubMark } from "./Login";

export default function Account() {
  const { me, reload } = useSession();
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  if (!me.auth_enabled) return <ErrorBanner>Login is turned off, so there are no accounts.</ErrorBanner>;
  const u = me.user;

  const disconnect = async () => {
    if (!confirm("Disconnect your GitHub account? Your comments and approvals will be posted from the service's account instead.")) return;
    setBusy(true);
    try {
      await api("/account/github/disconnect", { method: "POST" });
      toast("success", "GitHub disconnected");
      await reload();
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title="Your account" />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Profile" />
          <div className="flex items-center gap-3 p-5">
            {u.avatar_url ? <img src={u.avatar_url} alt="" className="size-12 rounded-full bg-subtle" /> : <span className="size-12 rounded-full bg-subtle" />}
            <div>
              <div className="font-medium">{u.name}</div>
              <div className="text-sm text-muted">{u.email}</div>
              {u.is_admin && <div className="mt-1 text-xs text-accent">Administrator</div>}
            </div>
          </div>
          <div className="border-t border-border px-5 py-4">
            <div className="mb-2 text-sm font-medium">Your projects</div>
            {u.is_admin ? (
              <p className="text-sm text-muted">As an administrator you can do everything in every project.</p>
            ) : me.projects.length === 0 ? (
              <p className="text-sm text-muted">You're not in any project yet. Ask an administrator to add you.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {me.projects.map((p) => (
                  <li key={p.id} className="flex justify-between gap-3">
                    <span>{p.name}</span>
                    <span className="text-muted">{p.role ? ROLE_LABEL[p.role] : ""}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="GitHub" description="Connect your GitHub account to post comments and approvals as yourself." />
          <div className="space-y-4 p-5 text-sm">
            {u.github_login ? (
              <div className="flex items-start gap-3">
                <img src={`https://github.com/${u.github_login}.png?size=64`} alt="" className="size-9 rounded-full bg-subtle" />
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{u.github_login}</div>
                  {u.can_post_as_self ? (
                    <div className="mt-0.5 inline-flex items-center gap-1 text-ok">
                      <CircleCheck className="size-4" /> Your comments and approvals are posted as {u.github_login}.
                    </div>
                  ) : (
                    <div className="mt-0.5 inline-flex items-start gap-1 text-medium">
                      <CircleAlert className="mt-0.5 size-4 shrink-0" /> Connected for sign-in only. Allow posting to comment and approve as yourself.
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <p className="text-muted">
                Not connected. Your comments and approvals are posted from the service's account
                {me.service_github_user ? ` (${me.service_github_user})` : ""}, with "Posted by {u.name}" added.
              </p>
            )}
            {me.github_connect ? (
              <div className="flex flex-wrap gap-2">
                {!u.can_post_as_self && (
                  <a href="/api/auth/connect/github?next=/account">
                    <Button variant="primary" icon={<GitHubMark />}>
                      {u.github_login ? "Allow posting as me" : "Connect GitHub"}
                    </Button>
                  </a>
                )}
                {u.github_login && (
                  <Button variant="danger" icon={<Unlink className="size-4" />} loading={busy} onClick={disconnect}>
                    Disconnect
                  </Button>
                )}
              </div>
            ) : (
              <p className="text-xs text-muted">GitHub connection isn't set up on this server.</p>
            )}
          </div>
        </Card>
      </div>
    </>
  );
}
