import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { datasetService } from "../../services/resources";
import { useDatasetStore } from "../../store/datasetStore";
import type { Dataset } from "../../types/models";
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

  if (isPending) return <p className="text-sm text-muted" role="status">Loading datasets…</p>;
  if (isError) return <p className="text-sm text-danger" role="alert">Datasets could not be loaded.</p>;
  if (items.length === 0) return <p className="text-sm text-muted">No dataset yet. Generate one in Data &amp; Configuration.</p>;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <label htmlFor="dataset-picker" className="text-sm font-medium text-ink">Dataset</label>
      <select id="dataset-picker" value={datasetId ?? ""} onChange={(e) => setDatasetId(Number(e.target.value))}
              className={`${inputCls} w-auto min-w-72`}>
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
  return data?.items.find((d) => d.id === id) ?? null;
}
