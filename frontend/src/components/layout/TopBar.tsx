import { useLocation } from "react-router";
import { NAV_ITEMS } from "../../config/navigation";
import { useHealth } from "../../hooks/useHealth";
import { StatusPill, type Tone } from "../common/StatusPill";

function backendIndicator(
  isPending: boolean,
  isError: boolean,
  status?: "ok" | "degraded" | "down",
): { tone: Tone; label: string } {
  if (isPending) return { tone: "neutral", label: "Checking API…" };
  if (isError) return { tone: "danger", label: "API offline" };
  if (status === "ok") return { tone: "ok", label: "API online" };
  if (status === "degraded") return { tone: "warn", label: "API degraded" };
  return { tone: "danger", label: "Database down" };
}

export function TopBar() {
  const { pathname } = useLocation();
  const { data, isPending, isError } = useHealth();
  const current = NAV_ITEMS.find((n) =>
    n.path === "/" ? pathname === "/" : pathname.startsWith(n.path),
  );
  const indicator = backendIndicator(isPending, isError, data?.status);

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-4 border-b border-line bg-panel px-6">
      <p className="text-sm text-muted">
        <span className="text-ink">Casablanca-inspired synthetic terminal</span>
        {current && <span> / {current.label}</span>}
      </p>
      <div className="flex items-center gap-3">
        <span
          className="rounded border border-warn/40 bg-warn-bg px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-warn"
          title="All data is synthetic. This platform is not connected to Marsa Maroc systems."
        >
          Synthetic data
        </span>
        <StatusPill tone={indicator.tone} label={indicator.label} />
      </div>
    </header>
  );
}
