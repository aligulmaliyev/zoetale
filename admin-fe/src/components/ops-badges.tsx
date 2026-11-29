import { Badge, type BadgeTone } from "@/components/ui/badge";
import { useMessages } from "@/i18n/locale-provider";
import type { SubscriptionStatus, TransactionStatus } from "@/lib/admin-ops";

const SUBSCRIPTION_TONES: Record<SubscriptionStatus, BadgeTone> = {
  trialing: "info",
  active: "success",
  past_due: "danger",
  paused: "warning",
  canceled: "neutral",
};

const TRANSACTION_TONES: Record<TransactionStatus, BadgeTone> = {
  completed: "success",
  failed: "danger",
  refunded: "neutral",
  partially_refunded: "warning",
};

export function SubscriptionStatusBadge({ status }: { status: SubscriptionStatus }) {
  const text = useMessages().ops.subscriptionStatuses;
  return <Badge tone={SUBSCRIPTION_TONES[status]}>{text[status]}</Badge>;
}

export function TransactionStatusBadge({ status }: { status: TransactionStatus }) {
  const text = useMessages().ops.transactionStatuses;
  return <Badge tone={TRANSACTION_TONES[status]}>{text[status]}</Badge>;
}
