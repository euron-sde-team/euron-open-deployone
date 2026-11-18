// @vitest-environment jsdom
import { describe, expect, it } from "vitest";

import { forgetToken, rememberToken, tokenFor } from "@/features/approvals/token-store";

describe("confirmation token store", () => {
  it("keeps the one-time token for this tab only, until it is used", () => {
    expect(tokenFor("c1")).toBeNull();
    rememberToken("c1", "tok-123");
    expect(tokenFor("c1")).toBe("tok-123");
    expect(localStorage.length).toBe(0);
    forgetToken("c1");
    expect(tokenFor("c1")).toBeNull();
  });
});
