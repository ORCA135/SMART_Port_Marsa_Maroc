import { useQuery } from "@tanstack/react-query";
import { apiGet, operatorHeaders } from "../services/apiClient";
import { useAccessStore } from "../store/accessStore";

/** GET /auth/session: is the deployment read-only for the public, and what are its limits? */
export interface AccessSession {
  write_protection: boolean;
  authenticated: boolean;
  max_solver_time_s: number | null;
  max_training_episodes: number | null;
}

/** Checks a candidate token without storing it (used by the sign-in dialog). */
export async function verifyOperatorToken(token: string): Promise<AccessSession> {
  return apiGet<AccessSession>("/auth/session", { headers: operatorHeaders(token) });
}

/**
 * The deployment's access policy. A missing endpoint (older backend) or any error reads as
 * "not protected, no limits", which is the local development behaviour.
 */
export function useAccess(): AccessSession & { signedIn: boolean } {
  const token = useAccessStore((s) => s.token);
  const query = useQuery({
    queryKey: ["auth-session"],
    queryFn: ({ signal }) => apiGet<AccessSession>("/auth/session", { signal }),
    staleTime: 5 * 60_000,
    retry: false,
  });
  const d = query.data;
  return {
    write_protection: d?.write_protection === true,
    authenticated: token !== null,
    signedIn: token !== null,
    max_solver_time_s: typeof d?.max_solver_time_s === "number" ? d.max_solver_time_s : null,
    max_training_episodes: typeof d?.max_training_episodes === "number" ? d.max_training_episodes : null,
  };
}
