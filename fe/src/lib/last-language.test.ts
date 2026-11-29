import { describe, expect, it } from "vitest";

import { defaultLanguage } from "./last-language";

describe("defaultLanguage", () => {
  it("keeps the last language used while it is offered", () => {
    expect(defaultLanguage("tr-TR", "en")).toBe("tr-TR");
  });

  it("falls back to the interface language", () => {
    expect(defaultLanguage(null, "az")).toBe("az-AZ");
    expect(defaultLanguage("xx-XX", "en")).toBe("en-US");
  });
});
