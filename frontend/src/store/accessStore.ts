import { create } from "zustand";

/**
 * Operator (admin) token, kept IN MEMORY ONLY: no persist middleware, no localStorage, no
 * sessionStorage, no cookie. A reload or a closed tab signs the operator out. The token is
 * typed by the operator at runtime and is never part of the build (no VITE_ variable).
 */
interface AccessState {
  token: string | null;
  setToken: (token: string | null) => void;
}

export const useAccessStore = create<AccessState>()((set) => ({
  token: null,
  setToken: (token) => set({ token }),
}));

export function getOperatorToken(): string | null {
  return useAccessStore.getState().token;
}

export function clearOperatorToken(): void {
  useAccessStore.getState().setToken(null);
}
