import { useQuery } from "@tanstack/react-query";
import { healthService } from "../services/healthService";

export const HEALTH_QUERY_KEY = ["health"] as const;

/** Polls the backend health report every 15 s. */
export function useHealth() {
  return useQuery({
    queryKey: HEALTH_QUERY_KEY,
    queryFn: ({ signal }) => healthService.getReport(signal),
    refetchInterval: 15_000,
    retry: 1,
  });
}
