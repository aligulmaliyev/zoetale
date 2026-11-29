import { describe, expect, it } from "vitest";

import { makeLine, makeLineAudio, makeScene } from "@/test/fixtures";

import {
  dialoguePlayQueue,
  gapAfterLineMs,
  playQueueDurationMs,
  sceneDialogueDurationMs,
} from "./dialogue";

function line(id: string, sceneId: string, characterId: string | null, durationMs = 1000) {
  return makeLine({
    id,
    scene_id: sceneId,
    character_id: characterId,
    current_audio: makeLineAudio({ id: `${id}-a`, line_id: id, duration_ms: durationMs }),
  });
}

describe("gapAfterLineMs", () => {
  const lines = [line("1", "s", "ada"), line("2", "s", "ada"), line("3", "s", null)];

  it("is shorter for the same speaker, longer on a change, none after the last line", () => {
    expect(gapAfterLineMs(lines, 0)).toBe(350);
    expect(gapAfterLineMs(lines, 1)).toBe(550);
    expect(gapAfterLineMs(lines, 2)).toBe(0);
  });
});

describe("dialoguePlayQueue", () => {
  it("plays reviewable lines in order with the render's pauses", () => {
    const first = makeScene({ id: "s1", lines: [line("1", "s1", "ada"), line("2", "s1", null)] });
    const draft = makeLine({
      id: "3",
      scene_id: "s2",
      current_audio: makeLineAudio({ id: "3-a", line_id: "3", status: "draft" }),
    });
    const second = makeScene({ id: "s2", lines: [draft, line("4", "s2", "ada")] });

    const queue = dialoguePlayQueue([first, second]);

    expect(queue.map((item) => [item.lineId, item.sceneNumber, item.gapAfterMs])).toEqual([
      ["1", 1, 550],
      ["2", 1, 300],
      ["4", 2, 0],
    ]);
    expect(playQueueDurationMs(queue)).toBe(3000 + 550 + 300);
  });
});

describe("sceneDialogueDurationMs", () => {
  it("adds every line's audio and the gaps between lines", () => {
    const scene = makeScene({
      id: "s",
      lines: [line("1", "s", "ada", 1200), line("2", "s", "ada", 800), line("3", "s", "max", 500)],
    });
    expect(sceneDialogueDurationMs(scene)).toBe(1200 + 350 + 800 + 550 + 500);
  });
});
