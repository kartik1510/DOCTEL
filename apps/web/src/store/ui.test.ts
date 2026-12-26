import { describe, expect, it } from "vitest";
import { useUIStore } from "@/store/ui";

describe("useUIStore", () => {
  it("toggles sidebar state", () => {
    useUIStore.setState({ sidebarOpen: false });
    expect(useUIStore.getState().sidebarOpen).toBe(false);

    useUIStore.getState().toggleSidebar();
    expect(useUIStore.getState().sidebarOpen).toBe(true);

    useUIStore.getState().toggleSidebar();
    expect(useUIStore.getState().sidebarOpen).toBe(false);
  });

  it("setSidebarOpen sets explicit state", () => {
    useUIStore.setState({ sidebarOpen: true });
    useUIStore.getState().setSidebarOpen(false);
    expect(useUIStore.getState().sidebarOpen).toBe(false);
  });
});