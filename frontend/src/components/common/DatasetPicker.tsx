import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { datasetService } from "../../services/resources";
import { useDatasetStore } from "../../store/datasetStore";
import type { Dataset } from "../../types/models";
import { Icon } from "./Icon";
import { inputCls } from "./ui";

export function useDatasets() {
  return useQuery({ queryKey: ["datasets"], queryFn: ({ signal }) => datasetService.list(signal) });
}

/** Keeps the global selection valid: falls back to the newest dataset when none / a deleted one is stored. */
export function useEnsureDataset(onlyUsable = false) {
  const query = useDatasets();
  const { datasetId, setDatasetId } = useDatasetStore();
  const items = (query.data?.items ?? []).filter((d) => !onlyUsable || d.validation_status !== "INVALID");
  useEffect(() => {
    if (!query.data) return;
    if (items.length === 0) {
      if (datasetId !== null) setDatasetId(null);
    } else if (!items.some((d) => d.id === datasetId)) {
      setDatasetId(items[0]!.id);
    }
  }, [query.data, items, datasetId, setDatasetId]);
  return { ...query, items, datasetId, setDatasetId };
}

/** Global dataset selector shared by every page. */
export function DatasetPicker({ onlyUsable = false }: { onlyUsable?: boolean }) {
  const { isPending, isError, items, datasetId, setDatasetId } = useEnsureDataset(onlyUsable);

  if (isPending) return <div className="skeleton h-9 w-72 max-w-full" role="status"><span className="sr-only">Loading datasets…</span></div>;
  if (isError) return <p className="text-sm text-danger" role="alert">Datasets could not be loaded.</p>;
  if (items.length === 0) return <p className="text-sm text-muted">No dataset yet. Generate one in Data &amp; Configuration.</p>;
  return (
    <div className="flex min-w-0 max-w-full items-center gap-2 rounded-lg border border-line bg-panel py-1 pl-3 pr-1 shadow-panel">
      <label htmlFor="dataset-picker" className="flex shrink-0 items-center gap-1.5 text-xs font-semibold text-navy-800">
        <Icon name="database" className="h-4 w-4 text-navy-600" />
        Dataset
      </label>
      <select id="dataset-picker" value={datasetId ?? ""} onChange={(e) => setDatasetId(Number(e.target.value))}
              className={`${inputCls} w-auto! min-w-0 max-w-[22rem] border-transparent! shadow-none! hover:border-line! sm:min-w-64`}>
        {items.map((d) => (
          <option key={d.id} value={d.id}>{datasetLabel(d)}</option>
        ))}
      </select>
    </div>
  );
}

export function datasetLabel(d: Dataset): string {
  const flags = [d.is_baseline ? "baseline" : null, d.is_locked ? "locked" : null].filter(Boolean).join(", ");
  return `#${d.id} ${d.name} (${d.kind.toLowerCase()}${d.profile ? `, ${d.profile}` : ""}${flags ? `, ${flags}` : ""})`;
}

export function useCurrentDataset(): Dataset | null {
  const { data } = useDatasets();
  const id = useDatasetStore((s) => s.datasetId);
  return (Array.isArray(data?.items) ? data.items : []).find((d) => d.id === id) ?? null;
}
