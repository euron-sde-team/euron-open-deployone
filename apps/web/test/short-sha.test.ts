import { describe, expect, it } from "vitest";

import { shortSha } from "@/lib/format";

describe("shortSha", () => {
  it("shortens commits and image digests", () => {
    expect(shortSha("7a9923f0d2c1b0a9")).toBe("7a9923f");
    expect(shortSha(`sha256:${"ab".repeat(32)}`)).toBe("sha256:abababababab");
    expect(shortSha(null)).toBe("n/a");
  });
});
