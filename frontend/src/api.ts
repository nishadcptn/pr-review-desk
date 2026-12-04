import { useCallback, useEffect, useRef, useState } from "react";

export type Severity = "high" | "medium" | "low";
export type ReviewStatus = "new" | "queued" | "reviewing" | "done" | "failed" | "skipped";
export type FindingStatus = "pending" | "posted" | "declined" | "outdated";

export type Role = "viewer" | "reviewer" | "approver" | "admin";
export type Permission = "view" | "triage" | "post" | "approve" | "manage";

export interface Me {
  auth_enabled: boolean;
  user: { id: number; email: string; name: string; avatar_url: string | null; is_admin: boolean; github_login: string | null; can_post_as_self: boolean };
  projects: { id: number; name: string; paused: number; role: Role | null; permissions: Permission[] }[];
  github_connect: boolean;
  service_github_user: string | null;
}

export interface AuthConfig {
  enabled: boolean;
  providers: { id: string; name: string }[];
  github_connect: boolean;
}

export type ReviewCategory = "bug" | "security" | "performance" | "error-handling" | "maintainability" | "testing" | "other";

export interface ReviewRules {
  instructions: string;
  minimum_severity: Severity | null;
  categories: ReviewCategory[] | null;
}

export interface Project {
  id: number;
  name: string;
  description: string;
  paused: number;
  auto_review: number;
  roles_enabled: number;
  require_own_github: number;
  model: string | null;
  effort: string | null;
  review_drafts: number | null;
  review_rules: ReviewRules;
  created_at: string;
  repos: number;
  open_prs: number;
  pending: number;
  members: number;
  role: Role | null;
  permissions: Permission[];
}

export interface Member {
  id: number;
  email: string;
  name: string | null;
  avatar_url: string | null;
  github_login: string | null;
  disabled: number;
  role: Role;
}

export interface UserRow {
  id: number;
  email: string;
  name: string | null;
  avatar_url: string | null;
  is_admin: number;
  disabled: number;
  created_at: string;
  last_login_at: string | null;
  github_login: string | null;
  github_connected: number;
  projects?: { role: Role; project_id: number; project_name: string }[];
}

export interface AuditEntry {
  id: number;
  at: string;
  user_id: number | null;
  actor: string;
  action: string;
  project_id: number | null;
  project_name: string | null;
  pr_id: number | null;
  pr_number: number | null;
  full_name: string | null;
  finding_id: number | null;
  detail: Record<string, unknown> | null;
}

export type SourceProvider = "github" | "gitlab" | "bitbucket";

export interface Repo {
  provider?: SourceProvider;
  id: number;
  project_id: number;
  project_name: string;
  full_name: string;
  review_rules: ReviewRules;
  enabled: number;
  review_existing: number;
  added_at: string;
  last_polled_at: string | null;
  last_error: string | null;
  open_prs: number;
  pending_findings: number;
  posted_findings: number;
}

export interface PendingCounts {
  pending_high: number;
  pending_medium: number;
  pending_low: number;
  posted_count: number;
  declined_count: number;
}

export interface PullRequest extends PendingCounts {
  merge_risk?: MergeRisk | null;
  provider?: SourceProvider;
  id: number;
  repo_id: number;
  project_id: number;
  full_name: string;
  number: number;
  title: string;
  author: string | null;
  url: string;
  base_ref: string;
  head_ref: string;
  head_sha: string;
  is_draft: number;
  state: "open" | "closed";
  created_at: string;
  updated_at: string;
  review_status: ReviewStatus;
  reviewed_sha: string | null;
  review_decision: "APPROVED" | "CHANGES_REQUESTED" | "REVIEW_REQUIRED" | null;
  approved_by: string[];
  changes_requested_by: string[];
  merged: number;
  merged_by: string | null;
  merged_at: string | null;
  closed_at: string | null;
  last_activity_at: string | null;
  last_viewed_at: string | null;
  /** Comments and reviews by other people since you last opened the PR. */
  new_activity: number;
  /** A review finished after you last opened the PR. */
  new_review: number;
}

export interface Activity {
  id: number;
  kind: "review" | "comment" | "review_comment";
  author: string;
  is_mine?: number;
  is_bot: number;
  state: "APPROVED" | "CHANGES_REQUESTED" | "COMMENTED" | "DISMISSED" | null;
  body: string;
  path: string | null;
  line: number | null;
  url: string | null;
  reply_to_mine: number;
  thread_resolved?: number;
  created_at: string;
  is_new: number;
}

export interface Finding {
  id: number;
  pr_id: number;
  review_id: number;
  head_sha: string;
  severity: Severity;
  category: string | null;
  path: string | null;
  line: number | null;
  title: string;
  body: string;
  suggestion: string | null;
  in_diff: number;
  status: FindingStatus;
  lifecycle?: "new" | "persistent" | "resolved" | null;
  previous_finding_id?: number | null;
  feedback_decision?: "accepted" | "rejected" | "dismissed" | "restored" | null;
  posted_body: string | null;
  comment_url: string | null;
  error: string | null;
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
  posted_as: string | null;
  draft_comment: string | null;
}

