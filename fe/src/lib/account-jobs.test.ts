import { describe, expect, it } from "vitest";

import { az } from "@/i18n/messages/az";
import { en } from "@/i18n/messages/en";
import {
  eventHref,
  formatEta,
  groupEvents,
  isNotableEvent,
  jobHref,
  jobOwner,
  unstableNetworkEventIds,
} from "@/lib/account-jobs";

const NOTHING = {
  project_id: null,
  series_id: null,
  is_library: false,
  scene_id: null,
  target_id: null,
} as const;

describe("jobHref", () => {
  it("opens a project job at its stage and scene", () => {
    expect(
      jobHref({ ...NOTHING, job_type: "generate_image", project_id: "p", scene_id: "s" }),
    ).toBe("/app/projects/p/storyboard?scene=s");
    expect(jobHref({ ...NOTHING, job_type: "generate_line_audio", project_id: "p" })).toBe(
      "/app/projects/p/voiceover",
    );
    expect(jobHref({ ...NOTHING, job_type: "generate_clip", project_id: "p", scene_id: "s" })).toBe(
      "/app/projects/p/animation?scene=s",
    );
    // A dub is written into its copy, which starts at Script.
    expect(jobHref({ ...NOTHING, job_type: "dub_project", project_id: "p" })).toBe(
      "/app/projects/p/script",
    );
  });

  it("sends a narration project's music to its Render page, a series' to its Music tab", () => {
    expect(jobHref({ ...NOTHING, job_type: "generate_music", project_id: "p" })).toBe(
      "/app/projects/p/render",
    );
    expect(jobHref({ ...NOTHING, job_type: "import_music", series_id: "x" })).toBe(
      "/app/series/x/music",
    );
    expect(jobHref({ ...NOTHING, job_type: "export_series_zip", series_id: "x" })).toBe(
      "/app/series/x/export",
    );
  });

  it("opens the character when the job targets it, else the characters tab", () => {
    expect(
      jobHref({ ...NOTHING, job_type: "suggest_voices", series_id: "x", target_id: "c" }),
    ).toBe("/app/series/x/characters/c");
    // A design job targets the design version, not the character.
    expect(
      jobHref({
        ...NOTHING,
        job_type: "generate_character_design",
        series_id: "x",
        target_id: "v",
      }),
    ).toBe("/app/series/x/characters");
    expect(
      jobHref({
        ...NOTHING,
        job_type: "design_voice",
        series_id: "lib",
        is_library: true,
        target_id: "c",
      }),
    ).toBe("/app/characters/c");
    expect(
      jobHref({ ...NOTHING, job_type: "draft_character", series_id: "lib", is_library: true }),
    ).toBe("/app/characters");
  });

  it("has nowhere to send an account job", () => {
    expect(jobHref({ ...NOTHING, job_type: "sample_voice" })).toBeNull();
  });
});

describe("jobOwner", () => {
  const none = { project_title: null, series_title: null, is_library: false, episode_number: null };

  it("names an episode with its series and number", () => {
    expect(
      jobOwner({ ...none, project_title: "The wolf", series_title: "Quzu", episode_number: 3 }, en),
    ).toEqual({ title: "The wolf", context: "Quzu · E3" });
  });

  it("falls back to the series, the library, or the account", () => {
    expect(jobOwner({ ...none, series_title: "Quzu" }, en)).toEqual({
      title: "Quzu",
      context: null,
    });
    expect(jobOwner({ ...none, series_title: "x", is_library: true }, az).title).toBe(
      az.accountJobs.library,
    );
    expect(jobOwner(none, en).title).toBe(en.accountJobs.account);
  });
});

