"use client";

import { useState, type FormEvent } from "react";

import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { useCouponChange, useCoupons } from "@/hooks/use-admin-ops";
import { formatDate } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import * as api from "@/lib/admin-ops";
import type { CouponRead } from "@/lib/admin-ops";
import { formatUsd } from "@/lib/money";
import { localToIso, parseList } from "@/lib/ops";

function NewCoupon() {
  const messages = useMessages();
  const text = messages.ops.coupons;
  const { showToast } = useToast();
  const create = useCouponChange(api.createCoupon);
  const [code, setCode] = useState("");
  const [percent, setPercent] = useState("");
  const [amount, setAmount] = useState("");
  const [plans, setPlans] = useState("");
  const [packs, setPacks] = useState(false);
  // M52: both ticked means every interval (sent as an empty list).
  const [isMonthly, setIsMonthly] = useState(true);
  const [isYearly, setIsYearly] = useState(true);
  const [maxUses, setMaxUses] = useState("");
  const [expires, setExpires] = useState("");
  const [paddleId, setPaddleId] = useState("");
  const [note, setNote] = useState("");
  const hasOneDiscount = (percent.trim() === "") !== (amount.trim() === "");

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate(
      {
        code: code.trim().toUpperCase(),
        percent_off: percent.trim() === "" ? null : Number(percent),
        amount_off_usd: amount.trim() === "" ? null : amount.trim(),
        plan_codes: parseList(plans),
        intervals: isMonthly && isYearly ? [] : isMonthly ? ["month"] : ["year"],
        applies_to_packs: packs,
        max_uses: maxUses.trim() === "" ? null : Number(maxUses),
        expires_at: localToIso(expires),
        paddle_discount_id: paddleId.trim(),
        note: note.trim(),
      },
      {
        onSuccess: () => {
          setCode("");
          setPercent("");
          setAmount("");
          setNote("");
          showToast({ tone: "success", message: text.created, duration: 4000 });
        },
      },
    );
  }

  const input = (
    label: string,
    value: string,
    onChange: (value: string) => void,
    type = "text",
    hint?: string,
  ) => (
    <Field label={label} hint={hint}>
      {(props) => (
        <input
          {...props}
          type={type}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className={INPUT_CLASSES}
        />
      )}
    </Field>
  );

  return (
    <Section id="new-coupon" title={text.newTitle}>
      <form onSubmit={submit} className="flex flex-col gap-3 p-4">
        <div className="grid gap-3 sm:grid-cols-3">
          {input(text.code, code, setCode)}
          {input(text.percentOff, percent, setPercent, "number", text.discountHint)}
          {input(text.amountOff, amount, setAmount, "number")}
          {input(text.plans, plans, setPlans, "text", text.plansHint)}
          {input(text.maxUses, maxUses, setMaxUses, "number")}
          {input(text.expires, expires, setExpires, "datetime-local")}
          {input(text.paddleId, paddleId, setPaddleId)}
          {input(messages.ops.note, note, setNote)}
        </div>
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {(
            [
              [text.monthly, isMonthly, setIsMonthly],
              [text.yearly, isYearly, setIsYearly],
              [text.packs, packs, setPacks],
            ] as const
          ).map(([label, checked, setChecked]) => (
            <label key={label} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={checked}
                onChange={(event) => setChecked(event.target.checked)}
              />
              {label}
            </label>
          ))}
        </div>
        <div>
          <Button
            type="submit"
            variant="primary"
            isLoading={create.isPending}
            disabled={code.trim().length < 3 || !hasOneDiscount || (!isMonthly && !isYearly)}
          >
            {text.create}
          </Button>
        </div>
        {create.error && <ErrorAlert error={create.error} onDismiss={() => create.reset()} />}
      </form>
    </Section>
  );
}

function CouponRow({ coupon }: { coupon: CouponRead }) {
  const messages = useMessages();
  const text = messages.ops.coupons;
  const { locale } = useLocale();
  const toggle = useCouponChange((isActive: boolean) =>
    api.updateCoupon(coupon.id, { is_active: isActive }),
  );
  const remove = useCouponChange(() => api.deleteCoupon(coupon.id));
  const [isDeleting, setIsDeleting] = useState(false);
  const error = toggle.error ?? remove.error;
  return (
    <>
      <Tr>
        <Td className="timecode font-medium">{coupon.code}</Td>
        <Td className="timecode">
          {coupon.percent_off !== null
            ? `${coupon.percent_off}%`
            : formatUsd(coupon.amount_off_usd)}
        </Td>
        <Td className="timecode text-xs">
          {coupon.plan_codes.length === 0 ? text.allPlans : coupon.plan_codes.join(", ")}
          {coupon.intervals.length === 1 && (
            <span className="block text-muted">
              {coupon.intervals[0] === "month" ? text.monthlyOnly : text.yearlyOnly}
            </span>
          )}
          {coupon.applies_to_packs && <span className="block text-muted">{text.packs}</span>}
        </Td>
        <Td className="timecode text-right">
          {coupon.uses} / {coupon.max_uses ?? "∞"}
        </Td>
        <Td className="whitespace-nowrap text-muted-strong">
          {coupon.expires_at ? formatDate(coupon.expires_at, locale) : "—"}
        </Td>
        <Td>
          <Badge tone={coupon.is_active ? "success" : "neutral"}>
            {coupon.is_active ? text.active : text.inactive}
          </Badge>
        </Td>
        <Td>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              isLoading={toggle.isPending}
              onClick={() => toggle.mutate(!coupon.is_active)}
            >
              {coupon.is_active ? text.deactivate : text.activate}
            </Button>
            {coupon.uses === 0 && (
              <Button size="sm" variant="ghost" onClick={() => setIsDeleting(true)}>
                {text.delete}
              </Button>
            )}
          </div>
        </Td>
      </Tr>
      {error && (
        <Tr>
          <Td colSpan={7}>
            <ErrorAlert
              error={error}
              onDismiss={() => {
                toggle.reset();
                remove.reset();
              }}
            />
          </Td>
        </Tr>
      )}
      <ConfirmDialog
        isOpen={isDeleting}
        title={text.deleteTitle}
        confirmLabel={text.delete}
        isConfirming={remove.isPending}
        onCancel={() => setIsDeleting(false)}
        onConfirm={() => remove.mutate(undefined, { onSettled: () => setIsDeleting(false) })}
      >
        {text.deleteBody}
      </ConfirmDialog>
    </>
  );
}

export function CouponsPage() {
  const messages = useMessages();
  const text = messages.ops.coupons;
  const coupons = useCoupons();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <NewCoupon />
      <Section id="coupons" title={text.title}>
        <QueryBody query={coupons}>
          {(data) =>
            data.length === 0 ? (
              <p className="px-4 py-6 text-sm text-muted">{text.empty}</p>
            ) : (
              <Table label={text.title} minWidth="min-w-[52rem]">
                <TableHead>
                  <Th>{text.code}</Th>
                  <Th>{text.discount}</Th>
                  <Th>{text.plans}</Th>
                  <Th className="text-right">{text.uses}</Th>
                  <Th>{text.expires}</Th>
                  <Th>{messages.ops.status}</Th>
                  <Th>
                    <span className="sr-only">{messages.ops.actions}</span>
                  </Th>
                </TableHead>
                <tbody>
                  {data.map((coupon) => (
                    <CouponRow key={coupon.id} coupon={coupon} />
                  ))}
                </tbody>
              </Table>
            )
          }
        </QueryBody>
      </Section>
    </>
  );
}
