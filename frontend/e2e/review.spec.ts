import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const permissions = ["view", "triage", "post"];
const project = { id: 1, name: "Example", require_own_github: false, permissions };
const sha = "a".repeat(40);

test("presents a sign-in gate and preserves the return URL", async ({ page }) => {
  await page.route("**/api/me", (route) => route.fulfill({ status: 401, json: { detail: "Sign in" } }));
  await page.route("**/api/auth/config", (route) => route.fulfill({
    json: { enabled: true, providers: [{ id: "google", name: "Google" }], github_connect: false },
  }));
  await page.goto("/pulls/7");
  await expect(page.getByText("Sign in to continue")).toBeVisible();
  const signIn = page.getByRole("link", { name: /Google/ });
  await expect(signIn).toBeVisible();
  expect(decodeURIComponent((await signIn.getAttribute("href"))!)).toContain("/pulls/7");
});

test("requests a review and submits an explicit finding decision", async ({ page }) => {
  let status = "pending";
  let review = "done";
  let turns: object[] = [];
  let note = "";
  let proposals: { applied_sha: string | null; follow_up_number: number | null }[] = [];
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/me") return route.fulfill({ json: {
      auth_enabled: false,
      user: { id: 1, name: "Reviewer", github_login: null },
      service_github_user: "reviewer", projects: [project],
    } });
    if (path === "/api/status") return route.fulfill({ json: { gh_user: "reviewer", queued: 0 } });
    if (path === "/api/prs/7/description-draft") {
      return route.fulfill({ json: { markdown: "## Scope\n\nAccept empty input" } });
    }
    if (path === "/api/prs/7/private-note") {
      if (request.method() === "PUT") note = request.postDataJSON().body;
      return route.fulfill({ json: { body: note } });
    }
    if (path === "/api/prs/7/fix-proposals") {
      if (request.method() === "GET") return route.fulfill({ json: proposals });
      expect(request.postDataJSON()).toEqual({ finding_ids: [8] });
      const proposal = {
        id: "proposal", head_sha: sha, patch: "-old\n+new", branch: "pr-review-desk/fix-example",
        applied_sha: null, rolled_back: 0, follow_up_number: null,
      };
      proposals = [proposal];
      return route.fulfill({ json: proposal });
    }
    if (path === "/api/prs/7/fix-proposals/proposal/apply") {
      expect(request.postDataJSON()).toEqual({ confirmed: true });
      proposals[0].applied_sha = sha;
      return route.fulfill({ json: proposals[0] });
    }
    if (path === "/api/prs/7/fix-proposals/proposal/follow-up") {
      expect(request.postDataJSON()).toEqual({ confirmed: true });
      proposals[0].follow_up_number = 99;
      return route.fulfill({ json: proposals[0] });
    }
    if (path === "/api/prs/7/chat") {
      if (request.method() === "GET") return route.fulfill({ json: turns });
      expect(request.method()).toBe("POST");
      expect(request.postDataJSON()).toEqual({ question: "What changed?" });
      const turn = { id: 1, head_sha: sha, question: "What changed?", answer: "The parser handles empty input." };
      turns = [turn];
      return route.fulfill({ json: turn });
    }
    if (path === "/api/prs/7/files") return route.fulfill({ json: {
      head_sha: sha, has_next: false,
      files: [{ path: "parser.py", status: "modified", patch: "@@ -1 +1,2 @@\n pass\n+return None" }],
    } });
    if (path === "/api/prs/7/seen") return route.fulfill({ json: {} });
    if (path === "/api/prs/7/review") {
      expect(request.method()).toBe("POST");
      review = "queued";
      return route.fulfill({ json: {} });
    }
    if (path === "/api/findings/8/accept") {
      expect(request.method()).toBe("POST");
      status = "posted";
      return route.fulfill({ json: {} });
    }
    if (path === "/api/prs/7") return route.fulfill({ json: {
      pr: {
        id: 7, number: 24, title: "Improve parsing", full_name: "example/tool",
        state: "open", author: "contributor", url: "https://github.com/example/tool/pull/24",
        head_ref: "parse", base_ref: "main", head_sha: sha, review_status: review,
        approved_by: [], changes_requested_by: [],
      },
      project, permissions, activity: [], chat_enabled: true, fix_proposals_enabled: true,
      related_pull_requests: [{ id: 11, number: 25, title: "Related PR", overlap_count: 1, paths: ["src/parser.py"] }],
      reviews: [{
        id: 1, status: "done", head_sha: sha, summary: "The parser accepts empty input.",
        verification: { status: "done", checked: 2, withheld: 1 },
        qa_plan: [{
          category: "Regression", scenario: "Upgrade a representative database.",
          setup: "Restore a test database from the previous release.",
          steps: ["Run the upgrade.", "Open a record created before the upgrade."],
          expected: "Existing records remain readable.", paths: ["app/db.py"],
        }],
        jira_assessment: {
          issues: [{ key: "APP-12", status: "missing", criteria: "" }],
          assessment: null,
        },
        impact: {
          file_count: 1, component_count: 1, components: [{ name: "app", files: 1 }],
          signals: [{ label: "Data and migrations", paths: ["app/db.py"] }],
          python_test_imports: { limited: false, modules: ["app/db.py"], references: [{ path: "tests/test_db.py", line: 3, changed_path: "app/db.py" }] },
          python_imports: { limited: false, references: [{ path: "app/report.py", line: 6, changed_path: "app/db.py" }] },
          documentation_drift: [{ path: "docs/upgrade.md", line: 3, changed_path: "app/db.py", reference: "app/db.py" }],
        },
      }],
      findings: [{
        id: 8, title: "Handle empty input", body: "Cover the empty case.", status, lifecycle: "persistent",
        severity: "medium", path: "parser.py", line: 2, in_diff: 1, head_sha: sha, suggestion: "if not value:\n    return None",
        comment_url: status === "posted" ? "https://github.com/example/tool/pull/24#discussion_r1" : null,
      }],
    } });
    return route.fulfill({ status: 404, json: { detail: "Unexpected test route" } });
  });
  await page.goto("/pulls/7");
  await expect(page.getByRole("heading", { name: /Improve parsing/ })).toBeVisible();
  await page.getByRole("radio", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("radio", { name: "Light" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect(page.getByText("Verification checked 2 findings and withheld 1.")).toBeVisible();
  const impact = page.getByText("Change impact", { exact: true });
  await impact.click();
  await expect(page.getByText("Changed areas from the diff")).toBeVisible();
  await expect(page.getByText("Potential impact based on paths")).toBeVisible();
  await expect(page.getByText("Direct Python imports in unchanged files")).toBeVisible();
  await expect(page.getByText("app/report.py:6")).toBeVisible();
  await expect(page.getByText("tests/test_db.py:3")).toBeVisible();
  await expect(page.getByText("docs/upgrade.md:3")).toBeVisible();
  await expect(page.getByText("Potential impact based on paths").locator("..").getByText("app/db.py", { exact: true })).toBeVisible();
  await page.getByText("Jira acceptance criteria", { exact: true }).click();
  await expect(page.getByText("APP-12", { exact: true })).toBeVisible();
  await expect(page.getByText("No acceptance criteria found.")).toBeVisible();
  const qaPlan = page.getByText("Proposed QA test plan", { exact: true });
  await qaPlan.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(/These tests have not been run/)).toBeVisible();
  await expect(page.getByText(/Existing records remain readable/)).toBeVisible();
  const plan = qaPlan.locator("..");
  await expect(plan.getByText("Run the upgrade.", { exact: true })).toBeVisible();
  await expect(plan.getByText("app/db.py", { exact: true })).toBeHidden();
  await plan.getByText("Technical references", { exact: true }).click();
  await expect(plan.getByText("app/db.py", { exact: true })).toBeVisible();
  const desktop = page.viewportSize()!;
  await page.getByRole("radio", { name: "Dark" }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(plan.getByText("Run the upgrade.", { exact: true })).toBeVisible();
  expect(await plan.evaluate((element) => element.scrollWidth)).toBeLessThanOrEqual(
    await plan.evaluate((element) => element.clientWidth),
  );
  await page.setViewportSize(desktop);
  await page.getByRole("radio", { name: "Light" }).click();
  await page.getByText("Overlapping pull requests", { exact: true }).click();
  await expect(page.getByRole("link", { name: "#25 Related PR" })).toHaveAttribute("href", "/pulls/11");
  await expect(page.getByText(/1 shared path.*src\/parser.py/)).toBeVisible();
  const diff = page.getByRole("button", { name: /changed files/ });
  await expect(diff).toHaveAttribute("aria-expanded", "false");
  await diff.focus();
  await page.keyboard.press("Enter");
  const patch = page.getByRole("region", { name: "Diff for parser.py" });
  await expect(patch.getByText("Handle empty input")).toBeVisible();
  await expect(page.getByText(/Also found in the previous review/)).toBeVisible();
  await expect(patch.locator(".hljs-keyword").filter({ hasText: "return" })).toContainText("return");
  await expect(diff).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("main")).toBeVisible();
  const result = await new AxeBuilder({ page }).include("main").withTags(["wcag2a"]).analyze();
  expect(result.violations.map(({ id }) => id)).toEqual([]);

  const draftToggle = page.getByText("PR description draft", { exact: true });
  await draftToggle.click();
  const draft = page.getByRole("textbox", { name: "Markdown draft" });
  await expect(draft).toHaveValue(/Accept empty input/);
  await draftToggle.click();
  await expect(draft).toBeHidden();

  await page.getByText("Private review note", { exact: true }).click();
  const noteField = page.getByRole("textbox", { name: "Private review note text" });
  await noteField.fill("Check the rollback procedure");
  await page.getByRole("button", { name: "Save note" }).click();
  await expect(page.getByText("Private note saved")).toBeVisible();
  expect(note).toBe("Check the rollback procedure");

  await page.getByRole("button", { name: "Fix proposals", exact: true }).click();
  await page.getByRole("checkbox", { name: /parser.py:2/ }).check();
  await page.getByRole("button", { name: "Preview selected fixes" }).click();
  await page.getByText("pr-review-desk/fix-example · Preview").click();
  await expect(page.getByLabel("Proposed diff")).toContainText("+new");
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Approve and create branch" }).click();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Approve and open follow-up PR" }).click();
  await expect(page.getByRole("link", { name: "Open follow-up PR" }))
    .toHaveAttribute("href", "https://github.com/example/tool/pull/99");

  await page.getByRole("button", { name: "Ask about this PR" }).click();
  await page.getByLabel("Question", { exact: true }).fill("What changed?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const answer = page.getByText("The parser handles empty input.");
  await expect(answer).toBeVisible();
  await page.getByRole("radio", { name: "Dark" }).click();
  await page.setViewportSize({ width: 390, height: 840 });
  await expect(answer).toBeVisible();
  await expect(page.locator("html")).toHaveCSS("color-scheme", "dark");

  await page.getByRole("button", { name: "Re-review" }).click();
  await expect(page.getByText("Review queued", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Accept & post" }).click();
  await expect(page.getByText("Comment posted to GitHub")).toBeVisible();
  await page.getByRole("button", { name: "Posted 1" }).click();
  await expect(page.getByRole("heading", { name: "Handle empty input" })).toBeVisible();
});

for (const [theme, width] of [["light", 1280], ["dark", 390]] as const) {
  test(`saves repository review rules in ${theme} mode`, async ({ page }) => {
    await page.setViewportSize({ width, height: 840 });
    await page.emulateMedia({ colorScheme: theme });
    const settings = { instructions: "", minimum_severity: null, categories: null };
    await page.route("**/api/**", async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path === "/api/me") return route.fulfill({ json: {
        auth_enabled: false,
        user: { id: 1, name: "Reviewer" },
        service_github_user: "reviewer", projects: [{ ...project, permissions: ["view", "manage"] }],
      } });
      if (path === "/api/status") return route.fulfill({ json: { gh_user: "reviewer", queued: 0 } });
      if (path === "/api/repos") return route.fulfill({ json: [{
        id: 2, project_id: 1, full_name: "example/tool", review_rules: settings,
        open_prs: 0, pending_findings: 0, posted_findings: 0, enabled: 1,
      }] });
      if (path === "/api/repos/2") {
        expect(request.method()).toBe("PATCH");
        expect(request.postDataJSON()).toEqual({
          review_rules: { ...settings, instructions: "Check API contracts.", minimum_severity: "high" },
        });
        return route.fulfill({ json: {} });
      }
      return route.fulfill({ status: 404, json: { detail: "Unexpected test route" } });
    });
    await page.goto("/repos");
    const button = page.getByRole("button", { name: "Review rules", exact: true });
    await button.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(page.locator("html")).toHaveCSS("color-scheme", theme);
    await dialog.getByLabel("Review instructions").fill("Check API contracts.");
    await dialog.getByLabel("Minimum severity").selectOption("high");
    await dialog.getByRole("button", { name: "Save review rules" }).click();
    await expect(page.getByText("Review rules saved")).toBeVisible();
    await expect(dialog).toBeHidden();
  });
}

