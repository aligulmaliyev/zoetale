import { LegalDocument, publicPageMetadata } from "@/components/landing/legal-document";

export function generateMetadata() {
  return publicPageMetadata("acceptableUse");
}

export default function AcceptableUsePage() {
  return <LegalDocument page="acceptableUse" />;
}
