import { LegalDocument, publicPageMetadata } from "@/components/landing/legal-document";

export function generateMetadata() {
  return publicPageMetadata("refunds");
}

export default function RefundsPage() {
  return <LegalDocument page="refunds" />;
}
