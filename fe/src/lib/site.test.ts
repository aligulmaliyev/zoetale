import { describe, expect, it } from "vitest";

import { adminPanelUrl } from "./site";

describe("adminPanelUrl", () => {
  it("links admins to the admin panel", () => {
    expect(adminPanelUrl("admin", "http://localhost:3001")).toBe("http://localhost:3001");
  });

  it("hides the link from other roles and when no URL is set", () => {
    expect(adminPanelUrl("user", "http://localhost:3001")).toBeNull();
    expect(adminPanelUrl("admin", "")).toBeNull();
  });
});
