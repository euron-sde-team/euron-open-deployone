"use client";

import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

/**
 * Persisted UI preferences only (never server data): the sidebar, and the organization
 * opened last. The theme itself is persisted by next-themes.
 */
interface UiPrefs {
  sidebarCollapsed: boolean;
  orgId: string | null;
  toggleSidebar: () => void;
  setOrg: (id: string | null) => void;
}

export const useUiPrefs = create<UiPrefs>()(
  persist(
    (set) => ({
      sidebarCollapsed: false,
      orgId: null,
      toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
      setOrg: (id) => set({ orgId: id }),
    }),
    {
      name: "deployone.ui",
      version: 1,
      skipHydration: true,
      storage: createJSONStorage(() => localStorage),
      partialize: (s) => ({ sidebarCollapsed: s.sidebarCollapsed, orgId: s.orgId }),
      merge: (persisted, current) => {
        const p = (persisted ?? {}) as Partial<UiPrefs>;
        return {
          ...current,
          sidebarCollapsed: typeof p.sidebarCollapsed === "boolean" ? p.sidebarCollapsed : current.sidebarCollapsed,
          orgId: typeof p.orgId === "string" ? p.orgId : null,
        };
      },
    },
  ),
);
