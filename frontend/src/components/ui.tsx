import { createContext, useCallback, useContext, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { CircleAlert, CircleCheck, LoaderCircle, X } from "lucide-react";
import type { ReviewStatus, Severity } from "../api";

export function cx(...classes: (string | false | null | undefined)[]) {
  return classes.filter(Boolean).join(" ");
}

// ------------------------------------------------------------------ Button

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger" | "success";
  size?: "sm" | "md";
  loading?: boolean;
  icon?: ReactNode;
};

// Primary actions are the inverse of the page (black on light, white on dark); everything else is quiet.
const BUTTON_VARIANTS = {
  primary: "bg-fg text-inverse hover:bg-fg/85",
  secondary: "bg-panel text-fg border border-border hover:bg-subtle hover:border-border-strong",
  ghost: "text-muted hover:text-fg hover:bg-subtle",
  danger: "bg-panel text-high border border-border hover:bg-high-soft hover:border-high/40",
  success: "bg-fg text-inverse hover:bg-fg/85",
};

export function Button({ variant = "secondary", size = "md", loading, icon, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition-colors whitespace-nowrap",
        "disabled:opacity-40 disabled:cursor-not-allowed",
        size === "sm" ? "h-8 px-3 text-[13px]" : "h-9 px-4 text-sm",
        BUTTON_VARIANTS[variant],
        className,
      )}
    >
      {loading ? <LoaderCircle className="size-4 animate-spin" /> : icon}
      {children}
    </button>
  );
}

// ------------------------------------------------------------------ Card / layout

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cx("rounded-lg border border-border bg-panel", className)}>{children}</div>;
}

export function CardHeader({ title, description, action }: { title: ReactNode; description?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-3.5">
      <div className="min-w-0">
        <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
        {description && <p className="mt-0.5 text-[13px] text-muted">{description}</p>}
      </div>
      {action}
    </div>
  );
}

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em]">{title}</h1>
        {description && <p className="mt-1.5 max-w-2xl text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function EmptyState({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <div className="mb-3 flex size-10 items-center justify-center rounded-md border border-border text-muted">{icon}</div>
      <p className="font-medium">{title}</p>
      {children && <div className="mt-1 max-w-sm text-sm text-muted">{children}</div>}
    </div>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <LoaderCircle className={cx("size-4 animate-spin text-muted", className)} />;
}

export function LoadingBlock() {
  return (
    <div className="flex items-center justify-center py-16">
      <Spinner className="size-5" />
    </div>
  );
}

export function ErrorBanner({ children }: { children: ReactNode }) {
  return (
    <div className="mb-4 flex items-start gap-2 rounded-md border border-high/30 bg-high-soft px-3.5 py-2.5 text-sm text-high">
      <CircleAlert className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 break-words">{children}</div>
    </div>
  );
}

// ------------------------------------------------------------------ Badges

export function Badge({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <span className={cx("inline-flex h-5 items-center gap-1 rounded-full px-2 text-xs font-medium whitespace-nowrap", className)}>
      {children}
    </span>
  );
}

const SEVERITY_STYLES: Record<Severity, string> = {
  high: "bg-high-soft text-high",
  medium: "bg-medium-soft text-medium",
  low: "bg-low-soft text-low",
};

const SEVERITY_DOT: Record<Severity, string> = { high: "bg-high", medium: "bg-medium", low: "bg-low" };

export function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <Badge className={SEVERITY_STYLES[severity]}>
      <span className={cx("size-1.5 rounded-full", SEVERITY_DOT[severity])} />
      {severity[0].toUpperCase() + severity.slice(1)}
    </Badge>
  );
}

/** Compact H / M / L counters. Zero counts are dimmed. */
export function SeverityCounts({ high, medium, low }: { high: number; medium: number; low: number }) {
  const items: [Severity, number][] = [["high", high], ["medium", medium], ["low", low]];
  return (
    <div className="flex items-center gap-1">
      {items.map(([sev, n]) => (
        <span
          key={sev}
          title={`${n} pending ${sev}`}
          className={cx(
            "inline-flex h-5 min-w-8 items-center justify-center gap-1 rounded-full px-2 text-xs font-medium tabular-nums",
            n ? SEVERITY_STYLES[sev] : "bg-subtle text-muted/60",
          )}
        >
          {sev[0].toUpperCase()} {n}
        </span>
      ))}
    </div>
  );
}

