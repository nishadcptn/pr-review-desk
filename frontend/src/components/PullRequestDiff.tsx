import { useState } from "react";
import { FileCode } from "lucide-react";
import { useApi, type Finding, type PullRequest } from "../api";
import { Button, Card, CardHeader, ErrorBanner, LoadingBlock, cx } from "./ui";
import { highlightDiffLine } from "./diffSyntax";

interface ChangedFile {
  path: string;
  status: string;
  patch: string | null;
  truncated: boolean;
}

interface DiffPage {
  head_sha: string;
  has_next: boolean;
  files: ChangedFile[];
}

export function PullRequestDiff({ pr, findings }: { pr: PullRequest; findings: Finding[] }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="mt-4">
      <Button icon={<FileCode className="size-4" />} aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide changed files" : "Show changed files"}
      </Button>
      {open && <ChangedFiles key={pr.head_sha} pr={pr} findings={findings} />}
    </section>
  );
}

function ChangedFiles({ pr, findings }: { pr: PullRequest; findings: Finding[] }) {
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState("");
  const { data, error, reload } = useApi<DiffPage>(`/prs/${pr.id}/files?page=${page}`, 0);
  const file = data?.files.find((item) => item.path === selected) ?? data?.files[0];

  function navigate(next: number) {
    setSelected("");
    setPage(next);
  }

  return (
    <Card className="mt-3 min-w-0">
      <CardHeader title="Changed files" />
      <div className="space-y-3 p-4">
        {error ? <><ErrorBanner>{error}</ErrorBanner><Button onClick={reload}>Retry</Button></> :
          !data ? <LoadingBlock /> :
          data.head_sha !== pr.head_sha ? <ErrorBanner>The pull request changed. Reload the diff.</ErrorBanner> :
          file ? (
            <>
              <label className="block text-sm font-medium">
                File
                <select className="mt-1 block w-full rounded-lg border border-border bg-panel p-2 text-sm"
                  value={file.path} onChange={(event) => setSelected(event.target.value)}>
                  {data.files.map((item) => <option key={item.path} value={item.path}>{item.path}</option>)}
                </select>
              </label>
              <p className="break-all text-sm text-muted">{file.status}</p>
              {file.patch ? <Patch file={file} findings={findings.filter((finding) =>
                finding.path === file.path && finding.head_sha === data.head_sha && finding.in_diff)} /> :
                <p className="text-sm text-muted">{pr.provider && pr.provider !== "github" ? "The source provider did not provide a text patch for this file." : "GitHub did not provide a text patch for this file."}</p>}
              {file.truncated && <p className="text-sm text-muted">This patch was truncated. Open the pull request on its host for the full diff.</p>}
            </>
          ) : <p className="text-sm text-muted">No changed files on this page.</p>}
        {data && (page > 1 || data.has_next) && (
          <div className="flex items-center gap-2">
            <Button size="sm" disabled={page === 1} onClick={() => navigate(page - 1)}>Previous files</Button>
            <Button size="sm" disabled={!data.has_next} onClick={() => navigate(page + 1)}>Next files</Button>
          </div>
        )}
      </div>
    </Card>
  );
}

function Patch({ file, findings }: { file: ChangedFile; findings: Finding[] }) {
  const findingsByLine = new Map<number, Finding[]>();
  for (const finding of findings) {
    if (finding.line === null) continue;
    const items = findingsByLine.get(finding.line) ?? [];
    items.push(finding);
    findingsByLine.set(finding.line, items);
  }

  let newLine = 0;
  return (
    <div tabIndex={0} role="region" aria-label={`Diff for ${file.path}`}
      className="max-h-[32rem] overflow-auto rounded-lg border border-border bg-subtle">
      <pre className="pr-diff min-w-max p-3 text-xs leading-6">
        {file.patch?.split("\n").map((line, index) => {
          const hunk = line.match(/^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
          if (hunk) newLine = Number(hunk[1]);
          const added = line.startsWith("+");
          const removed = line.startsWith("-");
          const number = added || line.startsWith(" ") ? newLine++ : null;
          const matches = added && number !== null ? findingsByLine.get(number) : undefined;
          return (
            <span key={index} className="block">
              <span className={cx("block px-2", added && "text-ok", removed && "text-high", hunk && "text-accent")}>
                <span className="mr-3 inline-block w-10 text-right text-muted">{number ?? ""}</span>{hunk || !(added || removed || line.startsWith(" ")) ? line : <>{line[0]}{highlightDiffLine(file.path, line.slice(1))}</>}
              </span>
              {matches?.map((finding) => (
                <span key={finding.id} className="block whitespace-pre-wrap border-l-2 border-accent px-3 font-sans">
                  {finding.title}
                </span>
              ))}
            </span>
          );
        })}
      </pre>
    </div>
  );
}
