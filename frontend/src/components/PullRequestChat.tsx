import { useState, type FormEvent } from "react";
import { MessageSquare } from "lucide-react";
import { api, useApi } from "../api";
import { Button, Card, CardHeader, ErrorBanner, Field, LoadingBlock, inputClass } from "./ui";

interface Turn {
  id: number;
  head_sha: string;
  question: string;
  answer: string;
}

export function PullRequestChat({ prId, headSha }: { prId: number; headSha: string }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="mt-4">
      <Button icon={<MessageSquare className="size-4" />} aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide PR chat" : "Ask about this PR"}
      </Button>
      {open && <Conversation prId={prId} headSha={headSha} />}
    </section>
  );
}

function Conversation({ prId, headSha }: { prId: number; headSha: string }) {
  const endpoint = `/prs/${prId}/chat`;
  const { data, error, reload } = useApi<Turn[]>(endpoint, 0);
  const [question, setQuestion] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending || !question.trim()) return;
    setSending(true);
    setSendError(null);
    try {
      await api<Turn>(endpoint, { method: "POST", body: { question: question.trim() } });
      setQuestion("");
      await reload();
    } catch (failure) {
      setSendError((failure as Error).message);
    } finally {
      setSending(false);
    }
  }

  return (
    <Card className="mt-3">
      <CardHeader title="PR chat" description="Ask about the changes or findings. Answers use a limited view of this pull request." />
      <div className="space-y-4 p-4">
        {error && <ErrorBanner>{error}</ErrorBanner>}
        {!data && !error && <LoadingBlock />}
        {data && data.length > 0 && (
          <ol className="max-h-96 space-y-3 overflow-auto" aria-label="Conversation" aria-live="polite">
            {data.map((turn) => (
              <li key={turn.id} className="space-y-2 rounded-lg border border-border bg-subtle p-3 text-sm">
                <p className="break-words font-medium">{turn.question}</p>
                <p className="whitespace-pre-wrap break-words">{turn.answer}</p>
                {turn.head_sha !== headSha && <p className="text-xs text-muted">Earlier commit {turn.head_sha.slice(0, 7)}</p>}
              </li>
            ))}
          </ol>
        )}
        {sendError && <ErrorBanner>{sendError}</ErrorBanner>}
        <form onSubmit={submit} className="space-y-2">
          <Field label="Question">
            <textarea className={inputClass} value={question} maxLength={2000} rows={3}
              onChange={(event) => setQuestion(event.target.value)} />
          </Field>
          <Button type="submit" variant="primary" loading={sending} disabled={sending || !question.trim()}>
            Ask
          </Button>
        </form>
      </div>
    </Card>
  );
}