// Review states as coloured dots with a label, like deployment states.
const REVIEW_STATUS: Record<ReviewStatus, { label: string; dot: string }> = {
  new: { label: "New", dot: "bg-muted/50" },
  queued: { label: "Queued", dot: "bg-medium/60" },
  reviewing: { label: "Reviewing", dot: "bg-medium animate-pulse" },
  done: { label: "Reviewed", dot: "bg-ok" },
  failed: { label: "Failed", dot: "bg-high" },
  skipped: { label: "Not reviewed", dot: "bg-muted/40" },
};

export function ReviewStatusBadge({ status }: { status: ReviewStatus }) {
  const s = REVIEW_STATUS[status];
  return (
    <span className="inline-flex items-center gap-1.5 text-[13px] whitespace-nowrap text-muted">
      <span className={cx("size-2 rounded-full", s.dot)} />
      {s.label}
    </span>
  );
}

// ------------------------------------------------------------------ Toggle

export function Toggle({ checked, onChange, disabled, label }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cx(
        "relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors disabled:opacity-40",
        checked ? "border-fg bg-fg" : "border-border-strong bg-subtle",
      )}
    >
      <span className={cx("inline-block size-3.5 rounded-full transition-transform", checked ? "translate-x-[18px] bg-inverse" : "translate-x-[2px] bg-panel shadow-sm")} />
    </button>
  );
}

// ------------------------------------------------------------------ Modal

export function Modal({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="w-full max-w-md rounded-xl border border-border bg-panel shadow-[0_8px_30px_rgba(0,0,0,0.12)]"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => e.key === "Escape" && onClose()}
      >
        <div className="flex items-center justify-between px-5 pt-4 pb-1">
          <h2 className="text-base font-semibold tracking-tight">{title}</h2>
          <button onClick={onClose} className="rounded-md p-1 text-muted hover:bg-subtle hover:text-fg" aria-label="Close">
            <X className="size-4" />
          </button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Toasts

type Toast = { id: number; kind: "success" | "error"; message: ReactNode };
const ToastContext = createContext<(kind: Toast["kind"], message: ReactNode) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((kind: Toast["kind"], message: ReactNode) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, kind, message }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "error" ? 8000 : 4000);
  }, []);
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed right-4 bottom-4 z-[60] flex w-full max-w-sm flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className="pointer-events-auto flex items-start gap-2.5 rounded-lg border border-border bg-panel px-4 py-3 text-sm shadow-[0_8px_30px_rgba(0,0,0,0.12)]"
          >
            {t.kind === "success" ? (
              <CircleCheck className="mt-0.5 size-4 shrink-0 text-ok" />
            ) : (
              <CircleAlert className="mt-0.5 size-4 shrink-0 text-high" />
            )}
            <div className="min-w-0 break-words">{t.message}</div>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);

// ------------------------------------------------------------------ Form bits

export const inputClass =
  "h-9 w-full rounded-md border border-border bg-panel px-3 text-sm outline-none transition-colors placeholder:text-muted/70 hover:border-border-strong focus:border-fg focus:ring-2 focus:ring-fg/10 disabled:opacity-60";

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[13px] font-medium text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1.5 block text-[13px] text-muted">{hint}</span>}
    </label>
  );
}

// ------------------------------------------------------------------ People

export function Avatar({ login, className }: { login: string; className?: string }) {
  return <img src={`https://github.com/${login}.png?size=64`} alt="" loading="lazy" className={cx("shrink-0 rounded-full bg-subtle", className ?? "size-5")} />;
}

/** Who opened a pull request: avatar and login, marked when it's you. */
export function AuthorChip({ login, me, size = "sm" }: { login: string | null; me?: string | null; size?: "sm" | "md" }) {
  if (!login) return null;
  const mine = !!me && login.toLowerCase() === me.toLowerCase();
  return (
    <span
      title={mine ? "You opened this pull request" : `Opened by ${login}`}
      className={cx(
        "inline-flex max-w-full min-w-0 items-center gap-1.5 rounded-full border py-0.5 pr-2 pl-0.5 font-medium",
        size === "sm" ? "text-xs" : "text-[13px]",
        mine ? "border-accent/30 bg-accent-soft text-accent" : "border-border bg-panel text-fg",
      )}
    >
      <Avatar login={login} className={size === "sm" ? "size-4" : "size-5"} />
      <span className="truncate">{login}</span>
      {mine && <span className="font-normal opacity-80">(you)</span>}
    </span>
  );
}
