import { create } from "zustand";
import { persist } from "zustand/middleware";

/** The dataset the user is working on (shared by every page, persisted locally). */
interface DatasetState {
  datasetId: number | null;
  setDatasetId: (id: number | null) => void;
}

export const useDatasetStore = create<DatasetState>()(
  persist((set) => ({ datasetId: null, setDatasetId: (datasetId) => set({ datasetId }) }), {
    name: "smartport-dataset",
  }),
);
