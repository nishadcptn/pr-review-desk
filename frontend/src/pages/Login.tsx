import { CircleAlert, GitPullRequest, KeyRound } from "lucide-react";
import type { AuthConfig } from "../api";
import { Card } from "../components/ui";

const PROVIDER_STYLE: Record<string, string> = {
  github: "bg-[#24292f] text-white hover:bg-[#32383f] border-transparent",
};

export default function Login({ config }: { config: AuthConfig }) {
  const params = new URLSearchParams(window.location.search);
  const error = params.get("error");
  // Come back to the page you were on, but never to the login page itself.
  const here = window.location.pathname === "/login" ? "/" : window.location.pathname + window.location.search;

  return (
    <div className="flex min-h-screen items-center justify-center bg-bg px-4">
      <Card className="w-full max-w-sm p-7">
        <div className="mb-6 flex items-center gap-2.5">
          <div className="flex size-9 items-center justify-center rounded-lg bg-accent text-white shadow-sm">
            <GitPullRequest className="size-5" />
          </div>
          <div>
            <div className="text-base leading-tight font-semibold">PR Reviewer</div>
            <div className="text-xs text-muted">Sign in to continue</div>
          </div>
        </div>

        {error && (
          <div className="mb-4 flex items-start gap-2 rounded-lg border border-high/30 bg-high-soft px-3 py-2.5 text-sm text-high">
            <CircleAlert className="mt-0.5 size-4 shrink-0" />
            <span className="min-w-0 break-words">{error}</span>
          </div>
        )}

        {config.providers.length === 0 ? (
          <p className="text-sm text-muted">No sign-in providers are configured. Ask whoever runs this service to set one up.</p>
        ) : (
          <div className="space-y-2">
            {config.providers.map((p) => (
              <a
                key={p.id}
                href={`/api/auth/login/${p.id}?next=${encodeURIComponent(here)}`}
                className={`flex h-10 w-full items-center justify-center gap-2 rounded-lg border border-border text-sm font-medium transition ${PROVIDER_STYLE[p.id] ?? "bg-panel hover:bg-subtle"}`}
              >
                {p.id === "github" ? <GitHubMark /> : <KeyRound className="size-4" />}
                Continue with {p.name}
              </a>
            ))}
          </div>
        )}
        <p className="mt-6 text-xs leading-relaxed text-muted">
          Only people an administrator has added can sign in. What you can see and do depends on your role in each project.
        </p>
      </Card>
    </div>
  );
}

export function GitHubMark({ className = "size-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" className={className} aria-hidden="true">
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z" />
    </svg>
  );
}
