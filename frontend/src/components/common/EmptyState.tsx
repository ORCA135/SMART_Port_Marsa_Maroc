import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

interface EmptyStateProps {
  title: string;
  description: ReactNode;
  action?: ReactNode;
  icon?: IconName;
}

/** Shown instead of fabricated numbers whenever no real result exists yet. */
export function EmptyState({ title, description, action, icon = "anchor" }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-line-strong bg-navy-50/70 px-6 py-10 text-center">
      <span className="flex h-11 w-11 items-center justify-center rounded-full bg-panel text-navy-700 ring-1 ring-line">
        <Icon name={icon} className="h-5 w-5" />
      </span>
      <p className="mt-3 font-display text-title font-semibold text-navy-950">{title}</p>
      <div className="mt-1 max-w-md text-sm text-muted">{description}</div>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Placeholder blocks while data loads, shaped like the content (announced once to assistive tech). */
export function Skeleton({ label, rows = 3, className = "" }: { label: string; rows?: number; className?: string }) {
  return (
    <div role="status" className={`space-y-2.5 ${className}`}>
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="skeleton h-4" style={{ width: `${92 - ((i * 17) % 40)}%` }} aria-hidden="true" />
      ))}
    </div>
  );
}
