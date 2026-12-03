import { useState } from "react";
import { useApi } from "../api";
import { Button, ErrorBanner, LoadingBlock, inputClass, useToast } from "./ui";

export function ReviewDraft({ endpoint, release = false }: {
  endpoint: string; release?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [since, setSince] = useState(() => new Date(Date.now() - 30 * 86400_000).toISOString().slice(0, 10));
  const [through, setThrough] = useState("");
  const releaseQuery = since ? `${endpoint}?since=${since}${through ? `&through=${through}` : ""}` : null;
  const { data, error } = useApi<{ markdown: string | null; limited?: boolean }>(
    open ? (release ? releaseQuery : endpoint) : null, 0,
  );
  const toast = useToast();
  const title = release ? "Release notes draft" : "PR description draft";
  return (
    <details className="my-4 rounded-lg border border-border bg-panel p-3 text-left"
      onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-sm font-semibold">{title}</summary>
      <div className="mt-3">
        {release && (
          <div className="mb-3 flex flex-wrap gap-2">
            <label className="text-sm">
              Merged on or after
              <input className={inputClass} type="date" value={since} onChange={(event) => setSince(event.target.value)} />
            </label>
            <label className="text-sm">
              Merged through
              <input className={inputClass} type="date" value={through} min={since} onChange={(event) => setThrough(event.target.value)} />
            </label>
          </div>
        )}
        {error && <ErrorBanner>{error}</ErrorBanner>}
        {!data && !error && (!release || !!since) && <LoadingBlock />}
        {data?.markdown === null && <p className="text-sm text-muted">Run a review on the current PR commit first.</p>}
        {data?.limited && <p className="mb-2 text-sm text-muted">Showing the 100 most recent matches. Choose a narrower date range as needed.</p>}
        {data?.markdown && (
          <>
            <textarea className="mb-3 w-full rounded-lg border border-border bg-bg p-3 font-mono text-xs"
              aria-label="Markdown draft" rows={12} readOnly value={data.markdown} />
            <Button onClick={async () => {
              try {
                await navigator.clipboard.writeText(data.markdown ?? "");
                toast("success", "Draft copied");
              } catch {
                toast("error", "Could not copy. Select the draft text to copy it manually.");
              }
            }}>Copy draft</Button>
          </>
        )}
      </div>
    </details>
  );
}
