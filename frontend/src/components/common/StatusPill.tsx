import { Icon, type IconName } from "./Icon";

export type Tone = "ok" | "warn" | "danger" | "neutral";

const TONE_CLASSES: Record<Tone, string> = {
  ok: "bg-ok-bg text-ok ring-ok/20",
  warn: "bg-warn-bg text-warn ring-warn/25",
  danger: "bg-danger-bg text-danger ring-danger/20",
  neutral: "bg-neutral-bg text-muted ring-navy-200/60",
};

/** Status is never colour alone: every tone carries its own glyph. */
const TONE_ICON: Record<Tone, IconName | null> = {
  ok: "check",
  warn: "warning",
  danger: "error",
  neutral: null,
};

export function StatusPill({ tone, label }: { tone: Tone; label: string }) {
  const icon = TONE_ICON[tone];
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${TONE_CLASSES[tone]}`}
    >
      {icon ? (
        <Icon name={icon} className="h-3.5 w-3.5 shrink-0" strokeWidth={2.25} />
      ) : (
        <span className="mx-0.5 h-1.5 w-1.5 shrink-0 rounded-full bg-steel-400" aria-hidden="true" />
      )}
      {label}
    </span>
  );
}

/** Neutral identity tag (strategy, method, flags): not a status, so no status colour. */
export function Tag({ children, title }: { children: React.ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className="inline-flex items-center gap-1 whitespace-nowrap rounded-md border border-line bg-navy-50 px-1.5 py-px text-xs font-medium text-navy-800"
    >
      {children}
    </span>
  );
}
