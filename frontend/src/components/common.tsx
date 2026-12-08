import { ReactNode } from "react";
import { Tag } from "../api";

export const RATING_HELP =
  "Difficulty from 1 to 10. Easy is 1-3, Medium 4-7, Hard 8-10; inside each, a lower LeetCode " +
  "acceptance rate means a higher number. It's a rough guide, not an exact measure.";

export function Difficulty({ value, rating }: { value: string | null; rating?: number | null }) {
  if (!value && !rating) return null;
  const cls = value ? `diff diff-${value.toLowerCase()}` : "diff";
  return (
    <span className={cls} title={rating ? RATING_HELP : undefined}>
      {value}
      {rating ? <span className="rating"> · {rating}/10</span> : null}
    </span>
  );
}

export function Tags({ tags, max = 6 }: { tags: Tag[]; max?: number }) {
  const shown = tags.slice(0, max);
  return (
    <span className="tags">
      {shown.map((t) => (
        <span key={t.slug} className="tag">
          {t.name}
        </span>
      ))}
      {tags.length > max && <span className="tag muted">+{tags.length - max}</span>}
    </span>
  );
}

export function ErrorBox({ children, onClose }: { children: ReactNode; onClose?: () => void }) {
  if (!children) return null;
  return (
    <div className="error-box">
      <span>{children}</span>
      {onClose && (
        <button className="link" onClick={onClose}>
          dismiss
        </button>
      )}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="spinner-wrap">
      <span className="spinner" />
      {label && <span>{label}</span>}
    </span>
  );
}

export function StatusPill({ status }: { status: string }) {
  return <span className={`pill pill-${status}`}>{status === "solved" ? "solved" : "in progress"}</span>;
}

export function num(n: string | null) {
  return n ? `${n}.` : "";
}
