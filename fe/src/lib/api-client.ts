import type { components } from "@/types/api";

type Schemas = components["schemas"];

export type HealthRead = Schemas["HealthRead"];
export type PlatformStatusRead = Schemas["PlatformStatusRead"];
export type AnnouncementRead = Schemas["AnnouncementRead"];
export type FeatureKey = Schemas["FeatureKey"];
export type FeaturesRead = Schemas["FeaturesRead"];
export type ContentStatus = Schemas["ContentStatus"];
export type ProjectStage = Schemas["ProjectStage"];
export type ProjectSummary = Schemas["ProjectSummary"];
export type ProjectRead = Schemas["ProjectRead"];
export type ProjectChangeRead = Schemas["ProjectChangeRead"];
export type CastLook = Schemas["CastLook"];
export type ProjectFormat = Schemas["ProjectFormat"];
export type ProjectCreate = Schemas["ProjectCreate"];
export type ProjectUpdate = Schemas["ProjectUpdate"];
export type SceneRead = Schemas["SceneRead"];
export type RecurringSubjectRead = Schemas["RecurringSubjectRead"];
export type RecurringSubjectUpdate = Schemas["RecurringSubjectUpdate"];
export type SceneCreate = Schemas["SceneCreate"];
export type SceneUpdate = Schemas["SceneUpdate"];
export type SceneChangeRead = Schemas["SceneChangeRead"];
export type InvalidationRead = Schemas["InvalidationRead"];
export type InvalidationReason = Schemas["InvalidationReason"];
export type ImageAssetRead = Schemas["ImageAssetRead"];
export type ImageIssueCode = Schemas["ImageIssueRead"]["code"];
export type IssueSeverity = Schemas["ImageIssueRead"]["severity"];
export type QualityMode = Schemas["QualityMode"];
export type ClipIssueCode = Schemas["ClipIssueRead"]["code"];
export type EndFrameMode = Schemas["EndFrameMode"];
export type RegenerateReasonBody = Schemas["RegenerateReasonBody"];
export type RegenerateReasonCode = Schemas["RegenerateReasonCode"];
export type RegenerationCountList = Schemas["RegenerationCountList"];
export type SceneShot = Schemas["SceneShot"];
export type ImagesQueuedRead = Schemas["ImagesQueuedRead"];
export type AudioAssetRead = Schemas["AudioAssetRead"];
export type RenderAssetRead = Schemas["RenderAssetRead"];
export type JobRead = Schemas["JobRead"];
export type JobStatus = Schemas["JobStatus"];
export type JobType = Schemas["JobType"];
export type AccountJobRead = Schemas["AccountJobRead"];
export type AccountEventRead = Schemas["AccountEventRead"];
export type AccountOverviewRead = Schemas["AccountOverviewRead"];
export type AccountSpendingRead = Schemas["AccountSpendingRead"];
export type MonthSpendingRead = Schemas["MonthSpendingRead"];
export type ProjectCountsRead = Schemas["ProjectCountsRead"];
export type VoiceRead = Schemas["VoiceRead"];
export type VoiceSampleRead = Schemas["VoiceSampleRead"];
export type TtsProviderName = Schemas["TtsProviderName"];
export type SpeechPace = Schemas["SpeechPace"];
export type CharacterLikeness = Schemas["CharacterLikeness"];
export type TtsProviderRead = Schemas["TtsProviderRead"];
export type PronunciationEntry = Schemas["PronunciationEntry"];
export type AudioTag = Schemas["AudioTag"];
export type SeriesSummary = Schemas["SeriesSummary"];
export type SeriesRead = Schemas["SeriesRead"];
export type SeriesCreate = Schemas["SeriesCreate"];
export type SeriesUpdate = Schemas["SeriesUpdate"];
export type SeriesChangeRead = Schemas["SeriesChangeRead"];
export type StyleImageRead = Schemas["StyleImageRead"];
export type LocationRead = Schemas["LocationRead"];
export type LocationUpdate = Schemas["LocationUpdate"];
export type CharacterRead = Schemas["CharacterRead"];
export type CharacterCreate = Schemas["CharacterCreate"];
export type CharacterPhotoRead = Schemas["CharacterPhotoRead"];
export type CharacterJobsRead = Schemas["CharacterJobsRead"];
export type LibraryRead = Schemas["LibraryRead"];
/** M34: a library character in a narration project's cast. */
export type LibraryCastMemberRead = Schemas["LibraryCastMemberRead"];
export type CharacterUsageRead = Schemas["CharacterUsageRead"];
export type LibraryLook = Schemas["LibraryLook"];
export type CharacterUpdate = Schemas["CharacterUpdate"];
export type CharacterChangeRead = Schemas["CharacterChangeRead"];
export type CharacterView = Schemas["CharacterView"];
export type CharacterDesignAssetRead = Schemas["CharacterDesignAssetRead"];
export type EpisodeCreate = Schemas["EpisodeCreate"];
export type DialogueLineRead = Schemas["DialogueLineRead"];
export type LineCreate = Schemas["LineCreate"];
export type LineUpdate = Schemas["LineUpdate"];
export type LineChangeRead = Schemas["LineChangeRead"];
export type LineAudioAssetRead = Schemas["LineAudioAssetRead"];
export type VoiceCandidateRead = Schemas["VoiceCandidateRead"];
export type VoiceCandidateList = Schemas["VoiceCandidateList"];
export type VoiceDesignStatusRead = Schemas["VoiceDesignStatusRead"];
export type VoiceReplacementRead = Schemas["VoiceReplacementRead"];
export type CharacterDraftRead = Schemas["CharacterDraftRead"];
export type VoiceSuggestionRead = Schemas["VoiceSuggestionRead"];
export type VoiceReplacementReason = Schemas["VoiceReplacementReason"];
export type VideoClipAssetRead = Schemas["VideoClipAssetRead"];
export type ClipEstimateRead = Schemas["ClipEstimateRead"];
export type ClipContinuationRead = Schemas["ClipContinuationRead"];
export type ClipSoundRead = Schemas["ClipSoundRead"];
export type SoundEngineRead = Schemas["SoundEngineRead"];
export type SceneClipEstimateRead = Schemas["SceneClipEstimateRead"];
export type SceneClipChangeRead = Schemas["SceneClipChangeRead"];
export type SpendingRead = Schemas["SpendingRead"];
export type CostKind = Schemas["CostKind"];
export type VideoPricingRead = Schemas["VideoPricingRead"];
export type VideoResolution = Schemas["VideoResolution"];
export type MouthMotion = Schemas["MouthMotion"];
export type AmbientMode = Schemas["AmbientMode"];
export type ClipSource = Schemas["ClipSource"];
export type ClipSourceOptionRead = Schemas["ClipSourceOptionRead"];
export type CharacterRegionRead = Schemas["CharacterRegionRead"];
export type CharacterRegionEdit = Schemas["CharacterRegionEdit"];
export type VideoEngineRead = Schemas["VideoEngineRead"];
export type VideoProviderName = Schemas["VideoProviderName"];
export type MusicTrackRead = Schemas["MusicTrackRead"];
export type MusicLibraryRead = Schemas["MusicLibraryRead"];
export type MusicRole = Schemas["MusicRole"];
export type MusicMode = Schemas["MusicMode"];
export type EpisodeMusicRead = Schemas["EpisodeMusicRead"];
export type MusicGenerateRequest = Schemas["MusicGenerateRequest"];
export type MeRead = Schemas["MeRead"];
export type WaitlistCreate = Schemas["WaitlistCreate"];
export type DeletionRef = Schemas["DeletionRef"];
export type DeletionType = DeletionRef["type"];
export type DeletionPreview = Schemas["DeletionPreview"];
export type DeletionPreviewItem = Schemas["DeletionPreviewItem"];
export type DeletionResult = Schemas["DeletionResult"];
export type CleanupList = Schemas["CleanupList"];
export type CleanupGroup = Schemas["CleanupGroup"];
export type CleanupVersion = Schemas["CleanupVersion"];
export type CleanupRef = Schemas["CleanupRef"];
export type CleanupResult = Schemas["CleanupResult"];
export type VoiceSamplesRead = Schemas["VoiceSamplesRead"];
export type StorageRead = Schemas["StorageRead"];
export type EmailPreferencesRead = Schemas["EmailPreferencesRead"];
export type EmailPreferencesUpdate = Schemas["EmailPreferencesUpdate"];
export type EmailUnsubscribeRead = Schemas["EmailUnsubscribeRead"];
export type WaitlistAccepted = Schemas["WaitlistAccepted"];
export type AuthConfigRead = Schemas["AuthConfigRead"];
export type CatalogRead = Schemas["CatalogRead"];
export type GiftOfferRead = Schemas["GiftOfferRead"];
export type GiftAvailableRead = Schemas["GiftAvailableRead"];
export type GiftClaimResult = Schemas["GiftClaimResult"];
// M51: in-app notifications (the bell and the pop-up).
export type NotificationItem = Schemas["NotificationItem"];
export type NotificationsRead = Schemas["NotificationsRead"];
export type NotificationEvent = NonNullable<NotificationItem["event"]>;
export type PlanRead = Schemas["PlanRead"];
export type PlanPriceRead = Schemas["PlanPriceRead"];
export type CreditPackRead = Schemas["CreditPackRead"];
export type BillingMeRead = Schemas["BillingMeRead"];
export type CreditBalanceRead = Schemas["CreditBalanceRead"];
export type SubscriptionRead = Schemas["SubscriptionRead"];
export type CheckoutStartRead = Schemas["CheckoutStartRead"];
export type CheckoutRead = Schemas["CheckoutRead"];
export type TransactionRead = Schemas["TransactionRead"];
export type CreditEntryRead = Schemas["CreditEntryRead"];
export type BillingInterval = Schemas["BillingInterval"];
export type FakeCheckoutOutcome = Schemas["FakeCheckoutComplete"]["outcome"];
export type AudioMixRead = Schemas["AudioMixRead"];
export type CompilationRead = Schemas["CompilationRead"];
export type CompilationCreate = Schemas["CompilationCreate"];
export type CompilationUpdate = Schemas["CompilationUpdate"];
export type CompilationChangeRead = Schemas["CompilationChangeRead"];
export type CompilationRenderAssetRead = Schemas["CompilationRenderAssetRead"];