describe("formatEta", () => {
  it("rounds to minutes, then hours", () => {
    expect(formatEta(20, en)).toBe(en.accountJobs.etaUnderMinute);
    expect(formatEta(89, en)).toBe(en.accountJobs.etaMinutes(1));
    expect(formatEta(150, en)).toBe(en.accountJobs.etaMinutes(3));
    expect(formatEta(3599, en)).toBe(en.accountJobs.etaMinutes(60));
    expect(formatEta(7200, az)).toBe(az.accountJobs.etaHours(2));
  });
});

describe("isNotableEvent", () => {
  it("hides the automatic checks' successes but keeps their failures", () => {
    expect(isNotableEvent({ kind: "job_succeeded", job_type: "review_scene_image" })).toBe(false);
    expect(isNotableEvent({ kind: "job_failed", job_type: "review_scene_image" })).toBe(true);
    expect(isNotableEvent({ kind: "job_succeeded", job_type: "generate_clip" })).toBe(true);
    expect(isNotableEvent({ kind: "voice_replaced", job_type: null })).toBe(true);
  });
});

describe("eventHref", () => {
  it("follows a job event to its page and a voice replacement to the voices", () => {
    expect(
      eventHref({ ...NOTHING, kind: "job_failed", job_type: "render_video", project_id: "p" }),
    ).toBe("/app/projects/p/render");
    expect(eventHref({ ...NOTHING, kind: "voice_replaced", job_type: null, project_id: "p" })).toBe(
      "/app/projects/p/voiceover",
    );
    expect(eventHref({ ...NOTHING, kind: "voice_replaced", job_type: null, series_id: "x" })).toBe(
      "/app/series/x/characters",
    );
  });
});

describe("groupEvents", () => {
  const event = (
    minute: number,
    overrides: Partial<Parameters<typeof groupEvents>[0][0]> = {},
  ) => ({
    kind: "job_succeeded" as const,
    job_type: "generate_clip" as const,
    project_id: "p1",
    series_id: null,
    is_unresolved: false,
    occurred_at: new Date(Date.UTC(2026, 10, 20, 12, minute)).toISOString(),
    ...overrides,
  });

  it("folds the same kind of work on one project within ten minutes", () => {
    const groups = groupEvents([event(30), event(25), event(21), event(10)]);
    expect(groups.map((group) => group.count)).toEqual([3, 1]);
  });

  it("keeps other kinds, projects, resolutions, and voice replacements apart", () => {
    const groups = groupEvents([
      event(30),
      event(29, { project_id: "p2" }),
      event(28, { job_type: "generate_image" }),
      event(27, { kind: "job_failed", is_unresolved: true }),
      event(26, { kind: "job_failed", is_unresolved: false }),
      event(25, { kind: "voice_replaced", job_type: null }),
      event(24, { kind: "voice_replaced", job_type: null }),
    ]);
    expect(groups.map((group) => group.count)).toEqual([1, 1, 1, 1, 1, 1, 1]);
  });
});

describe("unstableNetworkEventIds", () => {
  const event = (id: string, at: string, error: string | null, kind = "job_failed") => ({
    id,
    kind: kind as "job_failed" | "job_succeeded",
    error_message: error,
    occurred_at: at,
  });

  it("folds network failures that come within a minute of each other", () => {
    const ids = unstableNetworkEventIds([
      event("a", "2026-11-20T10:00:00Z", "Network problem: could not reach Gemini (timeout)"),
      event("b", "2026-11-20T10:00:40Z", "The inputs could not be uploaded: ConnectError: x"),
      event("c", "2026-11-20T10:05:00Z", "Network problem: could not reach Gemini (timeout)"),
      event("d", "2026-11-20T10:00:20Z", "Gemini HTTP 400: bad request"),
      event("e", "2026-11-20T10:00:10Z", null, "job_succeeded"),
    ]);
    expect([...ids].sort()).toEqual(["a", "b"]);
  });

  it("is empty for one network failure alone", () => {
    expect(
      unstableNetworkEventIds([event("a", "2026-11-20T10:00:00Z", "ConnectError: no route")]).size,
    ).toBe(0);
  });
});
