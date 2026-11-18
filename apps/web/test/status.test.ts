import { describe, expect, it } from "vitest";

import { BUILD, CONFIRMATION, DEPLOYMENT, DOMAIN, inMotion, look, SERVER } from "@/lib/status";

describe("status looks", () => {
  it("gives every state a word and a tone", () => {
    for (const table of [DEPLOYMENT, BUILD, SERVER, CONFIRMATION, DOMAIN]) {
      for (const l of Object.values(table)) {
        expect(l.label.length).toBeGreaterThan(2);
        expect(["success", "warning", "danger", "info", "primary", "neutral"]).toContain(l.tone);
      }
    }
    expect(look(DEPLOYMENT, "live")).toEqual({ label: "Live", tone: "success" });
    expect(look(DEPLOYMENT, "refused").tone).toBe("danger");
    expect(look(DEPLOYMENT, "mystery")).toEqual({ label: "mystery", tone: "neutral" });
  });

  it("knows which states are in motion", () => {
    expect(inMotion("building")).toBe(true);
    expect(inMotion("issuing")).toBe(true);
    expect(inMotion("live")).toBe(false);
    expect(inMotion("failed")).toBe(false);
  });
});
