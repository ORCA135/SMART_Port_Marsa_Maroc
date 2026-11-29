import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { digitalTwinService } from "../services/digitalTwinService";
import type { ControlAction, TwinSession } from "../types/digitalTwin";

const POLL_MS = 500;

/** Layout + playback session of a simulation run. Polls only while playing. */
export function useTwinSession(runId: number | null) {
  const client = useQueryClient();
  const layout = useQuery({
    queryKey: ["twin", "layout", runId],
    queryFn: ({ signal }) => digitalTwinService.layout(runId as number, signal),
    enabled: runId !== null,
    staleTime: Infinity,
  });
  const session = useQuery({
    queryKey: ["twin", "session", runId],
    queryFn: () => digitalTwinService.createSession(runId as number),
    enabled: runId !== null,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });
  const sessionId = session.data?.id;
  const live = useQuery({
    queryKey: ["twin", "live", sessionId],
    queryFn: ({ signal }) => digitalTwinService.getSession(sessionId as string, signal),
    enabled: Boolean(sessionId) && Boolean(session.data?.playing),
    refetchInterval: (q) => ((q.state.data as TwinSession | undefined)?.playing ? POLL_MS : false),
  });
  const control = useMutation({
    mutationFn: (args: { action: ControlAction; time_h?: number; speed?: number }) =>
      digitalTwinService.control(sessionId as string, args.action, { time_h: args.time_h, speed: args.speed }),
    onSuccess: (data) => {
      client.setQueryData(["twin", "session", runId], data);
      client.setQueryData(["twin", "live", sessionId], data);
    },
  });
  // the freshest of: the polled session or the last control response
  const current =
    live.data && session.data && live.dataUpdatedAt > session.dataUpdatedAt ? live.data : session.data;
  return { layout, session, current: current ?? null, control };
}
