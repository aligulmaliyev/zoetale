import { LegalDocument, publicPageMetadata } from "@/components/landing/legal-document";

export function generateMetadata() {
  return publicPageMetadata("privacy");
}

export default function PrivacyPage() {
  return <LegalDocument page="privacy" />;
}
