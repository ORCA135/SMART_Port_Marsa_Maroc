import type { ReactNode } from "react";
import { Icon } from "./Icon";

interface EmptyStateProps {
  title: string;
  description: ReactNode;
  action?: ReactNode;
}

/** Shown instead of fabricated numbers whenever no real result exists yet. */
export function EmptyState({ title, description, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-md border border-dashed border-line bg-surface/60 px-6 py-10 text-center">
      <Icon name="info" className="h-6 w-6 text-navy-600" />
      <p className="mt-3 text-sm font-semibold text-ink">{title}</p>
      <div className="mt-1 max-w-md text-sm text-muted">{description}</div>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
