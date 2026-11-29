"use client";

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";

import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { useCatalog, useCatalogChange } from "@/hooks/use-admin-ops";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { Locale } from "@/i18n/locales";
import * as api from "@/lib/admin-ops";
import type {
  AdminCatalogRead,
  AdminPackRead,
  AdminPlanRead,
  AdminPriceRead,
  PlanState,
} from "@/lib/admin-ops";
import {
  COUNT_ENTITLEMENTS,
  PADDLE_FEE_FIXED_USD,
  PADDLE_FEE_SHARE,
  RENDER_RESOLUTIONS,
  creditsPerPayment,
  entitlementDraft,
  entitlementValues,
  estimateMargin,
  formatDecimal,
  formatGb,
  monthlyCredits,
  parseAmount,
  parseCredits,
  videoMinutes,
  type CountEntitlement,
  type DraftProblem,
  type EntitlementDraft,
  type RenderResolution,
} from "@/lib/catalog";
import { formatCredits } from "@/lib/credits";
import { formatUsd } from "@/lib/money";
import { formatPercent } from "@/lib/ops";

const PLAN_STATES: readonly PlanState[] = ["draft", "public", "hidden", "archived"];
const STATE_TONES: Record<PlanState, BadgeTone> = {
  draft: "neutral",
  public: "success",
  hidden: "warning",
  archived: "neutral",
};
const FREE_PLAN_CODE = "free";
const NO_PROVIDER_IDS = { fake: "", paddle: "" };

/** What every part of the editor needs: the credit's cost, minutes per credit, the Free plan. */
interface CatalogContextValue {
  creditCostUsd: number;
  creditsPerMinute: number;
  free: AdminPlanRead | undefined;
  locale: Locale;
}

const CatalogContext = createContext<CatalogContextValue>({
  creditCostUsd: 0,
  creditsPerMinute: 0,
  free: undefined,
  locale: "en",
});

function useSaved() {
  const { showToast } = useToast();
  const messages = useMessages();
  return () => showToast({ tone: "success", message: messages.ops.saved, duration: 3000 });
}

/** "≈ 2.4 min of finished video" for a number of credits. */
function useMinutesText() {
  const text = useMessages().ops.catalog;
  const { creditsPerMinute, locale } = useContext(CatalogContext);
  return (credits: number) =>
    text.minutes(formatDecimal(videoMinutes(credits, creditsPerMinute), locale));
}

/** Scrolls a form opened below a table into view and focuses its first field. */
function useRevealed<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    element.scrollIntoView({ block: "nearest" });
    element.querySelector<HTMLInputElement>("input")?.focus({ preventScroll: true });
  }, []);
  return ref;
}

function TextInput({
  label,
  value,
  onChange,
  type = "text",
  inputMode,
  required = false,
  hint,
  error,
  className = "",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
  inputMode?: "numeric" | "decimal";
  required?: boolean;
  hint?: string | null;
  error?: string;
  className?: string;
}) {
  return (
    <div className={className}>
      <Field label={label} hint={hint} error={error}>
        {(props) => (
          <input
            {...props}
            type={type}
            inputMode={inputMode}
            value={value}
            required={required}
            step={type === "number" ? "any" : undefined}
            onChange={(event) => onChange(event.target.value)}
            className={INPUT_CLASSES}
          />
        )}
      </Field>
    </div>
  );
}

function FormGrid({ children }: { children: ReactNode }) {
  return <div className="grid gap-3 sm:grid-cols-2">{children}</div>;
}

/** The estimated margin of one payment: the share left, its parts, and the warnings. */
function Margin({
  amountUsd,
  credits,
  align = "end",
}: {
  amountUsd: number;
  credits: number;
  /** "end" in a table's right-aligned column, "start" in a preview. */
  align?: "start" | "end";
}) {
  const text = useMessages().ops.catalog;
  const { creditCostUsd } = useContext(CatalogContext);
  const estimate = estimateMargin(amountUsd, credits, creditCostUsd);
  if (estimate.share === null) return <span className="text-muted">—</span>;
  return (
    <div className={`flex flex-col gap-1 ${align === "end" ? "items-end" : "items-start"}`}>
      <span className={`timecode ${estimate.isLow ? "text-accent-strong" : ""}`}>
        {formatPercent(estimate.share)}
      </span>
      <span className="timecode text-2xs text-muted">
        {text.marginBreakdown(formatUsd(estimate.feeUsd), formatUsd(estimate.creditsUsd))}
      </span>
      {(estimate.isLow || estimate.isSmallAmount) && (
        <div className={`flex flex-wrap gap-1 ${align === "end" ? "justify-end" : ""}`}>
          {estimate.isLow && <Badge tone="warning">{text.marginLow}</Badge>}
          {estimate.isSmallAmount && <Badge tone="warning">{text.smallAmount}</Badge>}
        </div>
      )}
    </div>
  );
}

