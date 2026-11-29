import { useQuery } from "@tanstack/react-query";
import { simulationService } from "../services/simulationService";

export function useRecentRuns(limit = 5) {
  return useQuery({
    queryKey: ["simulations", "recent", limit],
    queryFn: ({ signal }) => simulationService.listRuns({ limit }, signal),
  });
}

/** Latest COMPLETED run with its KPIs (null when no run has completed yet). */
export function useLatestCompletedRun() {
  return useQuery({
    queryKey: ["simulations", "latest-completed"],
    queryFn: async ({ signal }) => {
      const page = await simulationService.listRuns({ limit: 1, status: "COMPLETED" }, signal);
      const latest = page.items[0];
      return latest ? simulationService.getRun(latest.id, signal) : null;
    },
  });
}
