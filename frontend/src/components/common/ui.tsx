import { useEffect, useId, useRef, type ReactNode } from "react";
import { ApiError } from "../../services/apiClient";

export const btn = {
  primary:
    "inline-flex items-center gap-1.5 rounded-md bg-navy-800 px-3 py-1.5 text-sm font-medium text-white hover:bg-navy-700 disabled:cursor-not-allowed disabled:opacity-50",
  secondary:
    "inline-flex items-center gap-1.5 rounded-md border border-line bg-panel px-3 py-1.5 text-sm font-medium text-ink hover:bg-surface disabled:cursor-not-allowed disabled:opacity-50",
  danger:
    "inline-flex items-center gap-1.5 rounded-md border border-danger/40 bg-panel px-3 py-1.5 text-sm font-medium text-danger hover:bg-danger-bg disabled:cursor-not-allowed disabled:opacity-50",
  link: "text-sm font-medium text-accent-700 hover:underline disabled:opacity-50",
};

export const inputCls =
  "w-full rounded-md border border-line bg-panel px-2.5 py-1.5 text-sm text-ink focus:border-accent-500 disabled:bg-surface";

/** API error with the backend's explanation and field details (never a stack trace). */
export function ErrorBanner({ error, title = "The request failed" }: { error: unknown; title?: string }) {
  if (!error) return null;
  const apiError = error instanceof ApiError ? error : null;
  const message = apiError?.message ?? (error instanceof Error ? error.message : "Unexpected error");
  const details = apiError?.details ?? [];
  return (
    <div role="alert" className="rounded-md border border-danger/30 bg-danger-bg px-4 py-3 text-sm">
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
      {apiError?.requestId && <p className="mt-1 text-[11px] text-muted">Request id {apiError.requestId}</p>}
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
    <div className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-navy-950/40 p-6">
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId}
           className={`mt-10 w-full ${wide ? "max-w-3xl" : "max-w-lg"} rounded-lg border border-line bg-panel shadow-xl`}>
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <h2 id={titleId} className="text-sm font-semibold text-ink">{title}</h2>
          <button type="button" onClick={onClose} className={btn.link} aria-label="Close dialog">Close</button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  );
}

export function Field({ label, hint, children, htmlFor }: { label: string; hint?: string; children: ReactNode; htmlFor: string }) {
  return (
    <div>
      <label htmlFor={htmlFor} className="mb-1 block text-xs font-medium text-ink">{label}</label>
      {children}
      {hint && <p className="mt-0.5 text-[11px] text-muted">{hint}</p>}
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
    <div role="tablist" aria-label={label} className="mb-4 flex flex-wrap gap-1 border-b border-line">
      {tabs.map((t) => (
        <button key={t.key} role="tab" type="button" aria-selected={t.key === active} onClick={() => onChange(t.key)}
                className={`-mb-px border-b-2 px-3 py-2 text-sm ${t.key === active ? "border-accent-600 font-semibold text-ink" : "border-transparent text-muted hover:text-ink"}`}>
          {t.label}
        </button>
      ))}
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
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr className="border-b border-line text-left text-xs text-muted">
              {columns.map((c) => (
                <th key={c.key} scope="col" className={`whitespace-nowrap px-2 pb-2 font-medium ${c.align === "right" ? "text-right" : ""}`}
                    aria-sort={sortKey === c.key ? (desc ? "descending" : "ascending") : undefined}>
                  {c.sortable && onSort ? (
                    <button type="button" className="hover:text-ink" onClick={() => onSort(sortKey === c.key && !desc ? `-${c.key}` : c.key)}>
                      {c.header} {sortKey === c.key ? (desc ? "▼" : "▲") : ""}
                    </button>
                  ) : c.header}
                </th>
              ))}
              {actions && <th scope="col" className="px-2 pb-2 text-right font-medium">Actions</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={row.id ?? i} className="border-b border-line/60 last:border-0 hover:bg-surface/60">
                {columns.map((c) => (
                  <td key={c.key} className={`px-2 py-1.5 ${c.align === "right" ? "text-right tabular-nums" : ""}`}>
                    {c.render ? c.render(row) : String((row as Record<string, unknown>)[c.key] ?? "—")}
                  </td>
                ))}
                {actions && <td className="whitespace-nowrap px-2 py-1.5 text-right">{actions(row)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <div className="py-6">{empty ?? <p className="text-center text-sm text-muted">No rows.</p>}</div>}
      {total !== undefined && limit !== undefined && offset !== undefined && onPage && total > limit && (
        <div className="mt-3 flex items-center justify-between text-xs text-muted">
          <span>{offset + 1}–{Math.min(offset + limit, total)} of {total}</span>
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
