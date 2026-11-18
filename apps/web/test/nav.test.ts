import { describe, expect, it } from "vitest";

import { activeHref, NAV } from "@/lib/nav";

describe("nav", () => {
  it("marks the section a path belongs to", () => {
    expect(activeHref("/projects")).toBe("/projects");
    expect(activeHref("/projects/abc")).toBe("/projects");
    expect(activeHref("/deployments/1/")).toBe("/deployments");
    expect(activeHref("/admin/system")).toBe("/admin/system");
    expect(activeHref("/elsewhere")).toBeNull();
  });

  it("puts Approvals in the main group with its pending badge", () => {
    const approvals = NAV.flatMap((g) => g.items).find((i) => i.href === "/approvals");
    expect(approvals?.badge).toBe("approvals");
  });
});