interface ErrorEnvelope {
  error: { code: string; message: string; details: Record<string, unknown> };
}

/** M41: what else is known about a failed request (for the error ID and the dev details). */
export interface ApiErrorContext {
  /** The request's id (`details.request_id` or the `X-Request-ID` header). */
  requestId?: string | null;
  /** Seconds from `Retry-After` (429, 503). */
  retryAfterSeconds?: number | null;
  /** "GET /projects/…": shown only in development. */
  endpoint?: string | null;
  /** False when the answer was not our error envelope (e.g. the proxy's own 500). */
  hasEnvelope?: boolean;
}

export class ApiError extends Error {
  readonly requestId: string | null;
  readonly retryAfterSeconds: number | null;
  readonly endpoint: string | null;
  readonly hasEnvelope: boolean;

  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: Record<string, unknown> = {},
    context: ApiErrorContext = {},
  ) {
    super(message);
    this.name = "ApiError";
    const fromDetails = typeof details.request_id === "string" ? details.request_id : null;
    this.requestId = context.requestId ?? fromDetails;
    this.retryAfterSeconds = context.retryAfterSeconds ?? null;
    this.endpoint = context.endpoint ?? null;
    this.hasEnvelope = context.hasEnvelope ?? true;
  }
}

/** M41: `fetch` rejected (no answer at all). A `TypeError` like fetch's own, so every
 * existing network check still recognises it. */
export class NetworkError extends TypeError {
  constructor(
    readonly endpoint: string,
    readonly reason: unknown,
  ) {
    super(reason instanceof Error ? reason.message : "Network request failed");
    this.name = "NetworkError";
  }
}

/** `Retry-After` in whole seconds (only the delta-seconds form is used by our server). */
export function parseRetryAfter(value: string | null): number | null {
  if (value === null || !/^\d+$/.test(value.trim())) {
    return null;
  }
  return Number(value.trim());
}

function getApiBaseUrl(): string {
  const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;
  if (!baseUrl) {
    throw new Error("NEXT_PUBLIC_API_BASE_URL is not set. Copy .env.example to .env.");
  }
  return baseUrl;
}

function isErrorEnvelope(body: unknown): body is ErrorEnvelope {
  return (
    typeof body === "object" &&
    body !== null &&
    "error" in body &&
    typeof (body as ErrorEnvelope).error?.message === "string"
  );
}

/** The session's CSRF token cookie (readable by the page; `__Host-` in production). */
const CSRF_COOKIES = ["__Host-csrf", "csrf"];
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/** The CSRF token to echo in `X-CSRF-Token`, from the page's cookies; null without one. */
export function readCsrfToken(cookie: string): string | null {
  const values = new Map(
    cookie
      .split(";")
      .map((part) => part.trim().split("="))
      .filter((pair) => pair.length >= 2)
      .map(([name, ...rest]) => [name ?? "", decodeURIComponent(rest.join("="))] as const),
  );
  for (const name of CSRF_COOKIES) {
    const value = values.get(name);
    if (value) {
      return value;
    }
  }
  return null;
}

/** What went wrong with the session: signed out (401), or the 18+ confirmation is missing. */
export type AuthProblem = "signed_out" | "age_not_confirmed";

let onAuthProblem: (problem: AuthProblem) => void = () => undefined;

/** The app's reaction to a session problem (the auth gate redirects); none by default. */
export function setAuthProblemHandler(handler: (problem: AuthProblem) => void): () => void {
  onAuthProblem = handler;
  return () => {
    onAuthProblem = () => undefined;
  };
}

let onCreditProblem: (error: ApiError) => void = () => undefined;

/** M42: the app's reaction to `409 insufficient_credits` (the shell opens a dialog). */
export function setCreditProblemHandler(handler: (error: ApiError) => void): () => void {
  onCreditProblem = handler;
  return () => {
    onCreditProblem = () => undefined;
  };
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  // A FormData body sets its own multipart Content-Type (with the boundary).
  const isFormData = init?.body instanceof FormData;
  const method = (init?.method ?? "GET").toUpperCase();
  const csrf =
    !SAFE_METHODS.has(method) && typeof document !== "undefined"
      ? readCsrfToken(document.cookie)
      : null;
  const headers: Record<string, string> = {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...(csrf ? { "X-CSRF-Token": csrf } : {}),
    ...(init?.headers as Record<string, string> | undefined),
  };
  const url = `${getApiBaseUrl()}${path}`;
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      credentials: "same-origin",
      headers,
    });
  } catch (error) {
    // M41: the request never got an answer (offline, or nothing listens); keep where it went.
    throw new NetworkError(`${method} ${path}`, error);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const context: ApiErrorContext = {
      requestId: response.headers.get("X-Request-ID"),
      retryAfterSeconds: parseRetryAfter(response.headers.get("Retry-After")),
      endpoint: `${method} ${path}`,
    };
    if (isErrorEnvelope(body)) {
      const { code, message, details } = body.error;
      if (!path.startsWith("/auth/")) {
        if (response.status === 401) {
          onAuthProblem("signed_out");
        } else if (response.status === 403 && details.reason === "age_not_confirmed") {
          onAuthProblem("age_not_confirmed");
        }
      }
      const error = new ApiError(response.status, code, message, details, context);
      if (code === "insufficient_credits") {
        onCreditProblem(error);
      }
      throw error;
    }
    throw new ApiError(
      response.status,
      "http_error",
      `Request failed (${response.status})`,
      {},
      {
        ...context,
        hasEnvelope: false,
      },
    );
  }
  return body as T;
}

// --- Sign-in ------------------------------------------------------------------------------

export function getMe(): Promise<MeRead> {
  return apiRequest<MeRead>("/auth/me");
}

/** M38: ask for access to the closed beta (the landing page form; no sign-in needed). The
 * answer is the same whether the request was stored or not. */
