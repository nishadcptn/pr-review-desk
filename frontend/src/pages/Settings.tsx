import { useEffect, useState, type FormEvent } from "react";
import { CircleAlert, CircleCheck, RefreshCw } from "lucide-react";
import { api, useApi, type Settings as SettingsData, type Status } from "../api";
import { Button, Card, CardHeader, ErrorBanner, Field, LoadingBlock, PageHeader, Toggle, inputClass, useToast } from "../components/ui";
import { useSession } from "../session";

const CLAUDE_AUTH: Record<string, string> = {
  login: "Claude Code's login (subscription)",
  api_key: "API key (billed per use)",
  auto: "Claude Code's login, then the API key if that fails",
};

const EFFORTS = ["", "low", "medium", "high", "xhigh", "max"];

export default function Settings() {
  const { data, error, setData } = useApi<SettingsData>("/settings", 0);
  const { data: status, reload: reloadStatus } = useApi<Status>("/status", 0);
  const [form, setForm] = useState<SettingsData | null>(null);
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const { me } = useSession();
  const canEdit = !me.auth_enabled || me.user.is_admin;
  const toast = useToast();

  useEffect(() => {
    if (data) setForm(data);
  }, [data]);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!form) return;
    setSaving(true);
    try {
      const saved = await api<SettingsData>("/settings", { method: "PUT", body: form });
      setData(saved);
      toast("success", "Settings saved");
    } catch (err) {
      toast("error", (err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const recheckGitHub = async () => {
    setChecking(true);
    await api("/github/refresh", { method: "POST" }).catch(() => {});
    await reloadStatus();
    setChecking(false);
  };

  return (
    <>
      <PageHeader
        title="Settings"
        description={canEdit ? "Defaults for every project. Projects can override the review settings." : "Only administrators can change these."}
      />
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader title="Reviews" description="How often to check GitHub and how Claude Code reviews" />
          {!form ? (
            <LoadingBlock />
          ) : (
            <form onSubmit={save} className="space-y-5 p-5">
              <fieldset disabled={!canEdit} className="space-y-5">
              <Field label="Check for new pull requests every" hint="In seconds, between 30 and 3600.">
                <input
                  type="number"
                  min={30}
                  max={3600}
                  className={`${inputClass} max-w-40`}
                  value={form.poll_interval_seconds}
                  onChange={(e) => setForm({ ...form, poll_interval_seconds: Number(e.target.value) })}
                />
              </Field>
              <Field label="Model" hint="Leave empty for Claude Code's default, or use an alias such as opus or sonnet.">
                <input className={`${inputClass} max-w-xs`} placeholder="Claude Code default" value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })} />
              </Field>
              <Field label="Effort" hint="Higher effort reviews more thoroughly but takes longer and uses more of your plan.">
                <select className={`${inputClass} max-w-xs`} value={form.effort} onChange={(e) => setForm({ ...form, effort: e.target.value })}>
                  {EFFORTS.map((x) => (
                    <option key={x} value={x}>
                      {x || "Claude Code default"}
                    </option>
                  ))}
                </select>
              </Field>
              <div className="flex items-start justify-between gap-4 rounded-lg border border-border p-3.5">
                <div>
                  <div className="text-sm font-medium">Review draft pull requests</div>
                  <div className="text-[13px] text-muted">When off, drafts are reviewed once they're marked ready for review.</div>
                </div>
                <Toggle checked={form.review_drafts} disabled={!canEdit} onChange={(v) => setForm({ ...form, review_drafts: v })} label="Review draft pull requests" />
              </div>
              </fieldset>
              {canEdit && (
                <div className="flex justify-end">
                  <Button type="submit" variant="primary" loading={saving}>
                    Save settings
                  </Button>
                </div>
              )}
            </form>
          )}
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader
            title="Connections"
            action={
              canEdit && (
                <Button size="sm" variant="ghost" icon={<RefreshCw className="size-3.5" />} loading={checking} onClick={recheckGitHub}>
                  Recheck
                </Button>
              )
            }
          />
          {!status ? (
            <LoadingBlock />
          ) : (
            <dl className="space-y-4 p-5 text-sm">
              <div>
                <dt className="text-muted">GitHub (gh CLI)</dt>
                <dd className="mt-1">
                  {status.gh_user ? (
                    <span className="inline-flex items-center gap-1.5">
                      <CircleCheck className="size-4 text-ok" /> Logged in as <span className="font-medium">{status.gh_user}</span>
                    </span>
                  ) : (
                    <span className="inline-flex items-start gap-1.5 text-high">
                      <CircleAlert className="mt-0.5 size-4 shrink-0" /> {status.gh_error || "Not logged in"}
                    </span>
                  )}
                </dd>
                <dd className="mt-1 text-[13px] text-muted">
                  {me.auth_enabled
                    ? "Polls GitHub, and posts for people who haven't connected their own GitHub account."
                    : "Comments you approve are posted from this account."}
                </dd>
              </div>
              <div>
                <dt className="text-muted">Claude Code</dt>
                <dd className="mt-1">{CLAUDE_AUTH[status.claude_auth] ?? status.claude_auth}</dd>
                {status.claude_bin && <dd className="mt-1 font-mono text-xs break-all">{status.claude_bin}</dd>}
                <dd className="mt-1 text-[13px] text-muted">Runs read-only: it can read the checked-out code but can't run commands, edit files or reach GitHub.</dd>
              </div>
              {status.data_dir && (
                <div>
                  <dt className="text-muted">Data folder</dt>
                  <dd className="mt-1 font-mono text-xs break-all">{status.data_dir}</dd>
                </div>
              )}
            </dl>
          )}
        </Card>
      </div>
    </>
  );
}