function ProviderIdsForm({ price }: { price: AdminPriceRead }) {
  const text = useMessages().ops.catalog;
  const saved = useSaved();
  const [fake, setFake] = useState(price.provider_price_ids.fake ?? "");
  const [paddle, setPaddle] = useState(price.provider_price_ids.paddle ?? "");
  const change = useCatalogChange((ids: { fake: string; paddle: string }) =>
    api.setPriceIds(price.id, ids),
  );
  return (
    <form
      className="flex flex-wrap items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        change.mutate({ fake: fake.trim(), paddle: paddle.trim() }, { onSuccess: saved });
      }}
    >
      <input
        aria-label={text.fakeId}
        placeholder={text.fakeId}
        value={fake}
        onChange={(event) => setFake(event.target.value)}
        className={`${INPUT_CLASSES} w-36`}
      />
      <input
        aria-label={text.paddleId}
        placeholder={text.paddleId}
        value={paddle}
        onChange={(event) => setPaddle(event.target.value)}
        className={`${INPUT_CLASSES} w-44`}
      />
      <Button size="sm" type="submit" isLoading={change.isPending}>
        {text.saveIds}
      </Button>
      {change.error && <ErrorAlert error={change.error} onDismiss={() => change.reset()} />}
    </form>
  );
}

function NewPriceForm({ plan }: { plan: AdminPlanRead }) {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const saved = useSaved();
  const [interval, setInterval] = useState<"month" | "year">("month");
  const [amount, setAmount] = useState("");
  const [fake, setFake] = useState("");
  const [paddle, setPaddle] = useState("");
  const change = useCatalogChange((body: api.PriceCreate) => api.addPrice(plan.id, body));
  function submit(event: FormEvent) {
    event.preventDefault();
    change.mutate(
      {
        interval,
        amount_usd: amount.trim(),
        provider_price_ids: { fake: fake.trim(), paddle: paddle.trim() },
      },
      {
        onSuccess: () => {
          setAmount("");
          setFake("");
          setPaddle("");
          saved();
        },
      },
    );
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border-t border-divider p-4">
      <h4 className="text-sm font-semibold">{text.newPrice}</h4>
      <p className="text-xs text-muted">{text.newPriceNote}</p>
      <div className="grid gap-3 sm:grid-cols-4 sm:items-end">
        <Field label={messages.ops.subscriptions.interval}>
          {(props) => (
            <select
              {...props}
              value={interval}
              onChange={(event) => setInterval(event.target.value as "month" | "year")}
              className={INPUT_CLASSES}
            >
              <option value="month">{messages.ops.intervals.month}</option>
              <option value="year">{messages.ops.intervals.year}</option>
            </select>
          )}
        </Field>
        <TextInput
          label={messages.ops.amount}
          type="number"
          required
          value={amount}
          onChange={setAmount}
        />
        <TextInput label={text.fakeId} value={fake} onChange={setFake} />
        <TextInput label={text.paddleId} value={paddle} onChange={setPaddle} />
      </div>
      <div>
        <Button
          type="submit"
          size="sm"
          variant="primary"
          isLoading={change.isPending}
          disabled={amount.trim() === ""}
        >
          {text.addPrice}
        </Button>
      </div>
      {change.error && <ErrorAlert error={change.error} onDismiss={() => change.reset()} />}
    </form>
  );
}

