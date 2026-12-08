import { ReactNode } from "react";
import { Tag } from "../api";

export function Difficulty({ value }: { value: string | null }) {
  if (!value) return null;
  return <span className={`diff diff-${value.toLowerCase()}`}>{value}</span>;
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
