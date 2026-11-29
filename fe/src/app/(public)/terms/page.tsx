import { LegalDocument, publicPageMetadata } from "@/components/landing/legal-document";

export function generateMetadata() {
  return publicPageMetadata("terms");
}

export default function TermsPage() {
  return <LegalDocument page="terms" />;
}