test("paginates the pull request inbox and resets the page when filters change", async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/me") return route.fulfill({ json: {
      auth_enabled: false, user: { id: 1, name: "Reviewer" },
      service_github_user: "reviewer", projects: [project],
    } });
    if (url.pathname === "/api/status") return route.fulfill({ json: { gh_user: "reviewer", queued: 0 } });
    if (url.pathname === "/api/repos") return route.fulfill({ json: [{ id: 3, full_name: "example/tool" }] });
    if (url.pathname === "/api/history") return route.fulfill({ json: [] });
    if (url.pathname === "/api/repos/3/historical-candidates") {
      expect(url.searchParams.getAll("paths")).toEqual(["src/parser.py"]);
      return route.fulfill({ json: [{
        id: 34, number: 31, title: "Change parser defaults", head_sha: sha,
        merged_at: "2026-11-30", paths: ["src/parser.py"],
      }] });
    }
    if (url.pathname === "/api/prs") {
      const current = Number(url.searchParams.get("page"));
      const term = url.searchParams.get("q");
      return route.fulfill({ json: {
        page: current, has_next: current === 1 && !term, authors: [{ author: "contributor", count: 2 }],
        items: [{
          id: current, number: current, title: term ? "Matching result" : `Inbox item ${current}`,
          full_name: "example/tool", state: "open", author: "contributor",
          review_status: "done", approved_by: [], changes_requested_by: [],
          new_activity: 0, new_review: 0, pending_high: 0, pending_medium: 0, pending_low: 0,
        }],
      } });
    }
    return route.fulfill({ status: 404, json: { detail: "Unexpected test route" } });
  });
  await page.goto("/pulls");
  await expect(page.getByText("Inbox item 1")).toBeVisible();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(page.getByText("Inbox item 2")).toBeVisible();
  await expect(page).toHaveURL(/page=2/);
  await page.getByRole("textbox", { name: "Search pull requests" }).fill("matching");
  await expect(page.getByText("Matching result")).toBeVisible();
  await expect(page).toHaveURL(/q=matching/);
  await expect(page).not.toHaveURL(/page=2/);
  await page.getByRole("combobox", { name: "Sort pull requests" }).selectOption("risk");
  await page.getByRole("textbox", { name: "Inbox view name" }).fill("Risk queue");
  await page.getByRole("button", { name: "Save view" }).click();
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  await expect(page.getByText("Inbox item 1")).toBeVisible();
  await page.reload();
  await page.getByRole("combobox", { name: "Saved inbox view" }).selectOption("Risk queue");
  await page.getByRole("button", { name: "Apply view" }).click();
  await expect(page).toHaveURL(/sort=risk/);
  await expect(page.getByText("Matching result")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 840 });
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(page.getByRole("combobox", { name: "Sort pull requests" })).toBeVisible();
  await page.goto("/history");
  await page.getByText("Investigate a regression", { exact: true }).press("Enter");
  await page.getByRole("combobox", { name: "Repository" }).selectOption("3");
  await page.getByRole("textbox", { name: /Affected files/ }).fill("src/parser.py");
  await page.getByRole("button", { name: "Find candidate PRs" }).click();
  await expect(page.getByRole("link", { name: "#31 Change parser defaults" })).toHaveAttribute("href", "/pulls/34");
});