/** A new amount for an active price: the same request as "New price", with a preview. */
function PriceEditForm({
  plan,
  price,
  credits,
  onDone,
}: {
  plan: AdminPlanRead;
  price: AdminPriceRead;
  credits: number;
  onDone: () => void;
}) {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const saved = useSaved();
  const ref = useRevealed<HTMLFormElement>();
  const [amount, setAmount] = useState(String(Number(price.amount_usd)));
  const change = useCatalogChange((body: api.PriceCreate) => api.addPrice(plan.id, body));
  const parsed = parseAmount(amount);
  const isSame = parsed !== null && Number(parsed) === Number(price.amount_usd);
  const error = amount.trim() === "" ? undefined : parsed === null ? text.amountInvalid : undefined;
  return (
    <form
      ref={ref}
      className="flex flex-col gap-3 border-t border-divider p-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (parsed === null || isSame) return;
        change.mutate(
          { interval: price.interval, amount_usd: parsed, provider_price_ids: NO_PROVIDER_IDS },
          {
            onSuccess: () => {
              saved();
              onDone();
            },
          },
        );
      }}
    >
      <h4 className="text-sm font-semibold">
        {text.editPrice}: {messages.ops.intervals[price.interval]} · {formatUsd(price.amount_usd)}
      </h4>
      <TextInput
        label={text.newAmount}
        inputMode="decimal"
        required
        value={amount}
        onChange={setAmount}
        error={error}
        hint={isSame ? text.sameAmount : null}
        className="sm:max-w-xs"
      />
      {parsed !== null && !isSame && (
        <div
          role="status"
          className="flex flex-col gap-2 rounded-control bg-info-surface px-3 py-2 text-sm"
        >
          <p className="font-medium">
            {text.priceChange(
              formatUsd(price.amount_usd),
              formatUsd(parsed),
              price.subscription_count,
            )}
          </p>
          <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
            <span className="text-muted-strong">{text.margin}:</span>
            <Margin amountUsd={Number(parsed)} credits={credits} align="start" />
          </div>
          <p className="text-xs text-muted-strong">{text.priceChangeNote}</p>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          type="submit"
          size="sm"
          variant="primary"
          isLoading={change.isPending}
          disabled={parsed === null || isSame}
        >
          {text.savePrice}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          {messages.common.cancel}
        </Button>
      </div>
      {change.error && <ErrorAlert error={change.error} onDismiss={() => change.reset()} />}
    </form>
  );
}

function problemText(
  problems: readonly DraftProblem[],
  field: DraftProblem["field"],
  text: ReturnType<typeof useMessages>["ops"]["catalog"],
): string | undefined {
  const problem = problems.find((item) => item.field === field);
  if (!problem) return undefined;
  if (problem.kind === "known") return text.advancedKnown(problem.key);
  if (problem.field === "advanced") return text.advancedInvalid;
  return problem.field === "storageGb" ? text.storageInvalid : text.countInvalid;
}

