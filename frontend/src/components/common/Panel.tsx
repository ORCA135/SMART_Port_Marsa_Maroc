import { useId, type ReactNode } from "react";

interface PanelProps {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  /** primary = the main subject of the page (one per page), raised with a navy quay edge. */
  tone?: "default" | "primary";
  /** Removes the body padding (full-bleed tables and charts). */
  flush?: boolean;
}

/** Content section. Headings are real <h2>s, and the section is a labelled region. */
export function Panel({ title, subtitle, actions, children, className = "", tone = "default", flush = false }: PanelProps) {
  const id = useId();
  const primary = tone === "primary";
  return (
    <section
      aria-labelledby={id}
      className={`relative min-w-0 rounded-lg border bg-panel ${
        primary ? "border-navy-200 shadow-raised" : "border-line shadow-panel"
      } ${className}`}
    >
      {primary && <span className="absolute inset-x-0 top-0 h-[3px] rounded-t-lg bg-navy-800" aria-hidden="true" />}
      <header className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-5 pt-4 pb-3">
        <div className="min-w-0">
          <h2 id={id} className="font-display text-title font-semibold text-navy-950">{title}</h2>
          {subtitle && <p className="mt-0.5 max-w-[78ch] text-xs text-muted">{subtitle}</p>}
        </div>
        {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
      </header>
      <div className={flush ? "pb-2" : "px-5 pb-5"}>{children}</div>
    </section>
  );
}

/** Small heading inside a panel. */
export function SubHeading({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <h3 className={`mb-2 text-xs font-semibold text-navy-800 ${className}`}>{children}</h3>;
}
