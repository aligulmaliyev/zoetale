import { describe, expect, it } from "vitest";

import { localizedText } from "@/components/platform-banners";
import { accessSource } from "@/lib/waitlist";

const ORIGIN = "https://example.com";

describe("accessSource", () => {
  it("keeps the utm parameters and another site's referrer", () => {
    expect(
      accessSource(
        "?utm_source=newsletter&utm_medium=email&utm_campaign=beta",
        "https://news.example.com/post",
        ORIGIN,
      ),
    ).toEqual({
      utm_source: "newsletter",
      utm_medium: "email",
      utm_campaign: "beta",
      referrer: "https://news.example.com/post",
    });
  });

  it("drops our own referrer and anything that is not a URL, and cuts long values", () => {
    const source = accessSource(`?utm_source=${"x".repeat(300)}`, `${ORIGIN}/terms`, ORIGIN);
    expect(source.referrer).toBe("");
    expect(source.utm_source).toHaveLength(200);
    expect(accessSource("", "not a url", ORIGIN).referrer).toBe("");
  });
});

describe("localizedText", () => {
  it("prefers the interface language, then English, then any text", () => {
    expect(localizedText({ en: "Hello", az: "Salam" }, "az")).toBe("Salam");
    expect(localizedText({ en: "Hello", az: "" }, "az")).toBe("Hello");
    expect(localizedText({ az: "Salam" }, "en")).toBe("Salam");
    expect(localizedText({}, "en")).toBe("");
  });
});
