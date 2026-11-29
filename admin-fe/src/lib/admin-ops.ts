/** M43: the admin panel's revenue, catalog, users, product control, and operations API. */
import { apiRequest, getApiBaseUrl, queryString } from "@/lib/api-client";
import type { components } from "@/types/api";

type Schemas = components["schemas"];

export type RevenueRead = Schemas["RevenueRead"];
export type AdminCatalogRead = Schemas["AdminCatalogRead"];
export type AdminPlanRead = Schemas["AdminPlanRead"];
export type AdminPriceRead = Schemas["AdminPriceRead"];
export type AdminPackRead = Schemas["AdminPackRead"];
export type CatalogWarning = Schemas["CatalogWarning"];
export type PlanCreate = Schemas["PlanCreate"];
export type PlanUpdate = Schemas["PlanUpdate"];
export type PriceCreate = Schemas["PriceCreate"];
export type PackCreate = Schemas["PackCreate"];
export type PackUpdate = Schemas["PackUpdate"];
export type PackReplace = Schemas["PackReplace"];
export type PlanState = AdminPlanRead["state"];
export type AdminSubscriptionList = Schemas["AdminSubscriptionList"];
export type AdminSubscriptionRow = Schemas["AdminSubscriptionRow"];
export type AdminSubscriptionDetail = Schemas["AdminSubscriptionDetail"];
export type SubscriptionActionRequest = Schemas["SubscriptionActionRequest"];
export type SubscriptionAction = SubscriptionActionRequest["action"];
export type SubscriptionStatus = Schemas["SubscriptionStatus"];
export type AdminTransactionList = Schemas["AdminTransactionList"];
export type AdminTransactionRow = Schemas["AdminTransactionRow"];
export type TransactionKind = Schemas["TransactionKind"];
export type TransactionStatus = Schemas["TransactionStatus"];
export type BillingProviderName = Schemas["BillingProviderName"];
export type AdminCreditsRead = Schemas["AdminCreditsRead"];
export type BulkGrantResult = Schemas["BulkGrantResult"];
export type CreditCheckResult = Schemas["CreditCheckResult"];
export type CouponRead = Schemas["CouponRead"];
export type CouponCreate = Schemas["CouponCreate"];
export type CouponUpdate = Schemas["CouponUpdate"];
export type GiftRead = Schemas["CreditGiftRead"];
export type GiftCreate = Schemas["CreditGiftCreate"];
export type GiftUpdate = Schemas["CreditGiftUpdate"];
export type GiftClaimRead = Schemas["CreditGiftClaimRead"];
export type GiftEarlyUsersRead = Schemas["GiftEarlyUsersRead"];
/** The generator marks a field with a server default as required; in a request it is not. */
type WithDefaults<T, K extends keyof T> = Omit<T, K> & Partial<Pick<T, K>>;
export type GiftCreateBody = WithDefaults<GiftCreate, "is_auto_grant_existing" | "pause_live_code">;
export type GiftUpdateBody = WithDefaults<GiftUpdate, "pause_live_code">;
export type AdminNotificationRead = Schemas["AdminNotificationRead"];
export type NotificationCreate = Schemas["NotificationCreate"];
export type NotificationLevel = Schemas["NotificationLevel"];
export type NotificationAudience = Schemas["NotificationAudience"];
export type EmailKind = Schemas["EmailKind"];
export type EmailStatus = Schemas["EmailStatus"];
export type EmailCategory = Schemas["EmailCategory"];
export type EmailTemplateRead = Schemas["EmailTemplateRead"];
export type EmailPreviewRead = Schemas["EmailPreviewRead"];
export type EmailTestQueued = Schemas["EmailTestQueued"];
export type EmailLogEntryRead = Schemas["EmailLogEntryRead"];
export type EmailLogPageRead = Schemas["EmailLogPageRead"];
export type AdminUserProfile = Schemas["AdminUserProfile"];
export type UserWork = Schemas["UserWork"];
export type FeatureFlagRead = Schemas["FeatureFlagRead"];
export type FeatureFlagUpdate = Schemas["FeatureFlagUpdate"];
export type FeatureKey = Schemas["FeatureKey"];
export type EngineSwitchRead = Schemas["EngineSwitchRead"];
export type EngineName = Schemas["EngineName"];
export type AnnouncementAdminRead = Schemas["AnnouncementAdminRead"];
export type AnnouncementWrite = Schemas["AnnouncementWrite"];
export type AnnouncementLevel = Schemas["AnnouncementLevel"];
export type AnnouncementAudience = Schemas["AnnouncementAudience"];
export type MaintenanceAdminRead = Schemas["MaintenanceAdminRead"];
export type SpendAlerts = Schemas["SpendAlerts-Output"];
export type SpendAlertsWrite = Schemas["SpendAlerts-Input"];
export type InviteRead = Schemas["InviteRead"];
export type InviteCreate = Schemas["InviteCreate"];
export type ApproveOldestResult = Schemas["ApproveOldestResult"];
export type ProvidersRead = Schemas["ProvidersRead"];
export type ProviderRead = Schemas["ProviderRead"];
export type OpsHealthRead = Schemas["OpsHealthRead"];
export type AnalyticsRead = Schemas["AnalyticsRead"];
export type ContentRead = Schemas["ContentRead"];
export type ContentItem = Schemas["ContentItem"];
export type SearchRead = Schemas["SearchRead"];
export type SearchHit = Schemas["SearchHit"];

