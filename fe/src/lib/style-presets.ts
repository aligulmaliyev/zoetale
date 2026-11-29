/**
 * Ready-made visual styles: a click puts the English style prompt into the style field
 * (image models follow English best). The user can edit it afterwards.
 */
export const STYLE_PRESETS = {
  illustration: "flat 2D illustration, clean shapes, bold outlines, soft colours",
  render3d: "stylised 3D render, soft studio lighting, smooth materials",
  photo: "photorealistic, natural light, shallow depth of field, 35 mm lens",
  product: "clean product photography, seamless background, soft daylight, crisp detail",
  anime: "anime style, cel shading, vibrant colours, expressive faces",
  watercolor: "soft watercolour painting, textured paper, warm light",
  documentary: "documentary photography, natural colours, candid framing",
} as const;

export type StylePreset = keyof typeof STYLE_PRESETS;

export const STYLE_PRESET_IDS = Object.keys(STYLE_PRESETS) as StylePreset[];

/** The preset whose prompt the field holds exactly, if any. */
export function presetOf(stylePrompt: string): StylePreset | null {
  const trimmed = stylePrompt.trim();
  return STYLE_PRESET_IDS.find((id) => STYLE_PRESETS[id] === trimmed) ?? null;
}
