export const queryKeys = {
  health: ["health"] as const,
  platformStatus: ["platform", "status"] as const,
  features: ["platform", "features"] as const,
  me: ["auth", "me"] as const,
  authConfig: ["auth", "config"] as const,
  catalog: ["billing", "catalog"] as const,
  billingMe: ["billing", "me"] as const,
  checkout: (checkoutId: string) => ["billing", "checkout", checkoutId] as const,
  transactions: ["billing", "transactions"] as const,
  creditEntries: ["billing", "credits"] as const,
  /** M47: under "billing", so a purchase or a grant refreshes it too. */
  availableGift: ["billing", "gift"] as const,
  notifications: ["notifications"] as const,
  /** The account-wide views (jobs tray, spend button, Home); refetched when a job ends. */
  accountActivity: ["account", "activity"] as const,
  accountJobs: (status: "active" | "recent") => ["account", "activity", "jobs", status] as const,
  accountSpending: (months: number) => ["account", "activity", "spending", months] as const,
  regenerations: ["account", "activity", "regenerations"] as const,
  accountOverview: ["account", "activity", "overview"] as const,
  accountEvents: (limit: number) => ["account", "activity", "events", limit] as const,
  /** M38: what deleting some items would free (one preview per set of items). */
  deletionPreview: (items: readonly { type: string; id: string }[]) =>
    ["deletion-preview", ...items.map((item) => `${item.type}:${item.id}`)] as const,
  /** M38: old versions that may go (Free up space). */
  cleanup: ["account", "cleanup"] as const,
  storage: ["account", "storage"] as const,
  emailPreferences: ["account", "email-preferences"] as const,
  unsubscribeLink: (token: string) => ["email", "unsubscribe", token] as const,
  voiceSamples: ["account", "voice-samples"] as const,
  projects: ["projects"] as const,
  reviewQueue: ["review-queue"] as const,
  project: (projectId: string) => ["projects", projectId] as const,
  activeJobs: (projectId: string) => ["projects", projectId, "jobs", "active"] as const,
  /** Every scene's image version list; refetched when a job finishes. */
  allImageVersions: ["scenes"] as const,
  imageVersions: (sceneId: string) => ["scenes", sceneId, "images"] as const,
  /** Under "scenes": refetched with image versions when a job finishes. */
  clipVersions: (sceneId: string) => ["scenes", sceneId, "clips"] as const,
  /** M36: under "scenes": refetched with image versions when a job finishes. */
  sceneAudioVersions: (sceneId: string) => ["scenes", sceneId, "audio"] as const,
  lineAudioVersions: (lineId: string) => ["scenes", "lines", lineId, "audio"] as const,
  clipContinuation: (clipId: string) => ["clips", clipId, "continuation"] as const,
  /** Every clip's sound offer (M31); refetched when a job finishes. */
  allClipSounds: ["clip-sounds"] as const,
  clipSound: (clipId: string) => ["clip-sounds", clipId] as const,
  /** Every clip estimate of a project (both scopes); refetched when the project changes. */
  shorts: (projectId: string) => ["projects", projectId, "shorts"] as const,
  publishKit: (projectId: string) => ["projects", projectId, "publish-kit"] as const,
  /** M33: the story outline of the current script; refetched when a job finishes. */
  scriptOutline: (projectId: string) => ["projects", projectId, "script-outline"] as const,
  clipEstimates: (projectId: string) => ["projects", projectId, "clip-estimate"] as const,
  clipsEta: (projectId: string) => ["projects", projectId, "clips-eta"] as const,
  clipEstimate: (projectId: string, scope: string) =>
    ["projects", projectId, "clip-estimate", scope] as const,
  projectSpending: (projectId: string) => ["projects", projectId, "spending"] as const,
  /** M36: prices of paid buttons and what each stage still costs; refetched with the project. */
  projectEstimates: (projectId: string) => ["projects", projectId, "estimates"] as const,
  /** M36: render versions; refetched with the project. */
  renderVersions: (projectId: string) => ["projects", projectId, "renders"] as const,
  seriesEstimates: (seriesId: string) => ["series", seriesId, "estimates"] as const,
  seriesSpending: (seriesId: string) => ["series", seriesId, "spending"] as const,
  videoPricing: ["video-pricing"] as const,
  audioMix: ["audio-mix"] as const,
  /** Parsed subtitles of one audio version (the URL includes the version). */
  subtitles: (subtitleUrl: string) => ["subtitles", subtitleUrl] as const,
  /** M36: the bars of one audio version's waveform (the URL includes the version). */
  waveform: (fileUrl: string) => ["waveform", fileUrl] as const,
  job: (jobId: string) => ["jobs", jobId] as const,
  /** M36: jobs whose cancel was asked while they wait on RunPod (kept in the browser). */
  cancellingJobs: ["cancelling-jobs"] as const,
  voices: (provider: string, language: string) => ["voices", provider, language] as const,
  ttsProviders: ["tts-providers"] as const,
  seriesList: ["series"] as const,
  /** M29: the user's character library (its series is cached under `series(id)` too). */
  library: ["library"] as const,
  /** M34: where a library character is used (copies, narration casts). */
  characterUsage: (characterId: string) => ["character-usage", characterId] as const,
  series: (seriesId: string) => ["series", seriesId] as const,
  episodes: (seriesId: string) => ["series", seriesId, "episodes"] as const,
  seriesActiveJobs: (seriesId: string) => ["series", seriesId, "jobs", "active"] as const,
  /** Recent series jobs (the last ZIP export); under the series, so refetched with it. */
  seriesJobs: (seriesId: string) => ["series", seriesId, "jobs", "recent"] as const,
  /** Under the series: refetched whenever a series job finishes. */
  musicLibrary: (owner: { kind: "series" | "project"; id: string }) =>
    [owner.kind === "series" ? "series" : "projects", owner.id, "music"] as const,
  /** Under the series: refetched whenever a series job finishes. */
  compilations: (seriesId: string) => ["series", seriesId, "compilations"] as const,
  /** Undismissed voice replacement notices of a series or a narration project. */
  voiceReplacements: (ownerId: string) => ["voice-replacements", ownerId] as const,
  /** Every design version list of every character; refetched when a job finishes. */
  allDesignVersions: ["characters"] as const,
  designVersions: (characterId: string, view: string) =>
    ["characters", characterId, "designs", view] as const,
  /** Under "characters": refetched with design versions when a series job finishes. */
  voiceCandidates: (characterId: string) =>
    ["characters", characterId, "voice-candidates"] as const,
  /** Under "characters": refetched with design versions when a series job finishes. */
  voiceSuggestions: (characterId: string) =>
    ["characters", characterId, "voice-suggestions"] as const,
  voiceDesignStatus: ["voice-design"] as const,
};
