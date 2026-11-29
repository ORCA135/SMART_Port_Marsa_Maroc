import { create } from "zustand";

/** Client-only UI state. Server data lives in TanStack Query, never here. */
interface UiState {
  /** Desktop: icon-only sidebar. */
  sidebarCollapsed: boolean;
  toggleSidebar: () => void;
  /** Below the desktop breakpoint the sidebar is a drawer. */
  mobileNavOpen: boolean;
  setMobileNavOpen: (open: boolean) => void;
}

export const useUiStore = create<UiState>()((set) => ({
  sidebarCollapsed: false,
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  mobileNavOpen: false,
  setMobileNavOpen: (mobileNavOpen) => set({ mobileNavOpen }),
}));
