import type { ReactNode } from "react";

/** Page title, one-paragraph purpose, page-level controls, and the quay rule underneath. */
export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-7">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div className="min-w-0 max-w-3xl">
          <h1 className="font-display text-page font-semibold tracking-tight text-navy-950">{title}</h1>
          <p className="mt-1.5 text-sm text-muted">{description}</p>
        </div>
        {actions && <div className="min-w-0 max-w-full">{actions}</div>}
      </div>
      <div className="quay-rule mt-5" aria-hidden="true" />
    </div>
  );
}
