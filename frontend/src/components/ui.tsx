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

const BUTTON_VARIANTS = {
  primary: "bg-accent text-white hover:brightness-110 shadow-sm",
  secondary: "bg-panel text-fg border border-border hover:bg-subtle shadow-sm",
  ghost: "text-muted hover:text-fg hover:bg-subtle",
  danger: "bg-panel text-high border border-border hover:bg-high-soft hover:border-high/40",
  success: "bg-ok text-white hover:brightness-110 shadow-sm",
};

export function Button({ variant = "secondary", size = "md", loading, icon, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition whitespace-nowrap",
        "disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
        size === "sm" ? "h-8 px-2.5 text-[13px]" : "h-9 px-3.5 text-sm",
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
  return <div className={cx("rounded-xl border border-border bg-panel shadow-[0_1px_2px_rgba(16,24,40,0.04)]", className)}>{children}</div>;
}

export function CardHeader({ title, description, action }: { title: ReactNode; description?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
      <div className="min-w-0">
        <h2 className="text-[15px] font-semibold">{title}</h2>
        {description && <p className="mt-0.5 text-[13px] text-muted">{description}</p>}
      </div>
      {action}
    </div>
  );
}

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-[22px] font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function EmptyState({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <div className="mb-3 flex size-11 items-center justify-center rounded-full bg-subtle text-muted">{icon}</div>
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
    <div className="mb-4 flex items-start gap-2 rounded-lg border border-high/30 bg-high-soft px-3.5 py-2.5 text-sm text-high">
      <CircleAlert className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 break-words">{children}</div>
    </div>
  );
}

// ------------------------------------------------------------------ Badges

export function Badge({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <span className={cx("inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium whitespace-nowrap", className)}>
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
            "inline-flex min-w-7 items-center justify-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-semibold tabular-nums",
            n ? SEVERITY_STYLES[sev] : "bg-subtle text-muted/60",
          )}
        >
          {sev[0].toUpperCase()} {n}
        </span>
      ))}
    </div>
  );
}

const REVIEW_STATUS: Record<ReviewStatus, { label: string; className: string }> = {
  new: { label: "New", className: "bg-subtle text-muted" },
  queued: { label: "Queued", className: "bg-subtle text-fg" },
  reviewing: { label: "Reviewing", className: "bg-accent-soft text-accent" },
  done: { label: "Reviewed", className: "bg-ok-soft text-ok" },
  failed: { label: "Failed", className: "bg-high-soft text-high" },
  skipped: { label: "Not reviewed", className: "bg-subtle text-muted" },
};

export function ReviewStatusBadge({ status }: { status: ReviewStatus }) {
  const s = REVIEW_STATUS[status];
  return (
    <Badge className={s.className}>
      {status === "reviewing" && <LoaderCircle className="size-3 animate-spin" />}
      {s.label}
    </Badge>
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
        "relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition disabled:opacity-50",
        checked ? "bg-accent" : "bg-border",
      )}
    >
      <span className={cx("inline-block size-4 rounded-full bg-white shadow transition", checked ? "translate-x-4.5" : "translate-x-0.5")} />
    </button>
  );
}

// ------------------------------------------------------------------ Modal

export function Modal({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-[2px]" onMouseDown={onClose}>
      <div className="w-full max-w-md rounded-xl border border-border bg-panel shadow-xl" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
          <h2 className="font-semibold">{title}</h2>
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
            className="pointer-events-auto flex items-start gap-2.5 rounded-lg border border-border bg-panel px-4 py-3 text-sm shadow-lg"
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
  "h-9 w-full rounded-lg border border-border bg-panel px-3 text-sm outline-none transition placeholder:text-muted/70 focus:border-accent focus:ring-3 focus:ring-accent/15";

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium">{label}</span>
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
        mine ? "border-accent/30 bg-accent-soft text-accent" : "border-border bg-subtle text-fg",
      )}
    >
      <Avatar login={login} className={size === "sm" ? "size-4" : "size-5"} />
      <span className="truncate">{login}</span>
      {mine && <span className="font-normal opacity-80">(you)</span>}
    </span>
  );
}
