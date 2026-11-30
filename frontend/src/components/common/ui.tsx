import { useEffect, useId, useRef, type ReactNode } from "react";
import { ApiError } from "../../services/apiClient";
import { Icon, type IconName } from "./Icon";

const BTN_BASE =
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-md text-sm font-medium transition-[background-color,border-color,color,box-shadow,transform] duration-150 active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50 disabled:active:translate-y-0";

export const btn = {
  primary: `${BTN_BASE} bg-navy-800 px-3.5 py-2 text-white shadow-[0_1px_0_rgb(255_255_255/0.08)_inset,0_1px_2px_rgb(10_29_48/0.25)] hover:bg-navy-900`,
  secondary: `${BTN_BASE} border border-line-strong bg-panel px-3.5 py-[7px] text-navy-900 hover:border-navy-300 hover:bg-navy-50`,
  ghost: `${BTN_BASE} px-2.5 py-1.5 text-navy-800 hover:bg-navy-50`,
  danger: `${BTN_BASE} border border-danger/40 bg-panel px-3.5 py-[7px] text-danger hover:border-danger/70 hover:bg-danger-bg`,
  link: "rounded-sm text-sm font-medium text-accent-700 underline-offset-2 hover:text-accent-600 hover:underline disabled:opacity-50",
};

export const inputCls =
  "w-full min-w-0 rounded-md border border-line-strong bg-panel px-3 py-[7px] text-sm text-ink shadow-[inset_0_1px_0_rgb(10_29_48/0.03)] transition-colors placeholder:text-steel-400 hover:border-navy-300 focus:border-accent-600 focus:outline-none focus:ring-2 focus:ring-accent-600/20 disabled:cursor-not-allowed disabled:bg-surface disabled:text-muted";

/** Inline busy indicator for buttons. */
export function Spinner({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <span className={`inline-block animate-spin rounded-full border-2 border-current border-r-transparent ${className}`} aria-hidden="true" />
  );
}

type NoticeTone = "info" | "warn" | "ok";
const NOTICE: Record<NoticeTone, { cls: string; icon: IconName; title: string }> = {
  info: { cls: "border-navy-200 bg-navy-50 [--edge:var(--color-navy-700)]", icon: "info", title: "text-navy-900" },
  warn: { cls: "border-warn/30 bg-warn-bg [--edge:var(--color-warn)]", icon: "warning", title: "text-warn" },
  ok: { cls: "border-ok/25 bg-ok-bg [--edge:var(--color-ok)]", icon: "check", title: "text-ok" },
};

/** Non-urgent message (not an ARIA alert): locked datasets, limitations, hints. */
export function Notice({ tone = "info", title, children, className = "" }: {
  tone?: NoticeTone; title?: string; children: ReactNode; className?: string;
}) {
  const n = NOTICE[tone];
  return (
    <div className={`flex gap-3 rounded-md border border-l-[3px] border-l-[var(--edge)] px-3.5 py-2.5 text-sm ${n.cls} ${className}`}>
      <Icon name={n.icon} className={`mt-px h-4 w-4 shrink-0 ${n.title}`} strokeWidth={2} />
      <div className="min-w-0">
        {title && <p className={`font-semibold ${n.title}`}>{title}</p>}
        <div className="text-ink">{children}</div>
      </div>
    </div>
  );
}

/** API error with the backend's explanation and field details (never a stack trace). */
export function ErrorBanner({ error, title = "The request failed" }: { error: unknown; title?: string }) {
  if (!error) return null;
  const apiError = error instanceof ApiError ? error : null;
  const message = apiError?.message ?? (error instanceof Error ? error.message : "Unexpected error");
  const details = apiError?.details ?? [];
  return (
    <div role="alert" className="flex gap-3 rounded-md border border-l-[3px] border-danger/30 border-l-danger bg-danger-bg px-3.5 py-3 text-sm">
      <Icon name="error" className="mt-px h-4 w-4 shrink-0 text-danger" strokeWidth={2} />
      <div className="min-w-0">
      <p className="font-semibold text-danger">{title}</p>
      <p className="mt-1 text-ink">{message}</p>
      {details.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-ink">
          {details.slice(0, 12).map((d, i) => (
            <li key={i}>
              {"loc" in d && Array.isArray(d.loc) ? <code className="font-mono">{(d.loc as unknown[]).filter((x) => x !== "body").join(".")}</code> : null}
              {"line" in d ? <>line {String(d.line)}: </> : null}
              {"code" in d && !("loc" in d) ? <code className="font-mono">{String(d.code)}: </code> : null}
              {" "}
              {String(d.msg ?? d.message ?? JSON.stringify(d))}
            </li>
          ))}
        </ul>
      )}
      {apiError?.requestId && <p className="mt-1.5 text-xs text-muted">Request id <span className="font-mono">{apiError.requestId}</span></p>}
      </div>
    </div>
  );
}

/** Accessible modal dialog (Escape closes, focus moves inside, aria-modal). */
export function Modal({ title, onClose, children, wide = false }: {
  title: string; onClose: () => void; children: ReactNode; wide?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const first = ref.current?.querySelector<HTMLElement>("input, select, textarea, button");
    first?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      previous?.focus?.();
    };
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex animate-fade items-start justify-center overflow-y-auto bg-navy-950/55 p-4 backdrop-blur-[2px] sm:p-6">
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId}
           className={`mt-6 w-full animate-pop sm:mt-12 ${wide ? "max-w-3xl" : "max-w-lg"} rounded-xl border border-navy-200 bg-panel shadow-[0_24px_64px_-20px_rgb(10_29_48/0.55)]`}>
        <div className="flex items-center justify-between gap-4 border-b border-line px-5 py-3.5">
          <h2 id={titleId} className="font-display text-title font-semibold text-navy-950">{title}</h2>
          <button type="button" onClick={onClose} aria-label="Close dialog"
                  className="-mr-1.5 rounded-md p-1.5 text-muted transition-colors hover:bg-navy-50 hover:text-navy-900">
            <Icon name="close" className="h-4 w-4" />
          </button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  );
}

