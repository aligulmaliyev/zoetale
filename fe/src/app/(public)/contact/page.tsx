import { ContactDocument, publicPageMetadata } from "@/components/landing/legal-document";

export function generateMetadata() {
  return publicPageMetadata("contact");
}

export default function ContactPage() {
  return <ContactDocument />;
}