export interface MergeRisk {
  level: "elevated" | "standard";
  reasons: string[];
}

export interface ReviewImpact {
  merge_risk?: MergeRisk;
  file_count: number;
  component_count: number;
  components: { name: string; files: number }[];
  signals: { label: string; paths: string[] }[];
  documentation_drift?: { path: string; line: number; changed_path: string; reference: string }[];
  python_test_imports?: { limited: boolean; modules: string[]; references: { path: string; line: number; changed_path: string }[] };
  python_imports?: { limited: boolean; references: { path: string; line: number; changed_path: string }[] };
}

export interface JiraAssessment {
  issues: { key: string; criteria: string; status: "available" | "missing" | "unavailable" }[];
  assessment: string | null;
}

export interface QaCheck {
  category: string;
  scenario: string;
  setup?: string;
  steps?: string[];
  expected: string;
  paths: string[];
}

export interface Review {
  id: number;
  impact?: ReviewImpact | null;
  jira_assessment?: JiraAssessment | null;
  qa_plan?: QaCheck[] | null;
  verification?: { status: "done" | "unavailable" | "skipped_large_diff"; checked: number; withheld: number } | null;
  pr_id: number;
  head_sha: string | null;
  status: "running" | "done" | "failed";
  summary: string | null;
  error: string | null;
  finding_count: number | null;
  cost_usd: number | null;
  duration_ms: number | null;
  claude_auth: "login" | "api_key" | null;
  started_at: string;
  finished_at: string | null;
}

export interface Status {
  gh_user: string | null;
  gh_error: string | null;
  claude_bin: string | null;
  claude_auth: "login" | "api_key" | "auto";
  data_dir: string | null;
  last_poll_at: string | null;
  polling: boolean;
  current_review: { id: number; number: number; title: string; full_name: string } | null;
  queued: number;
  prs_with_new_activity: number;
}

export interface DailyStats {
  day: string;
  reviews: number;
  failed: number;
  findings: number;
  cost: number;
}

export interface RepoStats {
  id: number;
  full_name: string;
  open_prs: number;
  pending: number;
  posted: number;
}

export interface Overview {
  totals: PendingCounts & { repos: number; open_prs: number; cost_7d: number; reviews_7d: number };
  attention: (PendingCounts & { id: number; number: number; title: string; author: string; updated_at: string; full_name: string; new_review: number })[];
  queue: { id: number; number: number; title: string; review_status: ReviewStatus; full_name: string }[];
  recent_reviews: (Review & { pr_id: number; number: number; title: string; author: string; full_name: string; is_new: number })[];
  recent_activity: (Activity & { pr_id: number; number: number; title: string; full_name: string })[];
  more: { attention: boolean; reviews: boolean; activity: boolean };
  charts: { daily: DailyStats[]; severity: Partial<Record<Severity, number>>; by_repo: RepoStats[] };
}

export interface HistoryItem {
  id: number;
  severity: Severity;
  category: string | null;
  path: string | null;
  line: number | null;
  title: string;
  status: "posted" | "declined";
  comment_url: string | null;
  decided_at: string;
  decided_by: string | null;
  posted_as: string | null;
  pr_id: number;
  number: number;
  pr_title: string;
  full_name: string;
}

export interface Settings {
  poll_interval_seconds: number;
  model: string;
  effort: string;
  review_drafts: boolean;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

/** Fired when the session has ended, so the app can show the sign-in page. */
export const SIGNED_OUT_EVENT = "prr:signed-out";

/** Adds `project_id` to an API path when a project is selected. */
export function withProject(path: string, projectId: number | null): string {
  if (projectId == null) return path;
  return `${path}${path.includes("?") ? "&" : "?"}project_id=${projectId}`;
}

export async function api<T>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: init?.method ?? "GET",
    // The server refuses changes without X-PR-Reviewer, so other web pages can't make them.
    headers: { "X-PR-Reviewer": "1", ...(init?.body !== undefined ? { "Content-Type": "application/json" } : {}) },
    body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail)) message = data.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* not JSON */
    }
    if (res.status === 401 && !path.startsWith("/me")) window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
    throw new ApiError(message, res.status);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

/** Fetch a resource and keep it fresh by polling. With keepPrevious, the old data stays on screen while a new path loads. */
export function useApi<T>(path: string | null, intervalMs = 5000, keepPrevious = false) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pathRef = useRef(path);
  pathRef.current = path;

  const reload = useCallback(async () => {
    const current = pathRef.current;
    if (!current) return;
    try {
      const result = await api<T>(current);
      if (pathRef.current === current) {
        setData(result);
        setError(null);
      }
    } catch (e) {
      if (pathRef.current === current) setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    if (!keepPrevious) setData(null);
    reload();
    if (!intervalMs) return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") reload();
    }, intervalMs);
    return () => clearInterval(timer);
  }, [path, intervalMs, reload, keepPrevious]);

  return { data, error, reload, setData };
}
