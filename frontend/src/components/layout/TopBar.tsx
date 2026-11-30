import { Link, useLocation } from "react-router";
import { NAV_ITEMS } from "../../config/navigation";
import { useHealth } from "../../hooks/useHealth";
import { useUiStore } from "../../store/uiStore";
import { useCurrentDataset } from "../common/DatasetPicker";
import { Icon } from "../common/Icon";
import { StatusPill, type Tone } from "../common/StatusPill";
import { OperatorAccess } from "./OperatorAccess";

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

/** The dataset every page works on (read-only here; it is chosen on the pages). */
function DatasetChip() {
  const dataset = useCurrentDataset();
  if (!dataset) return null;
  return (
    <Link
      to="/configuration"
      title="Selected dataset (change it on any page or in Data & Configuration)"
      className="hidden min-w-0 max-w-56 items-center gap-1.5 rounded-md border border-line bg-navy-50 px-2 py-1 text-xs font-medium text-navy-900 hover:border-navy-300 md:inline-flex"
    >
      <Icon name="database" className="h-3.5 w-3.5 shrink-0 text-navy-600" />
      <span className="truncate">{dataset.name}</span>
      {dataset.is_locked && <Icon name="lock" className="h-3.5 w-3.5 shrink-0 text-navy-600" />}
    </Link>
  );
}

export function TopBar() {
  const { pathname } = useLocation();
  const { data, isPending, isError } = useHealth();
  const open = useUiStore((s) => s.mobileNavOpen);
  const setOpen = useUiStore((s) => s.setMobileNavOpen);
  const current = NAV_ITEMS.find((n) =>
    n.path === "/" ? pathname === "/" : pathname.startsWith(n.path),
  );
  const indicator = backendIndicator(isPending, isError, data?.status);

  return (
    <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-panel px-3 sm:px-6">
      <button type="button" onClick={() => setOpen(true)} aria-label="Open navigation" aria-expanded={open} aria-controls="app-sidebar"
              className="rounded-md p-2 text-navy-800 hover:bg-navy-50 lg:hidden">
        <Icon name="menu" className="h-5 w-5" />
      </button>
      <p className="flex min-w-0 flex-1 items-center gap-2 text-sm">
        <span className="hidden truncate text-muted xl:inline">Casablanca-inspired synthetic terminal</span>
        {current && <span className="hidden text-line-strong xl:inline" aria-hidden="true">/</span>}
        {current && <span className="truncate font-medium text-navy-950">{current.label}</span>}
      </p>
      <div className="flex shrink-0 items-center gap-2 sm:gap-3">
        <DatasetChip />
        <OperatorAccess />
        <span
          className="inline-flex items-center gap-1 rounded-md border border-warn/35 bg-warn-bg px-2 py-0.5 text-xs font-semibold text-warn"
          title="All data is synthetic. This platform is not connected to Marsa Maroc systems."
        >
          Synthetic data
        </span>
        <StatusPill tone={indicator.tone} label={indicator.label} />
      </div>
    </header>
  );
}
