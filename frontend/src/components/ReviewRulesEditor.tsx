import { useState, type FormEvent } from "react";
import { api, type ReviewCategory, type ReviewRules } from "../api";
import { Button, ErrorBanner, Field, inputClass } from "./ui";

const categories: ReviewCategory[] = ["bug", "security", "performance", "error-handling", "maintainability", "testing", "other"];

export function ReviewRulesEditor({ endpoint, initial, onSaved }: {
  endpoint: string;
  initial: ReviewRules;
  onSaved: () => void;
}) {
  const [rules, setRules] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await api(endpoint, { method: "PATCH", body: { review_rules: rules } });
      onSaved();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={save} className="space-y-4">
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <Field label="Review instructions" hint="Add review priorities and project conventions. Security checks always apply.">
        <textarea className={inputClass} rows={4} maxLength={3000} value={rules.instructions}
          onChange={(event) => setRules({ ...rules, instructions: event.target.value })} />
      </Field>
      <Field label="Minimum severity">
        <select className={inputClass} value={rules.minimum_severity ?? ""}
          onChange={(event) => setRules({ ...rules, minimum_severity: (event.target.value || null) as ReviewRules["minimum_severity"] })}>
          <option value="">Inherit</option>
          <option value="low">Low</option>
          <option value="medium">Medium</option>
          <option value="high">High</option>
        </select>
      </Field>
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Finding categories</legend>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={rules.categories === null}
            onChange={(event) => setRules({ ...rules, categories: event.target.checked ? null : [...categories] })} />
          Inherit categories
        </label>
        {rules.categories !== null && (
          <div className="grid gap-2 sm:grid-cols-2">
            {categories.map((category) => (
              <label key={category} className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={category === "security" || rules.categories?.includes(category)}
                  disabled={category === "security"} onChange={(event) => {
                    const selected = rules.categories ?? [];
                    setRules({ ...rules, categories: event.target.checked
                      ? [...selected, category]
                      : selected.filter((item) => item !== category) });
                  }} />
                {category}
              </label>
            ))}
          </div>
        )}
      </fieldset>
      <div className="flex justify-end">
        <Button type="submit" size="sm" variant="primary" loading={saving}>Save review rules</Button>
      </div>
    </form>
  );
}