/** A plan's entitlements as typed fields; keys without a field stay under "Advanced". */
function EntitlementFields({
  plan,
  draft,
  onChange,
  problems,
}: {
  plan: AdminPlanRead;
  draft: EntitlementDraft;
  onChange: (draft: EntitlementDraft) => void;
  problems: readonly DraftProblem[];
}) {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const { free, locale } = useContext(CatalogContext);
  const minutes = useMinutesText();
  const isFree = plan.code === FREE_PLAN_CODE;
  const freeValues = (isFree ? undefined : free?.entitlements) as
    Record<string, unknown> | undefined;
  const set = (change: Partial<EntitlementDraft>) => onChange({ ...draft, ...change });
  const setCount = (key: CountEntitlement, value: string) =>
    set({ counts: { ...draft.counts, [key]: value } });

  /** The hint of an empty field: what the plan follows instead. */
  function inherited(value: string | null): string {
    if (isFree) return text.serverDefault;
    return value === null ? text.asFreeNone : text.asFree(value);
  }
  function freeCount(key: CountEntitlement): string | null {
    const value = freeValues?.[key];
    return typeof value === "number" ? formatCredits(value, locale) : null;
  }
  function countHint(key: CountEntitlement): string {
    const typed = draft.counts[key].trim();
    const credits = Number(typed);
    const isCredits = key === "monthly_credits" || key === "one_time_credits";
    const parts: string[] = [];
    if (typed === "") parts.push(inherited(freeCount(key)));
    else if (isCredits && /^\d+$/.test(typed) && credits > 0) parts.push(minutes(credits));
    if (key === "one_time_credits")
      parts.push(isFree ? text.oneTimeFreeHint : text.oneTimePaidHint);
    if (key === "priority") parts.push(text.priorityHint);
    return parts.join(" · ");
  }
  const freeStorage = freeValues?.storage_quota_bytes;
  const freeResolution = freeValues?.max_render_resolution;

  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-3 text-sm font-semibold">{text.entitlements}</legend>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {COUNT_ENTITLEMENTS.map((key) => (
          <TextInput
            key={key}
            label={text.fields[key]}
            inputMode="numeric"
            value={draft.counts[key]}
            onChange={(value) => setCount(key, value)}
            hint={countHint(key)}
            error={problemText(problems, key, text)}
          />
        ))}
        <TextInput
          label={text.fields.storageGb}
          inputMode="decimal"
          value={draft.storageGb}
          onChange={(value) => set({ storageGb: value })}
          hint={
            draft.storageGb.trim() === ""
              ? inherited(
                  typeof freeStorage === "number"
                    ? `${formatDecimal(Number(formatGb(freeStorage)), locale)} GB`
                    : null,
                )
              : null
          }
          error={problemText(problems, "storageGb", text)}
        />
        <Field label={text.fields.maxRenderResolution}>
          {(props) => (
            <select
              {...props}
              value={draft.maxRenderResolution}
              onChange={(event) =>
                set({ maxRenderResolution: event.target.value as "" | RenderResolution })
              }
              className={INPUT_CLASSES}
            >
              <option value="">
                {isFree
                  ? text.serverDefaultOption
                  : typeof freeResolution === "string"
                    ? `${text.asFreeOption} (${freeResolution})`
                    : text.asFreeOption}
              </option>
              {RENDER_RESOLUTIONS.map((resolution) => (
                <option key={resolution} value={resolution}>
                  {resolution}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={draft.isEndCard}
          onChange={(event) => set({ isEndCard: event.target.checked })}
        />
        <span className="flex flex-col gap-0.5">
          {text.fields.endCard}
          <span className="text-xs text-muted">{text.endCardHint}</span>
        </span>
      </label>
      <details
        className="rounded-control border border-divider px-3 py-2"
        open={draft.advanced.trim() !== "" || problems.some((item) => item.field === "advanced")}
      >
        <summary className="cursor-pointer text-sm font-medium">{text.advanced}</summary>
        <div className="mt-3">
          <Field
            label={text.advanced}
            hint={text.advancedHint}
            error={problemText(problems, "advanced", text)}
          >
            {(props) => (
              <textarea
                {...props}
                rows={3}
                value={draft.advanced}
                onChange={(event) => set({ advanced: event.target.value })}
                className={`${INPUT_CLASSES} timecode h-auto py-2`}
              />
            )}
          </Field>
        </div>
      </details>
    </fieldset>
  );
}

function PlanEditor({ plan, onDone }: { plan: AdminPlanRead; onDone: () => void }) {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const saved = useSaved();
  const { free } = useContext(CatalogContext);
  const isFree = plan.code === FREE_PLAN_CODE;
  const freeEndCard = !isFree && free?.entitlements.end_card === true;
  const [nameEn, setNameEn] = useState(plan.name.en ?? "");
  const [nameAz, setNameAz] = useState(plan.name.az ?? "");
  const [descriptionEn, setDescriptionEn] = useState(plan.description.en ?? "");
  const [descriptionAz, setDescriptionAz] = useState(plan.description.az ?? "");
  const [sort, setSort] = useState(String(plan.sort));
  const [draft, setDraft] = useState(() =>
    entitlementDraft(plan.entitlements as Record<string, unknown>, freeEndCard),
  );
  const [problems, setProblems] = useState<DraftProblem[]>([]);
  const change = useCatalogChange((body: api.PlanUpdate) => api.updatePlan(plan.id, body));
  function submit(event: FormEvent) {
    event.preventDefault();
    const result = entitlementValues(draft);
    if ("problems" in result) {
      setProblems(result.problems);
      return;
    }
    setProblems([]);
    change.mutate(
      {
        name: { en: nameEn.trim(), az: nameAz.trim() },
        description: { en: descriptionEn.trim(), az: descriptionAz.trim() },
        sort: Number(sort) || 0,
        entitlements: result.values,
      },
      {
        onSuccess: () => {
          saved();
          onDone();
        },
      },
    );
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-4 border-t border-divider p-4">
      <FormGrid>
        <TextInput label={text.nameEn} required value={nameEn} onChange={setNameEn} />
        <TextInput label={text.nameAz} required value={nameAz} onChange={setNameAz} />
        <TextInput label={text.descriptionEn} value={descriptionEn} onChange={setDescriptionEn} />
        <TextInput label={text.descriptionAz} value={descriptionAz} onChange={setDescriptionAz} />
        <TextInput label={text.sort} type="number" value={sort} onChange={setSort} />
      </FormGrid>
      <EntitlementFields plan={plan} draft={draft} onChange={setDraft} problems={problems} />
      <div className="flex gap-2">
        <Button type="submit" size="sm" variant="primary" isLoading={change.isPending}>
          {text.savePlan}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          {messages.common.cancel}
        </Button>
      </div>
      {change.error && <ErrorAlert error={change.error} onDismiss={() => change.reset()} />}
    </form>
  );
}

function PlanCard({ plan }: { plan: AdminPlanRead }) {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const saved = useSaved();
  const { free, locale } = useContext(CatalogContext);
  const [isEditing, setIsEditing] = useState(false);
  const [editingPriceId, setEditingPriceId] = useState<string | null>(null);
  const isFree = plan.code === FREE_PLAN_CODE;
  const monthly = monthlyCredits(
    plan.entitlements as Record<string, unknown>,
    free?.entitlements as Record<string, unknown> | undefined,
  );
  const editingPrice = plan.prices.find((price) => price.id === editingPriceId && price.is_active);
  const changeState = useCatalogChange((state: PlanState) => api.updatePlan(plan.id, { state }));
  return (
    <div className="rounded-card border border-border bg-surface shadow-low">
      <div className="flex flex-wrap items-center justify-between gap-3 p-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold">{plan.name[locale] ?? plan.code}</h3>
            <span className="timecode text-xs text-muted">{plan.code}</span>
            <Badge tone={STATE_TONES[plan.state]}>{messages.ops.planStates[plan.state]}</Badge>
          </div>
          <p className="mt-1 text-xs text-muted">
            {text.subscriptionCount(plan.subscription_count)}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={text.state}
            value={plan.state}
            disabled={changeState.isPending}
            onChange={(event) =>
              changeState.mutate(event.target.value as PlanState, { onSuccess: saved })
            }
            className={`${INPUT_CLASSES} w-36`}
          >
            {PLAN_STATES.map((state) => (
              <option key={state} value={state} disabled={isFree && state === "archived"}>
                {messages.ops.planStates[state]}
              </option>
            ))}
          </select>
          <Button size="sm" onClick={() => setIsEditing((value) => !value)}>
            {text.editPlan}
          </Button>
        </div>
      </div>
      {changeState.error && (
        <div className="px-4 pb-3">
          <ErrorAlert error={changeState.error} onDismiss={() => changeState.reset()} />
        </div>
      )}
      {isEditing && <PlanEditor plan={plan} onDone={() => setIsEditing(false)} />}
      {isFree ? (
        <p className="border-t border-divider px-4 py-3 text-xs text-muted">{text.freeNote}</p>
      ) : (
        <>
          {plan.prices.length > 0 && (
            <Table label={text.prices} minWidth="min-w-[62rem]">
              <TableHead>
                <Th>{messages.ops.subscriptions.interval}</Th>
                <Th className="text-right">{messages.ops.amount}</Th>
                <Th>{messages.ops.status}</Th>
                <Th className="text-right">{messages.ops.revenue.subscriptions}</Th>
                <Th className="text-right">{text.margin}</Th>
                <Th>{text.providerIds}</Th>
              </TableHead>
              <tbody>
                {plan.prices.map((price) => (
                  <Tr key={price.id}>
                    <Td>{messages.ops.intervals[price.interval]}</Td>
                    <Td className="text-right">
                      <div className="flex items-center justify-end gap-1 whitespace-nowrap">
                        <span className="timecode">{formatUsd(price.amount_usd)}</span>
                        {price.is_active && (
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-label={`${text.editPrice}: ${messages.ops.intervals[price.interval]} · ${formatUsd(price.amount_usd)}`}
                            aria-expanded={editingPriceId === price.id}
                            onClick={() =>
                              setEditingPriceId((current) =>
                                current === price.id ? null : price.id,
                              )
                            }
                          >
                            {text.editPrice}
                          </Button>
                        )}
                      </div>
                    </Td>
                    <Td>
                      <Badge tone={price.is_active ? "success" : "neutral"}>
                        {price.is_active ? text.activePrice : text.retiredPrice}
                      </Badge>
                    </Td>
                    <Td className="timecode text-right">{price.subscription_count}</Td>
                    <Td className="h-auto py-2 text-right">
                      <Margin
                        amountUsd={Number(price.amount_usd)}
                        credits={creditsPerPayment(monthly, price.interval)}
                      />
                    </Td>
                    <Td>
                      <ProviderIdsForm price={price} />
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
          {editingPrice && (
            <PriceEditForm
              key={editingPrice.id}
              plan={plan}
              price={editingPrice}
              credits={creditsPerPayment(monthly, editingPrice.interval)}
              onDone={() => setEditingPriceId(null)}
            />
          )}
          <NewPriceForm plan={plan} />
        </>
      )}
    </div>
  );
}

function NewPlanForm() {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const saved = useSaved();
  const [code, setCode] = useState("");
  const [nameEn, setNameEn] = useState("");
  const [nameAz, setNameAz] = useState("");
  const change = useCatalogChange(api.createPlan);
  return (
    <Section id="new-plan" title={text.newPlan}>
      <form
        className="flex flex-col gap-3 p-4"
        onSubmit={(event) => {
          event.preventDefault();
          change.mutate(
            {
              code: code.trim(),
              name: { en: nameEn.trim(), az: nameAz.trim() },
              description: { en: "", az: "" },
              sort: 50,
            },
            {
              onSuccess: () => {
                setCode("");
                setNameEn("");
                setNameAz("");
                saved();
              },
            },
          );
        }}
      >
        <div className="grid gap-3 sm:grid-cols-3">
          <TextInput label={text.code} required value={code} onChange={setCode} />
          <TextInput label={text.nameEn} required value={nameEn} onChange={setNameEn} />
          <TextInput label={text.nameAz} required value={nameAz} onChange={setNameAz} />
        </div>
        <div>
          <Button type="submit" size="sm" variant="primary" isLoading={change.isPending}>
            {text.createPlan}
          </Button>
        </div>
        {change.error && <ErrorAlert error={change.error} onDismiss={() => change.reset()} />}
      </form>
    </Section>
  );
}

function PackRow({
  pack,
  isEditing,
  onEdit,
}: {
  pack: AdminPackRead;
  isEditing: boolean;
  onEdit: () => void;
}) {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const saved = useSaved();
  const { locale } = useContext(CatalogContext);
  const minutes = useMinutesText();
  const toggle = useCatalogChange((isActive: boolean) =>
    api.updatePack(pack.id, { is_active: isActive }),
  );
  return (
    <>
      <Tr>
        <Td className="timecode">{pack.code}</Td>
        <Td>
          <div className="flex items-center gap-1">
            <span>{pack.name[locale] ?? pack.code}</span>
            <Button
              className="whitespace-nowrap"
              size="sm"
              variant="ghost"
              aria-label={`${text.editPack}: ${pack.code}`}
              aria-expanded={isEditing}
              onClick={onEdit}
            >
              {text.editPack}
            </Button>
          </div>
        </Td>
        <Td className="h-auto py-2 text-right">
          <div className="flex flex-col items-end gap-0.5">
            <span className="timecode">{formatCredits(pack.credits, locale)}</span>
            <span className="text-2xs text-muted">{minutes(pack.credits)}</span>
          </div>
        </Td>
        <Td className="timecode text-right">{formatUsd(pack.amount_usd)}</Td>
        <Td className="h-auto py-2 text-right">
          <Margin amountUsd={Number(pack.amount_usd)} credits={pack.credits} />
        </Td>
        <Td>
          <Badge tone={pack.is_active ? "success" : "neutral"}>
            {pack.is_active ? text.activePack : text.inactivePack}
          </Badge>
        </Td>
        <Td>
          <Button
            size="sm"
            isLoading={toggle.isPending}
            onClick={() => toggle.mutate(!pack.is_active, { onSuccess: saved })}
          >
            {pack.is_active ? text.takeOffSale : text.putOnSale}
          </Button>
        </Td>
      </Tr>
      {toggle.error && (
        <Tr>
          <Td colSpan={7}>
            <ErrorAlert error={toggle.error} onDismiss={() => toggle.reset()} />
          </Td>
        </Tr>
      )}
    </>
  );
}

/**
 * A pack's names change in place; new credits or a new amount replace it (a new pack with a
 * new code, the old one off sale, as before), so only a pack on sale offers them.
 */
function PackEditForm({ pack, onDone }: { pack: AdminPackRead; onDone: () => void }) {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const saved = useSaved();
  const { locale } = useContext(CatalogContext);
  const ref = useRevealed<HTMLFormElement>();
  const [nameEn, setNameEn] = useState(pack.name.en ?? "");
  const [nameAz, setNameAz] = useState(pack.name.az ?? "");
  const [credits, setCredits] = useState(String(pack.credits));
  const [amount, setAmount] = useState(String(Number(pack.amount_usd)));
  const parsedCredits = parseCredits(credits);
  const parsedAmount = parseAmount(amount);
  const isNameChanged =
    nameEn.trim() !== (pack.name.en ?? "") || nameAz.trim() !== (pack.name.az ?? "");
  const isReplacing =
    pack.is_active &&
    parsedCredits !== null &&
    parsedAmount !== null &&
    (parsedCredits !== pack.credits || Number(parsedAmount) !== Number(pack.amount_usd));
  const isValid =
    nameEn.trim() !== "" &&
    nameAz.trim() !== "" &&
    (!pack.is_active || (parsedCredits !== null && parsedAmount !== null));
  const change = useCatalogChange(async () => {
    let result: AdminCatalogRead | undefined;
    if (isNameChanged) {
      result = await api.updatePack(pack.id, { name: { en: nameEn.trim(), az: nameAz.trim() } });
    }
    if (isReplacing && parsedCredits !== null && parsedAmount !== null) {
      result = await api.replacePack(pack.id, {
        credits: parsedCredits,
        amount_usd: parsedAmount,
        provider_price_ids: NO_PROVIDER_IDS,
      });
    }
    return result ?? api.getCatalog();
  });
  const hasChange = isNameChanged || isReplacing;
  return (
    <form
      ref={ref}
      className="flex flex-col gap-3 border-t border-divider p-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!isValid || !hasChange) return;
        change.mutate(undefined, {
          onSuccess: () => {
            saved();
            onDone();
          },
        });
      }}
    >
      <h3 className="text-sm font-semibold">
        {text.editPack}: <span className="timecode">{pack.code}</span>
      </h3>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <TextInput label={text.nameEn} required value={nameEn} onChange={setNameEn} />
        <TextInput label={text.nameAz} required value={nameAz} onChange={setNameAz} />
        {pack.is_active && (
          <>
            <TextInput
              label={text.credits}
              inputMode="numeric"
              required
              value={credits}
              onChange={setCredits}
              error={parsedCredits === null ? text.creditsInvalid : undefined}
            />
            <TextInput
              label={messages.ops.amount}
              inputMode="decimal"
              required
              value={amount}
              onChange={setAmount}
              error={parsedAmount === null ? text.amountInvalid : undefined}
            />
          </>
        )}
      </div>
      {!pack.is_active && <p className="text-xs text-muted">{text.packOffSaleNote}</p>}
      {hasChange && isValid && (
        <div
          role="status"
          className="flex flex-col gap-2 rounded-control bg-info-surface px-3 py-2 text-sm"
        >
          {isNameChanged && <p>{text.packNameNote}</p>}
          {isReplacing && parsedCredits !== null && parsedAmount !== null && (
            <>
              <p className="font-medium">
                {text.packChange(
                  formatCredits(pack.credits, locale),
                  formatUsd(pack.amount_usd),
                  formatCredits(parsedCredits, locale),
                  formatUsd(parsedAmount),
                )}
              </p>
              <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
                <span className="text-muted-strong">{text.margin}:</span>
                <Margin amountUsd={Number(parsedAmount)} credits={parsedCredits} align="start" />
              </div>
              <p className="text-xs text-muted-strong">{text.packReplaceNote}</p>
            </>
          )}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="submit"
          size="sm"
          variant="primary"
          isLoading={change.isPending}
          disabled={!isValid || !hasChange}
        >
          {text.savePack}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          {messages.common.cancel}
        </Button>
        {isValid && !hasChange && <span className="text-xs text-muted">{text.noChange}</span>}
      </div>
      {change.error && <ErrorAlert error={change.error} onDismiss={() => change.reset()} />}
    </form>
  );
}

function NewPackForm() {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const saved = useSaved();
  const [code, setCode] = useState("");
  const [nameEn, setNameEn] = useState("");
  const [nameAz, setNameAz] = useState("");
  const [credits, setCredits] = useState("");
  const [amount, setAmount] = useState("");
  const [fake, setFake] = useState("");
  const [paddle, setPaddle] = useState("");
  const change = useCatalogChange(api.createPack);
  return (
    <form
      className="flex flex-col gap-3 border-t border-divider p-4"
      onSubmit={(event) => {
        event.preventDefault();
        change.mutate(
          {
            code: code.trim(),
            name: { en: nameEn.trim(), az: nameAz.trim() },
            credits: Number(credits),
            amount_usd: amount.trim(),
            provider_price_ids: { fake: fake.trim(), paddle: paddle.trim() },
            sort: 50,
          },
          { onSuccess: saved },
        );
      }}
    >
      <h3 className="text-sm font-semibold">{text.newPack}</h3>
      <div className="grid gap-3 sm:grid-cols-3">
        <TextInput label={text.code} required value={code} onChange={setCode} />
        <TextInput label={text.nameEn} required value={nameEn} onChange={setNameEn} />
        <TextInput label={text.nameAz} required value={nameAz} onChange={setNameAz} />
        <TextInput
          label={text.credits}
          type="number"
          required
          value={credits}
          onChange={setCredits}
        />
        <TextInput
          label={messages.ops.amount}
          type="number"
          required
          value={amount}
          onChange={setAmount}
        />
        <TextInput label={text.fakeId} value={fake} onChange={setFake} />
        <TextInput label={text.paddleId} value={paddle} onChange={setPaddle} />
      </div>
      <div>
        <Button type="submit" size="sm" variant="primary" isLoading={change.isPending}>
          {text.createPack}
        </Button>
      </div>
      {change.error && <ErrorAlert error={change.error} onDismiss={() => change.reset()} />}
    </form>
  );
}

function Packs({ packs }: { packs: AdminPackRead[] }) {
  const messages = useMessages();
  const text = messages.ops.catalog;
  const [editingId, setEditingId] = useState<string | null>(null);
  const editing = packs.find((pack) => pack.id === editingId);
  return (
    <Section id="packs" title={text.packsTitle}>
      <Table label={text.packsTitle} minWidth="min-w-[60rem]">
        <TableHead>
          <Th>{text.code}</Th>
          <Th>{messages.users.name}</Th>
          <Th className="text-right">{text.credits}</Th>
          <Th className="text-right">{messages.ops.amount}</Th>
          <Th className="text-right">{text.margin}</Th>
          <Th>{messages.ops.status}</Th>
          <Th>
            <span className="sr-only">{messages.ops.actions}</span>
          </Th>
        </TableHead>
        <tbody>
          {packs.map((pack) => (
            <PackRow
              key={pack.id}
              pack={pack}
              isEditing={pack.id === editingId}
              onEdit={() => setEditingId((current) => (current === pack.id ? null : pack.id))}
            />
          ))}
        </tbody>
      </Table>
      {editing && (
        <PackEditForm key={editing.id} pack={editing} onDone={() => setEditingId(null)} />
      )}
      <NewPackForm />
    </Section>
  );
}

function Catalog({ data }: { data: AdminCatalogRead }) {
  const text = useMessages().ops.catalog;
  const { locale } = useLocale();
  const context: CatalogContextValue = {
    creditCostUsd: Number(data.credit_cost_usd),
    creditsPerMinute: data.credits_per_video_minute,
    free: data.plans.find((plan) => plan.code === FREE_PLAN_CODE),
    locale,
  };
  const fee = `${PADDLE_FEE_SHARE * 100}% + ${formatUsd(PADDLE_FEE_FIXED_USD)}`;
  return (
    <CatalogContext.Provider value={context}>
      {data.warnings.length > 0 && (
        <Alert tone="warning" title={text.warningsTitle}>
          <ul className="list-disc pl-4">
            {data.warnings.map((warning) => (
              <li key={`${warning.code}-${warning.target_id}`}>
                {text.warnings[warning.code]}{" "}
                <span className="timecode text-xs">{warning.message}</span>
              </li>
            ))}
          </ul>
        </Alert>
      )}
      <div className="flex flex-col gap-1">
        <h2 className="font-display text-lg font-semibold tracking-[-0.02em]">{text.plansTitle}</h2>
        <p className="text-xs text-muted">
          {text.marginNote(fee, formatUsd(data.credit_cost_usd))}
        </p>
      </div>
      <div className="flex flex-col gap-4">
        {data.plans.map((plan) => (
          <PlanCard key={plan.id} plan={plan} />
        ))}
      </div>
      <NewPlanForm />
      <Packs packs={data.packs} />
    </CatalogContext.Provider>
  );
}

export function CatalogPage() {
  const text = useMessages().ops.catalog;
  const catalog = useCatalog();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <QueryBody query={catalog}>{(data) => <Catalog data={data} />}</QueryBody>
    </>
  );
}