export function Field({ label, hint, children, htmlFor }: { label: string; hint?: string; children: ReactNode; htmlFor: string }) {
  return (
    <div className="min-w-0">
      <label htmlFor={htmlFor} className="mb-1 block text-xs font-semibold text-navy-900">{label}</label>
      {children}
      {hint && <p className="mt-1 text-xs leading-snug text-muted">{hint}</p>}
    </div>
  );
}

export function NumberInput({ id, value, onChange, step = "any", min, max, disabled }: {
  id: string; value: number | ""; onChange: (v: number | "") => void; step?: string; min?: number; max?: number; disabled?: boolean;
}) {
  return (
    <input id={id} type="number" step={step} min={min} max={max} value={value} disabled={disabled}
           onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))} className={inputCls} />
  );
}

export interface TabDef {
  key: string;
  label: string;
}

export function Tabs({ tabs, active, onChange, label }: { tabs: TabDef[]; active: string; onChange: (k: string) => void; label: string }) {
  return (
    <div className="relative -mx-5 mb-4 overflow-x-auto border-b border-line px-5">
      <div role="tablist" aria-label={label} className="flex min-w-max gap-1">
        {tabs.map((t) => (
          <button key={t.key} role="tab" type="button" aria-selected={t.key === active} onClick={() => onChange(t.key)}
                  className={`-mb-px whitespace-nowrap border-b-[3px] px-3 pb-2 pt-1.5 text-sm transition-colors ${t.key === active ? "border-accent-600 font-semibold text-navy-950" : "border-transparent font-medium text-muted hover:border-navy-200 hover:text-navy-900"}`}>
            {t.label}
          </button>
        ))}
      </div>
    </div>
  );
}

export interface Column<T> {
  key: string;
  header: string;
  render?: (row: T) => ReactNode;
  sortable?: boolean;
  align?: "left" | "right";
}

/** Server-driven table: sorting and pagination are delegated to the API. */
export function DataTable<T extends { id?: number | string }>({
  caption, columns, rows, sort, onSort, total, limit, offset, onPage, empty, actions,
}: {
  caption: string;
  columns: Column<T>[];
  rows: T[];
  sort?: string;
  onSort?: (sort: string) => void;
  total?: number;
  limit?: number;
  offset?: number;
  onPage?: (offset: number) => void;
  empty?: ReactNode;
  actions?: (row: T) => ReactNode;
}) {
  const sortKey = sort?.replace(/^-/, "");
  const desc = sort?.startsWith("-");
  return (
    <div>
      <div className="relative overflow-x-auto rounded-md border border-line">
        <table className="w-full text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr className="border-b border-line bg-navy-50 text-left text-xs text-navy-800">
              {columns.map((c) => (
                <th key={c.key} scope="col" className={`whitespace-nowrap px-3 py-2 font-semibold ${c.align === "right" ? "text-right" : ""}`}
                    aria-sort={sortKey === c.key ? (desc ? "descending" : "ascending") : undefined}>
                  {c.sortable && onSort ? (
                    <button type="button" className={`inline-flex items-center gap-1 hover:text-navy-950 ${sortKey === c.key ? "text-navy-950" : ""}`}
                            onClick={() => onSort(sortKey === c.key && !desc ? `-${c.key}` : c.key)}>
                      {c.header}
                      <span aria-hidden="true" className={sortKey === c.key ? "text-accent-600" : "text-navy-200"}>{sortKey === c.key ? (desc ? "▼" : "▲") : "▲"}</span>
                    </button>
                  ) : c.header}
                </th>
              ))}
              {actions && <th scope="col" className="px-3 py-2 text-right font-semibold">Actions</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={row.id ?? i} className="border-b border-line/70 transition-colors last:border-0 hover:bg-accent-50/50">
                {columns.map((c) => (
                  <td key={c.key} className={`px-3 py-2 align-middle ${c.align === "right" ? "text-right tabular-nums" : ""}`}>
                    {c.render ? c.render(row) : String((row as Record<string, unknown>)[c.key] ?? "—")}
                  </td>
                ))}
                {actions && <td className="whitespace-nowrap px-3 py-2 text-right">{actions(row)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <div className="px-4 py-8">{empty ?? <p className="text-center text-sm text-muted">No rows.</p>}</div>}
      </div>
      {total !== undefined && limit !== undefined && offset !== undefined && onPage && total > limit && (
        <div className="mt-3 flex items-center justify-between text-xs text-muted">
          <span className="tabular-nums">{offset + 1}–{Math.min(offset + limit, total)} of {total}</span>
          <div className="flex gap-2">
            <button type="button" className={btn.secondary} disabled={offset === 0} onClick={() => onPage(Math.max(0, offset - limit))}>Previous</button>
            <button type="button" className={btn.secondary} disabled={offset + limit >= total} onClick={() => onPage(offset + limit)}>Next</button>
          </div>
        </div>
      )}
    </div>
  );
}

export function hours(h: number | null | undefined): string {
  return h === null || h === undefined ? "—" : `${h.toFixed(2)} h`;
}

export function utc(iso: string | null | undefined): string {
  return iso ? `${iso.slice(0, 16).replace("T", " ")} UTC` : "—";
}
