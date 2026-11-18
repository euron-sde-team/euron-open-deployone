import { describe, expect, it } from "vitest";

import { can, canChangeEnvironment, isInstanceAdmin, isMemberRole, MEMBER_ROLES, roleLabel, ROLE_DESCRIPTION } from "@/lib/roles";

describe("roles", () => {
  it("ranks viewer below deployer below admin", () => {
    expect(can("admin", "deployer")).toBe(true);
    expect(can("deployer", "deployer")).toBe(true);
    expect(can("viewer", "deployer")).toBe(false);
    expect(can("deployer", "admin")).toBe(false);
    expect(can(undefined, "viewer")).toBe(false);
    expect(can("owner", "viewer")).toBe(false);
  });

  it("only admins change production, deployers change the rest", () => {
    expect(canChangeEnvironment("deployer", "staging")).toBe(true);
    expect(canChangeEnvironment("deployer", "production")).toBe(false);
    expect(canChangeEnvironment("admin", "production")).toBe(true);
    expect(canChangeEnvironment("viewer", "development")).toBe(false);
  });

  it("labels and describes every role", () => {
    for (const r of MEMBER_ROLES) {
      expect(isMemberRole(r)).toBe(true);
      expect(roleLabel(r)).not.toBe("Unknown");
      expect(ROLE_DESCRIPTION[r].length).toBeGreaterThan(20);
    }
    expect(roleLabel("nope")).toBe("Unknown");
    expect(isInstanceAdmin("admin")).toBe(true);
    expect(isInstanceAdmin("user")).toBe(false);
  });
});