type Params = Record<string, string | number | null | undefined>;

function send<T>(path: string, method: string, body?: unknown): Promise<T> {
  return apiRequest<T>(path, {
    method,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
}

/** A CSV export's address (a plain link: the browser sends the admin cookies). */
export function csvUrl(path: string, params: Params = {}): string {
  return `${getApiBaseUrl()}${path}${queryString(params)}`;
}

// --- Revenue and catalog --------------------------------------------------------------------

export const getRevenue = () => apiRequest<RevenueRead>("/admin/revenue");
export const getCatalog = () => apiRequest<AdminCatalogRead>("/admin/catalog");
export const createPlan = (body: PlanCreate) =>
  send<AdminCatalogRead>("/admin/catalog/plans", "POST", body);
export const updatePlan = (planId: string, body: PlanUpdate) =>
  send<AdminCatalogRead>(`/admin/catalog/plans/${planId}`, "PATCH", body);
export const addPrice = (planId: string, body: PriceCreate) =>
  send<AdminCatalogRead>(`/admin/catalog/plans/${planId}/prices`, "POST", body);
export const setPriceIds = (priceId: string, ids: { fake: string; paddle: string }) =>
  send<AdminCatalogRead>(`/admin/catalog/prices/${priceId}/provider-ids`, "PUT", {
    provider_price_ids: ids,
  });
export const createPack = (body: PackCreate) =>
  send<AdminCatalogRead>("/admin/catalog/packs", "POST", body);
export const updatePack = (packId: string, body: PackUpdate) =>
  send<AdminCatalogRead>(`/admin/catalog/packs/${packId}`, "PATCH", body);
export const replacePack = (packId: string, body: PackReplace) =>
  send<AdminCatalogRead>(`/admin/catalog/packs/${packId}/replace`, "POST", body);

// --- Subscriptions, transactions, credits, coupons ------------------------------------------

export interface SubscriptionFilters {
  plan: string | null;
  status: SubscriptionStatus | null;
  offset: number;
}

export const listSubscriptions = (filters: SubscriptionFilters) =>
  apiRequest<AdminSubscriptionList>(
    `/admin/subscriptions${queryString({
      plan: filters.plan,
      status: filters.status,
      offset: filters.offset || null,
    })}`,
  );
export const getSubscription = (subscriptionId: string) =>
  apiRequest<AdminSubscriptionDetail>(`/admin/subscriptions/${subscriptionId}`);
export const actOnSubscription = (subscriptionId: string, body: SubscriptionActionRequest) =>
  send<AdminSubscriptionDetail>(`/admin/subscriptions/${subscriptionId}/actions`, "POST", body);

export interface TransactionFilters {
  kind: TransactionKind | null;
  status: TransactionStatus | null;
  email: string;
  dateFrom: string;
  dateTo: string;
  offset: number;
}

export function transactionParams(filters: TransactionFilters): Params {
  return {
    kind: filters.kind,
    status: filters.status,
    email: filters.email.trim(),
    date_from: filters.dateFrom,
    date_to: filters.dateTo,
  };
}

export const listTransactions = (filters: TransactionFilters) =>
  apiRequest<AdminTransactionList>(
    `/admin/transactions${queryString({
      ...transactionParams(filters),
      offset: filters.offset || null,
    })}`,
  );
export const refundTransaction = (transactionId: string, amountUsd: string | null) =>
  send<AdminTransactionRow>(`/admin/transactions/${transactionId}/refund`, "POST", {
    amount_usd: amountUsd,
  });

export const getUserCredits = (userId: string) =>
  apiRequest<AdminCreditsRead>(`/admin/users/${userId}/credits`);
export const changeCredits = (
  userId: string,
  direction: "grant" | "deduct",
  body: { credits: number; reason: string },
) => send<AdminCreditsRead>(`/admin/users/${userId}/credits/${direction}`, "POST", body);
export const bulkGrant = (body: { emails: string[]; credits: number; reason: string }) =>
  send<BulkGrantResult>("/admin/credits/bulk-grant", "POST", body);
export const checkLedger = () => send<CreditCheckResult>("/admin/credits/check", "POST");

export const listCoupons = () => apiRequest<CouponRead[]>("/admin/coupons");
export const createCoupon = (body: CouponCreate) =>
  send<CouponRead[]>("/admin/coupons", "POST", body);
export const updateCoupon = (couponId: string, body: CouponUpdate) =>
  send<CouponRead[]>(`/admin/coupons/${couponId}`, "PATCH", body);
export const deleteCoupon = (couponId: string) =>
  send<void>(`/admin/coupons/${couponId}`, "DELETE");

// M47: gifts of free credits.
export const listGifts = () => apiRequest<GiftRead[]>("/admin/gifts");
export const createGift = (body: GiftCreateBody) => send<GiftRead>("/admin/gifts", "POST", body);
export const updateGift = (giftId: string, body: GiftUpdateBody) =>
  send<GiftRead>(`/admin/gifts/${giftId}`, "PATCH", body);
export const listGiftClaims = (giftId: string) =>
  apiRequest<GiftClaimRead[]>(`/admin/gifts/${giftId}/claims`);
/** M51 A: what the early-user switch would give now (`first_n` gifts only). */
export const getGiftEarlyUsers = (giftId: string) =>
  apiRequest<GiftEarlyUsersRead>(`/admin/gifts/${giftId}/early-users`);

// --- Users ------------------------------------------------------------------------------------

export const getUserProfile = (userId: string) =>
  apiRequest<AdminUserProfile>(`/admin/users/${userId}/profile`);
export const addUserNote = (userId: string, body: string) =>
  send<AdminUserProfile>(`/admin/users/${userId}/notes`, "POST", { body });
export const deleteUserNote = (userId: string, noteId: string) =>
  send<AdminUserProfile>(`/admin/users/${userId}/notes/${noteId}`, "DELETE");
export const setUserTags = (userId: string, tags: string[]) =>
  send<AdminUserProfile>(`/admin/users/${userId}/tags`, "PUT", { tags });
export const setUserEntitlements = (userId: string, values: Record<string, unknown>) =>
  send<AdminUserProfile>(`/admin/users/${userId}/entitlements`, "PUT", { values });
export const getUserWork = (userId: string) => apiRequest<UserWork>(`/admin/users/${userId}/work`);
export const flagUser = (userId: string, body: { note: string; disable: boolean }) =>
  send<AdminUserProfile>(`/admin/users/${userId}/flag`, "POST", body);

// --- Product control ------------------------------------------------------------------------

export const listFlags = () => apiRequest<FeatureFlagRead[]>("/admin/flags");
export const updateFlag = (key: FeatureKey, body: FeatureFlagUpdate) =>
  send<FeatureFlagRead[]>(`/admin/flags/${key}`, "PUT", body);
export const listEngines = () => apiRequest<EngineSwitchRead[]>("/admin/engines");
export const updateEngine = (engine: EngineName, body: { is_enabled: boolean; reason: string }) =>
  send<EngineSwitchRead[]>(`/admin/engines/${engine}`, "PUT", body);
export const listAnnouncements = () => apiRequest<AnnouncementAdminRead[]>("/admin/announcements");
export const createAnnouncement = (body: AnnouncementWrite) =>
  send<AnnouncementAdminRead[]>("/admin/announcements", "POST", body);
export const updateAnnouncement = (announcementId: string, body: AnnouncementWrite) =>
  send<AnnouncementAdminRead[]>(`/admin/announcements/${announcementId}`, "PUT", body);
export const deleteAnnouncement = (announcementId: string) =>
  send<AnnouncementAdminRead[]>(`/admin/announcements/${announcementId}`, "DELETE");

// M51 C: in-app notifications (the studio's bell and pop-up).
export const listNotifications = () => apiRequest<AdminNotificationRead[]>("/admin/notifications");
export const createNotification = (body: NotificationCreate) =>
  send<AdminNotificationRead>("/admin/notifications", "POST", body);
export const endNotification = (notificationId: string) =>
  send<AdminNotificationRead>(`/admin/notifications/${notificationId}/end`, "POST");
export const getMaintenance = () => apiRequest<MaintenanceAdminRead>("/admin/maintenance");
export const setMaintenance = (body: { is_on: boolean; message: Record<string, string> }) =>
  send<MaintenanceAdminRead>("/admin/maintenance", "PUT", body);
export const getSpendAlerts = () => apiRequest<SpendAlerts>("/admin/spend-alerts");
export const setSpendAlerts = (body: SpendAlertsWrite) =>
  send<SpendAlerts>("/admin/spend-alerts", "PUT", body);

export const listInvites = () => apiRequest<InviteRead[]>("/admin/invites");
export const createInvites = (body: InviteCreate) =>
  send<InviteRead[]>("/admin/invites", "POST", body);
export const deleteInvite = (inviteId: string) =>
  send<void>(`/admin/invites/${inviteId}`, "DELETE");
export const approveOldest = (count: number) =>
  send<ApproveOldestResult>("/admin/waitlist/approve-oldest", "POST", { count });

// --- Operations -----------------------------------------------------------------------------

export const getProviders = () => apiRequest<ProvidersRead>("/admin/providers");
export const getOpsHealth = () => apiRequest<OpsHealthRead>("/admin/health");
export const getAnalytics = () => apiRequest<AnalyticsRead>("/admin/analytics");
export const getContent = () => apiRequest<ContentRead>("/admin/content");

// --- Emails (M50) -----------------------------------------------------------------------------

export interface EmailLogFilters {
  kind: EmailKind | null;
  status: EmailStatus | null;
  page: number;
}

export const listEmailTemplates = () => apiRequest<EmailTemplateRead[]>("/admin/emails/templates");
/** A template rendered with sample data, as the email would look (HTML and plain text). */
export const previewEmail = (kind: EmailKind) =>
  apiRequest<EmailPreviewRead>(`/admin/emails/templates/${kind}`);
/** Queues the template with sample data to the signed-in admin (audited). */
export const sendTestEmail = (kind: EmailKind) =>
  send<EmailTestQueued>(`/admin/emails/templates/${kind}/test`, "POST");
export const listEmails = (filters: EmailLogFilters) =>
  apiRequest<EmailLogPageRead>(
    `/admin/emails${queryString({ kind: filters.kind, status: filters.status, page: filters.page > 1 ? filters.page : null })}`,
  );
export const mediaUrl = (kind: "images" | "renders", assetId: string) =>
  `${getApiBaseUrl()}/admin/media/${kind}/${assetId}`;
export const search = (query: string) =>
  apiRequest<SearchRead>(`/admin/search${queryString({ q: query })}`);

/** Fake provider only: the subscription's next renewal now (M42's renew). */
export const renewFakeSubscription = (subscriptionId: string, outcome: "succeeds" | "fails") =>
  send<unknown>(`/admin/billing/subscriptions/${subscriptionId}/renew`, "POST", { outcome });
