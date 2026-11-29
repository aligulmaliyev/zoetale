import { CheckoutPage } from "@/components/checkout-page";

export default async function BillingCheckout(
  props: PageProps<"/app/billing/checkout/[sessionId]">,
) {
  const { sessionId } = await props.params;
  return <CheckoutPage sessionId={sessionId} />;
}