test("opens a GitLab review with local triage and no GitHub write controls", async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/me") return route.fulfill({ json: {
      auth_enabled: false, user: { id: 1, name: "Reviewer" },
      service_github_user: "reviewer", projects: [project],
    } });
    if (path === "/api/status") return route.fulfill({ json: { gh_user: "reviewer", queued: 0 } });
    if (path === "/api/prs/7/seen") return route.fulfill({ json: {} });
    if (path === "/api/prs/7") return route.fulfill({ json: {
      pr: {
        id: 7, number: 3, title: "Read-only review", full_name: "gitlab.com/example/tool", provider: "gitlab",
        state: "open", author: "contributor", url: "https://gitlab.com/example/tool/-/merge_requests/3",
        head_ref: "fix", base_ref: "main", head_sha: sha, review_status: "done",
        approved_by: [], changes_requested_by: [],
      },
      project, permissions: ["view", "triage"], reviews: [], activity: [],
      findings: [{
        id: 8, title: "Handle empty input", body: "Cover the empty case.", status: "pending",
        severity: "medium", path: "parser.py", line: 2, in_diff: 1, head_sha: sha,
      }],
    } });
    if (path === "/api/prs/7/files") return route.fulfill({ json: {
      head_sha: sha, has_next: false,
      files: [{ path: "parser.py", status: "modified", patch: "@@ -1 +1,2 @@\n pass\n+return None" }],
    } });
    return route.fulfill({ status: 404, json: { detail: "Unexpected test route" } });
  });
  await page.goto("/pulls/7");
  await expect(page.getByRole("link", { name: "GitLab", exact: true })).toHaveAttribute("href", /gitlab.com/);
  await expect(page.getByRole("button", { name: "Decline", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept & post" })).toHaveCount(0);
  await page.getByRole("button", { name: "Show changed files" }).click();
  await expect(page.getByRole("region", { name: "Diff for parser.py" }).getByText("Handle empty input")).toBeVisible();
});
