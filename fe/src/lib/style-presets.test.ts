import { describe, expect, it } from "vitest";

import { STYLE_PRESETS, presetOf } from "./style-presets";

describe("presetOf", () => {
  it("names the preset a style field holds exactly", () => {
    expect(presetOf(`  ${STYLE_PRESETS.photo} `)).toBe("photo");
    expect(presetOf(`${STYLE_PRESETS.photo}, moody`)).toBeNull();
    expect(presetOf("")).toBeNull();
  });
});