export function requestAccess(body: WaitlistCreate): Promise<WaitlistAccepted> {
  return apiRequest<WaitlistAccepted>("/public/waitlist", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getAuthConfig(): Promise<AuthConfigRead> {
  return apiRequest<AuthConfigRead>("/auth/config");
}

/** Where the browser goes to sign in with Google (a full page navigation). M43: an invite
 * code from `/sign-in?invite=` travels with it; M46: so does `next`, where the callback
 * lands afterwards (the server checks it again). */
export function googleSignInUrl(invite: string | null = null, next: string | null = null): string {
  const params = new URLSearchParams();
  if (invite) {
    params.set("invite", invite);
  }
  if (next) {
    params.set("next", next);
  }
  const query = params.size > 0 ? `?${params.toString()}` : "";
  return `${getApiBaseUrl()}/auth/google/login${query}`;
}

/** Development only: sign in by email (the server answers 404 when it is off). */
export function devLogin({
  email,
  invite = null,
}: {
  email: string;
  invite?: string | null;
}): Promise<MeRead> {
  return apiRequest<MeRead>("/auth/dev-login", {
    method: "POST",
    body: JSON.stringify(invite ? { email, invite } : { email }),
  });
}

export function confirmAge(): Promise<MeRead> {
  return apiRequest<MeRead>("/auth/confirm-age", { method: "POST" });
}

export function signOut(): Promise<void> {
  return apiRequest<void>("/auth/logout", { method: "POST" });
}

export function signOutEverywhere(): Promise<void> {
  return apiRequest<void>("/auth/logout-all", { method: "POST" });
}

// --- Plans and credits (M42) ---------------------------------------------------------------

export function getCatalog(): Promise<CatalogRead> {
  return apiRequest<CatalogRead>("/billing/catalog");
}

export function getBillingMe(): Promise<BillingMeRead> {
  return apiRequest<BillingMeRead>("/billing/me");
}

/** M47: the gift offered to the signed-in user (null when there is none). */
export function getAvailableGift(): Promise<GiftAvailableRead> {
  return apiRequest<GiftAvailableRead>("/gifts/available");
}

// --- Notifications (M51) --------------------------------------------------------------------

/** The newest 50 notifications, the unread count, and the next pop-up. */
export function getNotifications(): Promise<NotificationsRead> {
  return apiRequest<NotificationsRead>("/notifications");
}

/** The bell's panel was opened: everything in it counts as seen. */
export function markNotificationsSeen(): Promise<void> {
  return apiRequest<void>("/notifications/seen", { method: "POST" });
}

export function markAllNotificationsRead(): Promise<void> {
  return apiRequest<void>("/notifications/read-all", { method: "POST" });
}

export function markNotificationRead(notificationId: string): Promise<void> {
  return apiRequest<void>(`/notifications/${notificationId}/read`, { method: "POST" });
}

/** Its pop-up opened: it never opens again. */
export function markNotificationPopupShown(notificationId: string): Promise<void> {
  return apiRequest<void>(`/notifications/${notificationId}/popup-shown`, { method: "POST" });
}

/** M47: accept an offered gift; its credits go to the lasting bucket. */
export function claimGift(giftId: string): Promise<GiftClaimResult> {
  return apiRequest<GiftClaimResult>("/gifts/claim", {
    method: "POST",
    body: JSON.stringify({ gift_id: giftId }),
  });
}

/** M47: redeem a gift code. */
export function redeemGift(code: string): Promise<GiftClaimResult> {
  return apiRequest<GiftClaimResult>("/gifts/redeem", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

/** Starts a checkout for a plan's price or a credit pack. */
export function startCheckout(
  body: ({ plan_price_id: string } | { credit_pack_id: string }) & { coupon_code?: string },
): Promise<CheckoutStartRead> {
  return apiRequest<CheckoutStartRead>("/billing/checkout", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getCheckout(checkoutId: string): Promise<CheckoutRead> {
  return apiRequest<CheckoutRead>(`/billing/checkout/${checkoutId}`);
}

/** Development only (the fake provider): finish a checkout as the payment page would. */
export function completeFakeCheckout(
  checkoutId: string,
  outcome: FakeCheckoutOutcome,
): Promise<CheckoutRead> {
  return apiRequest<CheckoutRead>(`/billing/fake/sessions/${checkoutId}/complete`, {
    method: "POST",
    body: JSON.stringify({ outcome }),
  });
}

export function changePlan(planPriceId: string): Promise<Schemas["PlanChangeRead"]> {
  return apiRequest<Schemas["PlanChangeRead"]>("/billing/subscription/change", {
    method: "POST",
    body: JSON.stringify({ plan_price_id: planPriceId }),
  });
}

export function cancelSubscription(): Promise<BillingMeRead> {
  return apiRequest<BillingMeRead>("/billing/subscription/cancel", { method: "POST" });
}

export function resumeSubscription(): Promise<BillingMeRead> {
  return apiRequest<BillingMeRead>("/billing/subscription/resume", { method: "POST" });
}

export async function getPortalUrl(): Promise<string | null> {
  return (await apiRequest<Schemas["PortalRead"]>("/billing/portal")).url;
}

export async function listTransactions(): Promise<TransactionRead[]> {
  return (await apiRequest<Schemas["TransactionList"]>("/billing/transactions")).items;
}

export async function listCreditEntries(): Promise<CreditEntryRead[]> {
  return (await apiRequest<Schemas["CreditEntryList"]>("/billing/credits")).items;
}

/** Deletes the account (the user typed their email to confirm). */
export function deleteAccount(confirmEmail: string): Promise<void> {
  return apiRequest<void>("/account", {
    method: "DELETE",
    body: JSON.stringify({ confirm_email: confirmEmail }),
  });
}

export function getHealth(): Promise<HealthRead> {
  return apiRequest<HealthRead>("/health");
}

/** M43: maintenance, paused engines, and the announcements shown now. */
export function getPlatformStatus(): Promise<PlatformStatusRead> {
  return apiRequest<PlatformStatusRead>("/status");
}

/** M43: the features an admin switched off for the signed-in user. */
export function getFeatures(): Promise<FeaturesRead> {
  return apiRequest<FeaturesRead>("/features");
}

export async function listProjects(): Promise<ProjectSummary[]> {
  const body = await apiRequest<Schemas["ProjectList"]>("/projects");
  return body.projects;
}

/** Projects and episodes with something waiting for the user's review, latest first. */
export async function listReviewQueue(): Promise<ProjectSummary[]> {
  const body = await apiRequest<Schemas["ProjectList"]>("/review-queue");
  return body.projects;
}

export function getProject(projectId: string): Promise<ProjectRead> {
  return apiRequest<ProjectRead>(`/projects/${projectId}`);
}

export function createProject(body: ProjectCreate): Promise<ProjectRead> {
  return apiRequest<ProjectRead>("/projects", { method: "POST", body: JSON.stringify(body) });
}

/** The project plus what the change made stale (a voice change: the audio spoken with it). */
export function updateProject(projectId: string, body: ProjectUpdate): Promise<ProjectChangeRead> {
  return apiRequest<ProjectChangeRead>(`/projects/${projectId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function deleteProject(projectId: string): Promise<void> {
  return apiRequest<void>(`/projects/${projectId}`, { method: "DELETE" });
}

export function advanceProject(projectId: string): Promise<ProjectRead> {
  return apiRequest<ProjectRead>(`/projects/${projectId}/advance`, { method: "POST" });
}

export type ScriptGenerate = Schemas["ScriptGenerate"];
export type StoryOutlineRead = Schemas["StoryOutlineRead"];

/** M33: the outline the current script was written from, or null. */
export function getScriptOutline(projectId: string): Promise<StoryOutlineRead | null> {
  return apiRequest<StoryOutlineRead | null>(`/projects/${projectId}/script/outline`);
}

/** Without a body the script is written from the topic. */
export function generateScript(projectId: string, body?: ScriptGenerate): Promise<JobRead> {
  return apiRequest<JobRead>(`/projects/${projectId}/script/generate`, {
    method: "POST",
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
}

/** The user's own image as the scene's new version (waiting for review). M52: the server
 * refuses it (422) unless every person in it agreed to the use of their likeness. */
export function uploadSceneImage(
  sceneId: string,
  file: File,
  hasLikenessConsent: boolean,
): Promise<SceneRead> {
  const body = new FormData();
  body.append("file", file);
  body.append("likeness_consent", hasLikenessConsent ? "true" : "false");
  return apiRequest<SceneRead>(`/scenes/${sceneId}/image/upload`, { method: "POST", body });
}

/** The user's own video as the scene's clip: a free job checks and converts it. */
export function uploadSceneClip(sceneId: string, file: File): Promise<JobRead> {
  const body = new FormData();
  body.append("file", file);
  return apiRequest<JobRead>(`/scenes/${sceneId}/clip/upload`, { method: "POST", body });
}

export function approveProjectScript(projectId: string): Promise<ProjectRead> {
  return apiRequest<ProjectRead>(`/projects/${projectId}/script/approve`, { method: "POST" });
}

/** What a stage's "approve everything waiting" covers. */
export type PendingKind = "images" | "audio" | "clips";

/** Approve every image, audio (episode: line audio), or clip of the project waiting for review. */
export function approveProjectPending(projectId: string, kind: PendingKind): Promise<ProjectRead> {
  return apiRequest<ProjectRead>(`/projects/${projectId}/${kind}/approve`, { method: "POST" });
}

export function addScene(projectId: string, body: SceneCreate): Promise<SceneChangeRead> {
  return apiRequest<SceneChangeRead>(`/projects/${projectId}/scenes`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function updateScene(sceneId: string, body: SceneUpdate): Promise<SceneChangeRead> {
  return apiRequest<SceneChangeRead>(`/scenes/${sceneId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function deleteScene(sceneId: string): Promise<void> {
  return apiRequest<void>(`/scenes/${sceneId}`, { method: "DELETE" });
}

/** Split a scene in two at `at` (narration: a character offset; episode: a line index). */
export function splitScene(sceneId: string, at: number): Promise<Schemas["SceneSplitRead"]> {
  return apiRequest<Schemas["SceneSplitRead"]>(`/scenes/${sceneId}/split`, {
    method: "POST",
    body: JSON.stringify({ at }),
  });
}

/** Queue a rewrite suggestion of a scene's script; the finished job carries `scene_rewrite`. */
export function rewriteScene(sceneId: string, instruction: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/scenes/${sceneId}/rewrite`, {
    method: "POST",
    body: JSON.stringify({ instruction }),
  });
}

export type SceneRewrite = Schemas["SceneRewriteRead"];

/** Join the next scene into this one (the next scene and its media are deleted). */
export function mergeNextScene(sceneId: string): Promise<SceneChangeRead> {
  return apiRequest<SceneChangeRead>(`/scenes/${sceneId}/merge-next`, { method: "POST" });
}

export function approveSceneScript(sceneId: string): Promise<SceneRead> {
  return apiRequest<SceneRead>(`/scenes/${sceneId}/script/approve`, { method: "POST" });
}

/** Absolute URL of a media `file_url` (those are relative to the API base URL). */
export function mediaUrl(fileUrl: string): string {
  // M28: an ElevenLabs voice preview is an absolute https URL of ElevenLabs' own.
  if (fileUrl.startsWith("https://")) {
    return fileUrl;
  }
  return `${getApiBaseUrl()}${fileUrl}`;
}

/** First call queues only scene 1 until its image is approved (see `is_awaiting_reference`). */
export function generateImages(
  projectId: string,
  { skipReference }: { skipReference: boolean },
): Promise<ImagesQueuedRead> {
  return apiRequest<ImagesQueuedRead>(`/projects/${projectId}/images/generate`, {
    method: "POST",
    body: JSON.stringify({ skip_reference: skipReference }),
  });
}

/** M36: with `sourceSceneId` (and an instruction) the new version is an edit of that earlier
 * scene's approved image. */
export function regenerateImage(
  sceneId: string,
  instruction?: string,
  reason?: RegenerateReasonBody,
  sourceSceneId?: string,
): Promise<JobRead> {
  const body = {
    ...(instruction ? { instruction } : {}),
    ...(reason ? { reason } : {}),
    ...(sourceSceneId ? { source_scene_id: sourceSceneId } : {}),
  };
  return apiRequest<JobRead>(`/scenes/${sceneId}/image/regenerate`, {
    method: "POST",
    ...(instruction || reason ? { body: JSON.stringify(body) } : {}),
  });
}

/** M36: what "Use this version again" can bring back: a scene's draft current version. */
export type ReusableKind = "image" | "end_frame" | "clip" | "audio";

const REUSE_PATHS: Record<ReusableKind, string> = {
  image: "image/reuse",
  end_frame: "end-frame/reuse",
  clip: "clip/reuse",
  audio: "audio/reuse",
};

/** M36: a draft current version with a file goes back to review when its inputs are
 * unchanged (409 `inputs_changed` otherwise, with `details.changed`). */
export function reuseSceneVersion(sceneId: string, kind: ReusableKind): Promise<SceneChangeRead> {
  return apiRequest<SceneChangeRead>(`/scenes/${sceneId}/${REUSE_PATHS[kind]}`, {
    method: "POST",
  });
}

/** M36: the same for a dialogue line's draft current audio. */
export function reuseLineAudio(lineId: string): Promise<LineChangeRead> {
  return apiRequest<LineChangeRead>(`/lines/${lineId}/audio/reuse`, { method: "POST" });
}

export function approveImage(sceneId: string): Promise<SceneRead> {
  return apiRequest<SceneRead>(`/scenes/${sceneId}/image/approve`, { method: "POST" });
}

export async function listImageVersions(sceneId: string): Promise<ImageAssetRead[]> {
  const body = await apiRequest<Schemas["ImageAssetList"]>(`/scenes/${sceneId}/images`);
  return body.images;
}

export function restoreImageVersion(sceneId: string, assetId: string): Promise<SceneChangeRead> {
  return apiRequest<SceneChangeRead>(`/scenes/${sceneId}/images/${assetId}/restore`, {
    method: "POST",
  });
}

// --- M36: versions of scene audio, line audio, and renders ---------------------------------

/** Every audio version of a narration scene, newest first. */
export async function listSceneAudioVersions(sceneId: string): Promise<AudioAssetRead[]> {
  const body = await apiRequest<Schemas["AudioAssetList"]>(`/scenes/${sceneId}/audio`);
  return body.audio;
}

export function restoreSceneAudioVersion(
  sceneId: string,
  assetId: string,
): Promise<SceneChangeRead> {
  return apiRequest<SceneChangeRead>(`/scenes/${sceneId}/audio/${assetId}/restore`, {
    method: "POST",
  });
}

/** Every audio version of a dialogue line, newest first. */
export async function listLineAudioVersions(lineId: string): Promise<LineAudioAssetRead[]> {
  const body = await apiRequest<Schemas["LineAudioAssetList"]>(`/lines/${lineId}/audio`);
  return body.audio;
}

export function restoreLineAudioVersion(lineId: string, assetId: string): Promise<LineChangeRead> {
  return apiRequest<LineChangeRead>(`/lines/${lineId}/audio/${assetId}/restore`, {
    method: "POST",
  });
}

/** Every render version of a project, newest first. */
export async function listRenderVersions(projectId: string): Promise<RenderAssetRead[]> {
  const body = await apiRequest<Schemas["RenderAssetList"]>(`/projects/${projectId}/renders`);
  return body.renders;
}

export function restoreRenderVersion(
  projectId: string,
  assetId: string,
): Promise<ProjectChangeRead> {
  return apiRequest<ProjectChangeRead>(`/projects/${projectId}/renders/${assetId}/restore`, {
    method: "POST",
  });
}

// --- M36: prices of paid buttons, and cancelling a job -----------------------------------

export type ProjectEstimatesRead = Schemas["ProjectEstimatesRead"];
export type SceneEstimatesRead = Schemas["SceneEstimatesRead"];

/** What each paid button of the project costs, and what each stage still costs. */
export function getProjectEstimates(projectId: string): Promise<ProjectEstimatesRead> {
  return apiRequest<ProjectEstimatesRead>(`/projects/${projectId}/estimates`);
}

/** The price of one character design view. */
export function getSeriesEstimates(seriesId: string): Promise<Schemas["SeriesEstimatesRead"]> {
  return apiRequest<Schemas["SeriesEstimatesRead"]>(`/series/${seriesId}/estimates`);
}

/** Cancel a queued job (409 `job_running` while it runs). */
export function cancelJob(jobId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/jobs/${jobId}/cancel`, { method: "POST" });
}

/** Text of a media file, e.g. an audio version's subtitles (`subtitle_url`). */
export async function fetchMediaText(fileUrl: string): Promise<string> {
  const response = await fetch(mediaUrl(fileUrl));
  if (!response.ok) {
    throw new ApiError(response.status, "http_error", `Request failed (${response.status})`);
  }
  return response.text();
}

/** M36: the bytes of a media file (a speech file for its waveform). */
export async function fetchMediaBytes(fileUrl: string): Promise<ArrayBuffer> {
  const response = await fetch(mediaUrl(fileUrl));
  if (!response.ok) {
    throw new ApiError(response.status, "http_error", `Request failed (${response.status})`);
  }
  return response.arrayBuffer();
}

/** `includeExisting` queues a new version for every scene, e.g. after a voice or style change. */
export async function generateAudio(
  projectId: string,
  { includeExisting }: { includeExisting: boolean },
): Promise<JobRead[]> {
  const body = await apiRequest<Schemas["JobList"]>(`/projects/${projectId}/audio/generate`, {
    method: "POST",
    body: JSON.stringify({ include_existing: includeExisting }),
  });
  return body.jobs;
}

export function regenerateAudio(sceneId: string, reason?: RegenerateReasonBody): Promise<JobRead> {
  return apiRequest<JobRead>(`/scenes/${sceneId}/audio/regenerate`, {
    method: "POST",
    ...(reason ? { body: JSON.stringify({ reason }) } : {}),
  });
}

export function approveAudio(sceneId: string): Promise<SceneRead> {
  return apiRequest<SceneRead>(`/scenes/${sceneId}/audio/approve`, { method: "POST" });
}

export function getJob(jobId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/jobs/${jobId}`);
}

export async function listActiveJobs(projectId: string): Promise<JobRead[]> {
  const body = await apiRequest<Schemas["JobList"]>(`/projects/${projectId}/jobs?status=active`);
  return body.jobs;
}

/** The user's jobs across every project, series, and account: `active` (queued and running,
 * oldest first) or `recent` (the last 20 finished, newest first). */
export async function listAccountJobs(status: "active" | "recent"): Promise<AccountJobRead[]> {
  const body = await apiRequest<Schemas["AccountJobList"]>(`/account/jobs?status=${status}`);
  return body.jobs;
}

/** What the user's paid generations cost per calendar month (UTC) and kind, oldest first. */
export function getAccountSpending(months: number): Promise<AccountSpendingRead> {
  return apiRequest<AccountSpendingRead>(`/account/spending?months=${months}`);
}

/** M33: how often the user regenerated with each reason, most frequent first. */
export function getRegenerations(): Promise<RegenerationCountList> {
  return apiRequest<RegenerationCountList>("/account/regenerations");
}

/** Review / stale / failed / running over the user's work in progress, also per project. */
export function getAccountOverview(): Promise<AccountOverviewRead> {
  return apiRequest<AccountOverviewRead>("/account/overview");
}

/** The user's latest finished jobs and voice replacements, newest first. */
export async function listAccountEvents(limit: number): Promise<AccountEventRead[]> {
  const body = await apiRequest<Schemas["AccountEventList"]>(`/account/events?limit=${limit}`);
  return body.events;
}

export async function listVoices(
  provider: TtsProviderName,
  language: string,
): Promise<VoiceRead[]> {
  const params = new URLSearchParams({ provider, language });
  const body = await apiRequest<Schemas["VoiceList"]>(`/voices?${params.toString()}`);
  return body.voices;
}

/** A prebuilt voice's stored sample in `language`, or the job making it (ask again when it
 * has succeeded). The first sample of a voice is a small paid TTS call with the user's key. */
export function requestVoiceSample(voiceName: string, language: string): Promise<VoiceSampleRead> {
  return apiRequest<VoiceSampleRead>("/voice-samples", {
    method: "POST",
    body: JSON.stringify({ voice_name: voiceName, language }),
  });
}

export async function listTtsProviders(): Promise<TtsProviderRead[]> {
  const body = await apiRequest<Schemas["TtsProviderList"]>("/tts-providers");
  return body.providers;
}

/** Whose voice replacement notices: a series (narrator and characters) or a narration project. */
export type VoiceReplacementOwner = { seriesId: string } | { projectId: string };

export async function listVoiceReplacements(
  owner: VoiceReplacementOwner,
): Promise<VoiceReplacementRead[]> {
  const params = new URLSearchParams(
    "seriesId" in owner ? { series_id: owner.seriesId } : { project_id: owner.projectId },
  );
  const body = await apiRequest<Schemas["VoiceReplacementList"]>(
    `/voice-replacements?${params.toString()}`,
  );
  return body.replacements;
}

export function dismissVoiceReplacement(replacementId: string): Promise<void> {
  return apiRequest(`/voice-replacements/${replacementId}/dismiss`, { method: "POST" });
}

export type CaptionStyle = "plain" | "highlight";

export function startRender(
  projectId: string,
  {
    burnSubtitles,
    captionStyle = "plain",
  }: { burnSubtitles: boolean; captionStyle?: CaptionStyle },
): Promise<JobRead> {
  return apiRequest<JobRead>(`/projects/${projectId}/render`, {
    method: "POST",
    body: JSON.stringify({ burn_subtitles: burnSubtitles, caption_style: captionStyle }),
  });
}

export type PublishKitRead = Schemas["PublishKitRead"];
export type PublishKitUpdate = Schemas["PublishKitUpdate"];

export function getPublishKit(projectId: string): Promise<PublishKitRead> {
  return apiRequest<PublishKitRead>(`/projects/${projectId}/publish-kit`);
}

/** Write the title, description, tags, and chapters (a small paid text call). */
export function generatePublishKit(projectId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/projects/${projectId}/publish-kit/generate`, { method: "POST" });
}

export function updatePublishKit(
  projectId: string,
  body: PublishKitUpdate,
): Promise<PublishKitRead> {
  return apiRequest<PublishKitRead>(`/projects/${projectId}/publish-kit`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

/** Draw a thumbnail from the title and the first scene's image (one paid image call). */
export function generateThumbnail(projectId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/projects/${projectId}/thumbnail/generate`, { method: "POST" });
}

/** A copy of the video in another language; the returned job belongs to the copy. */
export function dubProject(projectId: string, language: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/projects/${projectId}/dub`, {
    method: "POST",
    body: JSON.stringify({ language }),
  });
}

export type ShortRead = Schemas["ShortRead"];
export type ShortCreate = Schemas["ShortCreate"];

export async function listShorts(projectId: string): Promise<ShortRead[]> {
  const body = await apiRequest<Schemas["ShortList"]>(`/projects/${projectId}/shorts`);
  return body.shorts;
}

/** A vertical short of chosen scenes, cut from the finished render (free). */
export function createShort(projectId: string, body: ShortCreate): Promise<JobRead> {
  return apiRequest<JobRead>(`/projects/${projectId}/shorts`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function deleteShort(shortId: string): Promise<void> {
  return apiRequest<void>(`/shorts/${shortId}`, { method: "DELETE" });
}

/** M38: what deleting these would free, and which of them cannot go now (and why). */
export function previewDeletion(items: DeletionRef[]): Promise<DeletionPreview> {
  return apiRequest<DeletionPreview>("/deletions/preview", {
    method: "POST",
    body: JSON.stringify({ items }),
  });
}

/** M38: delete up to 50 things at once; the ones that cannot go now are skipped, with why. */
export function deleteItems(items: DeletionRef[]): Promise<DeletionResult> {
  return apiRequest<DeletionResult>("/deletions", {
    method: "POST",
    body: JSON.stringify({ items }),
  });
}

/** M38: old versions nobody needs, by project and series, with the space each frees. */
export function getCleanup(): Promise<CleanupList> {
  return apiRequest<CleanupList>("/account/cleanup");
}

/** M38: delete the chosen old versions (the server decides again which may go). */
export function runCleanup(items: CleanupRef[]): Promise<CleanupResult> {
  return apiRequest<CleanupResult>("/account/cleanup", {
    method: "POST",
    body: JSON.stringify({ items }),
  });
}

/** M38: every thumbnail of a project (409 while one is being drawn). */
export function deleteThumbnails(projectId: string): Promise<void> {
  return apiRequest<void>(`/projects/${projectId}/thumbnail`, { method: "DELETE" });
}

/** M38: the publish kit and its thumbnails (409 while it is being written). */
export function deletePublishKit(projectId: string): Promise<void> {
  return apiRequest<void>(`/projects/${projectId}/publish-kit`, { method: "DELETE" });
}

/** M38: the space the user's stored voice samples take. */
/** M38: the user's stored bytes against their quota, and when they were last counted. */
export function getStorage(): Promise<StorageRead> {
  return apiRequest<StorageRead>("/account/storage");
}

/** M50: which emails the signed-in user gets besides account mail (Studio, Credits). */
export function getEmailPreferences(): Promise<EmailPreferencesRead> {
  return apiRequest<EmailPreferencesRead>("/account/email-preferences");
}

export function updateEmailPreferences(
  body: EmailPreferencesUpdate,
): Promise<EmailPreferencesRead> {
  return apiRequest<EmailPreferencesRead>("/account/email-preferences", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

/** M50 (public): what an email's unsubscribe link would turn off; changes nothing. */
export function readUnsubscribeLink(token: string): Promise<EmailUnsubscribeRead> {
  return apiRequest<EmailUnsubscribeRead>(
    `/email/unsubscribe?${new URLSearchParams({ token }).toString()}`,
  );
}

/** M50 (public): turn the link's kind of email off (idempotent). */
export function unsubscribeWithLink(token: string): Promise<EmailUnsubscribeRead> {
  return apiRequest<EmailUnsubscribeRead>(
    `/email/unsubscribe?${new URLSearchParams({ token }).toString()}`,
    { method: "POST" },
  );
}

export function getVoiceSamples(): Promise<VoiceSamplesRead> {
  return apiRequest<VoiceSamplesRead>("/account/voice-samples");
}

/** M38: delete every stored voice sample (409 while one is being made). */
export function deleteVoiceSamples(): Promise<void> {
  return apiRequest<void>("/account/voice-samples", { method: "DELETE" });
}

export function approveRender(projectId: string): Promise<ProjectRead> {
  return apiRequest<ProjectRead>(`/projects/${projectId}/render/approve`, { method: "POST" });
}

/** Absolute URL that downloads a media file as an attachment (renders: named after the project). */
export function downloadUrl(fileUrl: string): string {
  return `${mediaUrl(fileUrl)}${fileUrl.includes("?") ? "&" : "?"}download=true`;
}

/** Episode: reopen a completed (frozen) episode; what changed since goes back to draft. */
export function reopenEpisode(projectId: string): Promise<ProjectChangeRead> {
  return apiRequest<ProjectChangeRead>(`/projects/${projectId}/reopen`, { method: "POST" });
}

export function addCastMember(projectId: string, characterId: string): Promise<ProjectRead> {
  return apiRequest<ProjectRead>(`/projects/${projectId}/cast`, {
    method: "POST",
    body: JSON.stringify({ character_id: characterId }),
  });
}

/** M34b, narration: how a library character is drawn; its scenes' images go to draft. */
export function updateCastLook(
  projectId: string,
  characterId: string,
  look: CastLook,
): Promise<ProjectChangeRead> {
  return apiRequest<ProjectChangeRead>(`/projects/${projectId}/cast/${characterId}`, {
    method: "PATCH",
    body: JSON.stringify({ look }),
  });
}

/** M37: another library character takes this one's place, scenes, and name in the prompts. */
export function replaceCastMember(
  projectId: string,
  characterId: string,
  withCharacterId: string,
): Promise<ProjectChangeRead> {
  return apiRequest<ProjectChangeRead>(`/projects/${projectId}/cast/${characterId}/replace`, {
    method: "POST",
    body: JSON.stringify({ with_character_id: withCharacterId }),
  });
}

export function removeCastMember(projectId: string, characterId: string): Promise<void> {
  return apiRequest<void>(`/projects/${projectId}/cast/${characterId}`, { method: "DELETE" });
}

// --- Series -------------------------------------------------------------------------------

export async function listSeries(): Promise<SeriesSummary[]> {
  const body = await apiRequest<Schemas["SeriesList"]>("/series");
  return body.series;
}

export function getSeries(seriesId: string): Promise<SeriesRead> {
  return apiRequest<SeriesRead>(`/series/${seriesId}`);
}

export function createSeries(body: SeriesCreate): Promise<SeriesRead> {
  return apiRequest<SeriesRead>("/series", { method: "POST", body: JSON.stringify(body) });
}

/** The series plus what the change made stale, including every replaced character voice. */
export function updateSeries(seriesId: string, body: SeriesUpdate): Promise<SeriesChangeRead> {
  return apiRequest<SeriesChangeRead>(`/series/${seriesId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function deleteSeries(seriesId: string): Promise<void> {
  return apiRequest<void>(`/series/${seriesId}`, { method: "DELETE" });
}

/** PNG, JPEG, or WEBP (detected from the content); 413 when too large, 409 when full. */
export function uploadStyleImage(seriesId: string, file: File): Promise<StyleImageRead> {
  const body = new FormData();
  body.append("file", file);
  return apiRequest<StyleImageRead>(`/series/${seriesId}/style-images`, { method: "POST", body });
}

export function deleteStyleImage(seriesId: string, imageId: string): Promise<void> {
  return apiRequest<void>(`/series/${seriesId}/style-images/${imageId}`, { method: "DELETE" });
}

export interface LocationUpload {
  file: File;
  name: string;
  description: string;
}

/** A location from an uploaded image (PNG, JPEG, or WEBP; 413 too large, 409 when full). */
export function uploadLocation(seriesId: string, upload: LocationUpload): Promise<LocationRead> {
  const body = new FormData();
  body.append("file", upload.file);
  body.append("name", upload.name);
  body.append("description", upload.description);
  return apiRequest<LocationRead>(`/series/${seriesId}/locations`, { method: "POST", body });
}

/** Save an episode scene's approved image as a location of its series. */
export function saveSceneAsLocation(
  seriesId: string,
  body: Schemas["LocationFromScene"],
): Promise<LocationRead> {
  return apiRequest<LocationRead>(`/series/${seriesId}/locations/from-scene`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function updateLocation(locationId: string, body: LocationUpdate): Promise<LocationRead> {
  return apiRequest<LocationRead>(`/locations/${locationId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

/** 409 while a scene is set in it. */
export function deleteLocation(locationId: string): Promise<void> {
  return apiRequest<void>(`/locations/${locationId}`, { method: "DELETE" });
}

export async function listEpisodes(seriesId: string): Promise<ProjectSummary[]> {
  const body = await apiRequest<Schemas["ProjectList"]>(`/series/${seriesId}/episodes`);
  return body.projects;
}

export function createEpisode(seriesId: string, body: EpisodeCreate): Promise<ProjectRead> {
  return apiRequest<ProjectRead>(`/series/${seriesId}/episodes`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function listActiveSeriesJobs(seriesId: string): Promise<JobRead[]> {
  const body = await apiRequest<Schemas["JobList"]>(`/series/${seriesId}/jobs?status=active`);
  return body.jobs;
}

/** Recent series jobs, newest first (e.g. the last ZIP export). */
export async function listSeriesJobs(seriesId: string): Promise<JobRead[]> {
  const body = await apiRequest<Schemas["JobList"]>(`/series/${seriesId}/jobs`);
  return body.jobs;
}

// --- Music --------------------------------------------------------------------------------

/** Whose music library: a series' (its episodes play it) or a narration project's own. */
export interface MusicOwner {
  kind: "series" | "project";
  id: string;
}

function musicPath(owner: MusicOwner): string {
  return owner.kind === "series" ? `/series/${owner.id}/music` : `/projects/${owner.id}/music`;
}

export function getMusicLibrary(owner: MusicOwner): Promise<MusicLibraryRead> {
  return apiRequest<MusicLibraryRead>(musicPath(owner));
}

/** MP3, WAV, or M4A (detected from the content); the user confirms the rights to it. */
export function uploadMusic(
  owner: MusicOwner,
  upload: { file: File; role: MusicRole; title: string; rightsConfirmed: boolean },
): Promise<JobRead> {
  const body = new FormData();
  body.append("file", upload.file);
  body.append("role", upload.role);
  body.append("title", upload.title);
  body.append("rights_confirmed", String(upload.rightsConfirmed));
  return apiRequest<JobRead>(`${musicPath(owner)}/upload`, { method: "POST", body });
}

/** A paid generation: `expected_cost_usd` is the price the user was shown. */
export function generateMusic(owner: MusicOwner, body: MusicGenerateRequest): Promise<JobRead> {
  return apiRequest<JobRead>(`${musicPath(owner)}/generate`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function approveMusicTrack(trackId: string): Promise<MusicTrackRead> {
  return apiRequest<MusicTrackRead>(`/music-tracks/${trackId}/approve`, { method: "POST" });
}

export function deleteMusicTrack(trackId: string): Promise<void> {
  return apiRequest<void>(`/music-tracks/${trackId}`, { method: "DELETE" });
}

// --- Export -------------------------------------------------------------------------------

/** Queues a ZIP of every completed episode (409 when none is completed). */
export function exportSeriesZip(seriesId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/series/${seriesId}/exports/zip`, { method: "POST" });
}

/** Absolute URL of a succeeded export's ZIP (sent as an attachment). */
export function seriesZipUrl(seriesId: string, jobId: string): string {
  return `${getApiBaseUrl()}/series/${seriesId}/exports/${jobId}/file`;
}

export async function listCompilations(seriesId: string): Promise<CompilationRead[]> {
  const body = await apiRequest<Schemas["CompilationList"]>(`/series/${seriesId}/compilations`);
  return body.compilations;
}

export function createCompilation(
  seriesId: string,
  body: CompilationCreate,
): Promise<CompilationRead> {
  return apiRequest<CompilationRead>(`/series/${seriesId}/compilations`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** The compilation plus its render when the change made it draft. */
export function updateCompilation(
  compilationId: string,
  body: CompilationUpdate,
): Promise<CompilationChangeRead> {
  return apiRequest<CompilationChangeRead>(`/compilations/${compilationId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function deleteCompilation(compilationId: string): Promise<void> {
  return apiRequest<void>(`/compilations/${compilationId}`, { method: "DELETE" });
}

export function renderCompilation(compilationId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/compilations/${compilationId}/render`, { method: "POST" });
}

export function approveCompilationRender(compilationId: string): Promise<CompilationRead> {
  return apiRequest<CompilationRead>(`/compilations/${compilationId}/render/approve`, {
    method: "POST",
  });
}

// --- Characters ---------------------------------------------------------------------------

export function addCharacter(seriesId: string, body: CharacterCreate): Promise<CharacterRead> {
  return apiRequest<CharacterRead>(`/series/${seriesId}/characters`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function updateCharacter(
  characterId: string,
  body: CharacterUpdate,
): Promise<CharacterChangeRead> {
  return apiRequest<CharacterChangeRead>(`/characters/${characterId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function deleteCharacter(characterId: string): Promise<void> {
  return apiRequest<void>(`/characters/${characterId}`, { method: "DELETE" });
}

export function setCharacterArchived(
  characterId: string,
  isArchived: boolean,
): Promise<CharacterRead> {
  const action = isArchived ? "archive" : "unarchive";
  return apiRequest<CharacterRead>(`/characters/${characterId}/${action}`, { method: "POST" });
}

/** A new version of one view (also the first); a turnaround view needs an approved main. */
export function regenerateDesign(characterId: string, view: CharacterView): Promise<JobRead> {
  return apiRequest<JobRead>(`/characters/${characterId}/designs/${view}/regenerate`, {
    method: "POST",
  });
}

/** Every turnaround view lacking one (none, draft, failed). */
export async function generateTurnaround(characterId: string): Promise<JobRead[]> {
  const body = await apiRequest<Schemas["JobList"]>(
    `/characters/${characterId}/turnaround/generate`,
    { method: "POST" },
  );
  return body.jobs;
}

export function approveDesign(characterId: string, view: CharacterView): Promise<CharacterRead> {
  return apiRequest<CharacterRead>(`/characters/${characterId}/designs/${view}/approve`, {
    method: "POST",
  });
}

export async function listDesignVersions(
  characterId: string,
  view: CharacterView,
): Promise<CharacterDesignAssetRead[]> {
  const body = await apiRequest<Schemas["CharacterDesignAssetList"]>(
    `/characters/${characterId}/designs/${view}`,
  );
  return body.designs;
}

export function restoreDesignVersion(
  characterId: string,
  view: CharacterView,
  assetId: string,
): Promise<CharacterChangeRead> {
  return apiRequest<CharacterChangeRead>(
    `/characters/${characterId}/designs/${view}/${assetId}/restore`,
    { method: "POST" },
  );
}

export function previewVoice(characterId: string, text: string | null): Promise<JobRead> {
  return apiRequest<JobRead>(`/characters/${characterId}/voice/preview`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

/** The sample of a succeeded preview job, relative to the API base (like `file_url`). */
export function voicePreviewFileUrl(characterId: string, jobId: string): string {
  return `/characters/${characterId}/voice/previews/${jobId}/file`;
}

// --- Dialogue lines -----------------------------------------------------------------------

export function addLine(sceneId: string, body: LineCreate): Promise<LineChangeRead> {
  return apiRequest<LineChangeRead>(`/scenes/${sceneId}/lines`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** Only the fields sent change; `character_id: null` makes it a narrator line. */
export function updateLine(lineId: string, body: LineUpdate): Promise<LineChangeRead> {
  return apiRequest<LineChangeRead>(`/lines/${lineId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function deleteLine(lineId: string): Promise<void> {
  return apiRequest<void>(`/lines/${lineId}`, { method: "DELETE" });
}

export function regenerateLineAudio(
  lineId: string,
  reason?: RegenerateReasonBody,
): Promise<JobRead> {
  return apiRequest<JobRead>(`/lines/${lineId}/audio/regenerate`, {
    method: "POST",
    ...(reason ? { body: JSON.stringify({ reason }) } : {}),
  });
}

export function approveLineAudio(lineId: string): Promise<DialogueLineRead> {
  return apiRequest<DialogueLineRead>(`/lines/${lineId}/audio/approve`, { method: "POST" });
}

/** Approves every line audio of the scene that waits for review. */
export function approveSceneLinesAudio(sceneId: string): Promise<SceneRead> {
  return apiRequest<SceneRead>(`/scenes/${sceneId}/lines/audio/approve`, { method: "POST" });
}

// --- Voice Design -------------------------------------------------------------------------

export function getVoiceDesignStatus(): Promise<VoiceDesignStatusRead> {
  return apiRequest<VoiceDesignStatusRead>("/voice-design");
}

/** Queue a new candidate voice (with a sample); the character's voice does not change. */
export function designVoice(characterId: string, prompt: string | null): Promise<JobRead> {
  return apiRequest<JobRead>(`/characters/${characterId}/voice/design`, {
    method: "POST",
    body: JSON.stringify({ prompt }),
  });
}

export function listVoiceCandidates(characterId: string): Promise<VoiceCandidateList> {
  return apiRequest<VoiceCandidateList>(`/characters/${characterId}/voice/candidates`);
}

/** Make a candidate the character's voice; the result lists what went back to draft. */
export function applyVoiceCandidate(
  characterId: string,
  candidateId: string,
): Promise<CharacterChangeRead> {
  return apiRequest<CharacterChangeRead>(
    `/characters/${characterId}/voice/candidates/${candidateId}/use`,
    { method: "POST" },
  );
}

/** Queue a character draft from a name or short phrase in the series language. */
export function draftCharacter(seriesId: string, phrase: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/series/${seriesId}/characters/draft`, {
    method: "POST",
    body: JSON.stringify({ phrase }),
  });
}

// --- Character library and photos (M29) ----------------------------------------------------

/** The signed-in user's character library (`series` null until it exists). */
export function getLibrary(): Promise<LibraryRead> {
  return apiRequest<LibraryRead>("/library");
}

/** M34: the series copies of a library character and the narration projects that cast it. */
export function getCharacterUsage(characterId: string): Promise<CharacterUsageRead> {
  return apiRequest<CharacterUsageRead>(`/characters/${characterId}/usage`);
}

/** Create the library if the user has none (idempotent). */
export function createLibrary(language: string): Promise<LibraryRead> {
  return apiRequest<LibraryRead>("/library", {
    method: "POST",
    body: JSON.stringify({ language }),
  });
}

/** Copy a library character into a series (a new main design, or the library views). */
export function addCharacterFromLibrary(
  seriesId: string,
  body: Schemas["FromLibraryRequest"],
): Promise<CharacterJobsRead> {
  return apiRequest<CharacterJobsRead>(`/series/${seriesId}/characters/from-library`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** Take the library character's current views again. */
export function updateFromLibrary(
  characterId: string,
  look: LibraryLook,
): Promise<CharacterJobsRead> {
  return apiRequest<CharacterJobsRead>(`/characters/${characterId}/library/update`, {
    method: "POST",
    body: JSON.stringify({ look }),
  });
}

/** Copy a series character into the library; returns the library copy. */
export function saveToLibrary(characterId: string, name: string | null): Promise<CharacterRead> {
  return apiRequest<CharacterRead>(`/characters/${characterId}/save-to-library`, {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export interface PhotoUpload {
  files: File[];
  /** M52: every person in the photos agreed to the use of their likeness (required). */
  hasLikenessConsent: boolean;
}

function photoForm({ files, hasLikenessConsent }: PhotoUpload): FormData {
  const body = new FormData();
  for (const file of files) {
    body.append("files", file);
  }
  body.append("likeness_consent", hasLikenessConsent ? "true" : "false");
  return body;
}

/** A new character from 1 to 3 photos; a description job is queued with it. */
export function createCharacterFromPhotos(
  seriesId: string,
  name: string,
  upload: PhotoUpload,
): Promise<CharacterJobsRead> {
  const body = photoForm(upload);
  body.append("name", name);
  return apiRequest<CharacterJobsRead>(`/series/${seriesId}/characters/from-photos`, {
    method: "POST",
    body,
  });
}

/** Add photos to a character (at most 3 in all). */
export function uploadCharacterPhotos(
  characterId: string,
  upload: PhotoUpload,
): Promise<CharacterJobsRead> {
  return apiRequest<CharacterJobsRead>(`/characters/${characterId}/photos`, {
    method: "POST",
    body: photoForm(upload),
  });
}

export function deleteCharacterPhoto(characterId: string, photoId: string): Promise<void> {
  return apiRequest<void>(`/characters/${characterId}/photos/${photoId}`, { method: "DELETE" });
}

/** "Describe again": a paid description of the character from its photos. */
export function describeCharacterPhotos(characterId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/characters/${characterId}/photos/describe`, { method: "POST" });
}

/** A new main design made from one photo as it is (free). */
export function mainDesignFromPhoto(characterId: string, photoId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/characters/${characterId}/designs/main/from-photo`, {
    method: "POST",
    body: JSON.stringify({ photo_id: photoId }),
  });
}

/** Queue voice suggestions with samples (and optionally a Voice Design candidate). */
export function suggestVoices(
  characterId: string,
  includeDesignedVoice: boolean,
): Promise<JobRead> {
  return apiRequest<JobRead>(`/characters/${characterId}/voice/suggest`, {
    method: "POST",
    body: JSON.stringify({ include_designed_voice: includeDesignedVoice }),
  });
}

export async function listVoiceSuggestions(characterId: string): Promise<VoiceSuggestionRead[]> {
  const body = await apiRequest<Schemas["VoiceSuggestionList"]>(
    `/characters/${characterId}/voice/suggestions`,
  );
  return body.suggestions;
}

export function applyVoiceSuggestion(
  characterId: string,
  suggestionId: string,
): Promise<CharacterChangeRead> {
  return apiRequest<CharacterChangeRead>(
    `/characters/${characterId}/voice/suggestions/${suggestionId}/use`,
    { method: "POST" },
  );
}

/** Release a candidate at once; it is then deleted on Google in the background. */
export function discardVoiceCandidate(characterId: string, candidateId: string): Promise<void> {
  return apiRequest<void>(`/characters/${characterId}/voice/candidates/${candidateId}/discard`, {
    method: "POST",
  });
}

// --- Animation (clips) and spending ---------------------------------------------------------

/** The configured video provider's price per second for every tier and resolution. */
export function getVideoPricing(): Promise<VideoPricingRead> {
  return apiRequest<VideoPricingRead>("/video-pricing");
}

/** `missing`: scenes lacking a clip (what "Generate all clips" queues); `all`: every scene. */
export type ClipEstimateScope = "missing" | "all";

export function estimateClips(
  projectId: string,
  scope: ClipEstimateScope,
): Promise<ClipEstimateRead> {
  return apiRequest<ClipEstimateRead>(`/projects/${projectId}/clips/estimate?scope=${scope}`);
}

/**
 * Motion prompts written from the approved images; `includeExisting` rewrites them all,
 * `sceneIds` rewrites only those scenes.
 */
export function generateMotionPrompts(
  projectId: string,
  {
    includeExisting,
    sceneIds,
    fixIssues = false,
  }: { includeExisting: boolean; sceneIds?: string[]; fixIssues?: boolean },
): Promise<JobRead> {
  return apiRequest<JobRead>(`/projects/${projectId}/motion-prompts/generate`, {
    method: "POST",
    body: JSON.stringify(
      sceneIds
        ? {
            include_existing: includeExisting,
            scene_ids: sceneIds,
            ...(fixIssues ? { fix_issues: true } : {}),
          }
        : { include_existing: includeExisting },
    ),
  });
}

/**
 * Paid: `expectedCostUsd` is the estimate the user saw; the server answers 409
 * `cost_changed` when it differs now, and 409 `budget_exceeded` past a series' limit.
 */
export async function generateClips(
  projectId: string,
  { includeExisting, expectedCostUsd }: { includeExisting: boolean; expectedCostUsd: number },
): Promise<JobRead[]> {
  const body = await apiRequest<Schemas["JobList"]>(`/projects/${projectId}/clips/generate`, {
    method: "POST",
    body: JSON.stringify({ include_existing: includeExisting, expected_cost_usd: expectedCostUsd }),
  });
  return body.jobs;
}

/** M36, narration: start each scene's clip as soon as its image and voice are approved. */
export async function setAutoClips(
  projectId: string,
  { isEnabled, expectedCostUsd }: { isEnabled: boolean; expectedCostUsd: number | null },
): Promise<JobRead[]> {
  const body = await apiRequest<Schemas["JobList"]>(`/projects/${projectId}/auto-clips`, {
    method: "PUT",
    body: JSON.stringify({ is_enabled: isEnabled, expected_cost_usd: expectedCostUsd }),
  });
  return body.jobs;
}

/** M36: the project's clips being made, with their time left (estimates). */
export function getClipsEta(projectId: string): Promise<Schemas["ProjectClipEtaRead"]> {
  return apiRequest<Schemas["ProjectClipEtaRead"]>(`/projects/${projectId}/clips/eta`);
}

export function regenerateClip(
  sceneId: string,
  expectedCostUsd: number,
  reason?: RegenerateReasonBody,
): Promise<JobRead> {
  return apiRequest<JobRead>(`/scenes/${sceneId}/clip/regenerate`, {
    method: "POST",
    body: JSON.stringify({ expected_cost_usd: expectedCostUsd, ...(reason ? { reason } : {}) }),
  });
}

/** M33: a new end-frame image, an edit of the approved image showing the end state (paid). */
export function generateEndFrame(sceneId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/scenes/${sceneId}/end-frame/generate`, { method: "POST" });
}

export function approveEndFrame(sceneId: string): Promise<SceneRead> {
  return apiRequest<SceneRead>(`/scenes/${sceneId}/end-frame/approve`, { method: "POST" });
}

/** Whether a failed clip can keep its finished (paid) segments and make only the rest. */
export function getClipContinuation(
  sceneId: string,
  clipId: string,
): Promise<ClipContinuationRead> {
  return apiRequest<ClipContinuationRead>(`/scenes/${sceneId}/clips/${clipId}/continue`);
}

/** Paid: `expectedCostUsd` is the price of the remaining segments the user saw. */
export function continueClip(
  sceneId: string,
  clipId: string,
  expectedCostUsd: number,
): Promise<JobRead> {
  return apiRequest<JobRead>(`/scenes/${sceneId}/clips/${clipId}/continue`, {
    method: "POST",
    body: JSON.stringify({ expected_cost_usd: expectedCostUsd }),
  });
}

/** M37: a free new clip version cut before someone walked in. */
export function cutCleanClipPart(sceneId: string, clipId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/scenes/${sceneId}/clips/${clipId}/use-clean-part`, {
    method: "POST",
  });
}

export function approveClip(sceneId: string): Promise<SceneRead> {
  return apiRequest<SceneRead>(`/scenes/${sceneId}/clip/approve`, { method: "POST" });
}

export async function listClipVersions(sceneId: string): Promise<VideoClipAssetRead[]> {
  const body = await apiRequest<Schemas["VideoClipAssetList"]>(`/scenes/${sceneId}/clips`);
  return body.clips;
}

export function restoreClipVersion(sceneId: string, assetId: string): Promise<SceneClipChangeRead> {
  return apiRequest<SceneClipChangeRead>(`/scenes/${sceneId}/clips/${assetId}/restore`, {
    method: "POST",
  });
}

/** Find the shown characters on the scene's current image again (a small paid text call). */
export function detectImageRegions(sceneId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/scenes/${sceneId}/image/regions/detect`, { method: "POST" });
}

/** The user's boxes of the shown characters on the current image (null: not in the picture). */
export function updateImageRegions(
  sceneId: string,
  regions: CharacterRegionEdit[],
): Promise<SceneChangeRead> {
  return apiRequest<SceneChangeRead>(`/scenes/${sceneId}/image/regions`, {
    method: "PATCH",
    body: JSON.stringify({ regions }),
  });
}

/** A free job that joins the sound of a clip's downloaded segments into its ambience. */
export function restoreClipAmbience(sceneId: string, clipId: string): Promise<JobRead> {
  return apiRequest<JobRead>(`/scenes/${sceneId}/clips/${clipId}/ambience/restore`, {
    method: "POST",
  });
}

/** M31: whether a sound can be made for this clip version, its price, and its latest job. */
export function getClipSound(sceneId: string, clipId: string): Promise<ClipSoundRead> {
  return apiRequest<ClipSoundRead>(`/scenes/${sceneId}/clips/${clipId}/ambience`);
}

/** Paid (M31): `expectedCostUsd` is the price of the sound the user saw. */
export function generateClipSound(
  sceneId: string,
  clipId: string,
  expectedCostUsd: number,
): Promise<JobRead> {
  return apiRequest<JobRead>(`/scenes/${sceneId}/clips/${clipId}/ambience/generate`, {
    method: "POST",
    body: JSON.stringify({ expected_cost_usd: expectedCostUsd }),
  });
}

/** How the render mixes a clip's ambience under the speech. */
export function getAudioMix(): Promise<AudioMixRead> {
  return apiRequest<AudioMixRead>("/audio-mix");
}

export function getProjectSpending(projectId: string): Promise<SpendingRead> {
  return apiRequest<SpendingRead>(`/projects/${projectId}/spending`);
}

export function getSeriesSpending(seriesId: string): Promise<SpendingRead> {
  return apiRequest<SpendingRead>(`/series/${seriesId}/spending`);
}
