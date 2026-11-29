import { jsonLdText } from "@/lib/structured-data";

/** M44: schema.org data for search engines, as a JSON-LD script. */
export function JsonLd({ data }: { data: unknown }) {
  return (
    <script
      type="application/ld+json"
      // The text is our own JSON with `<` escaped (`jsonLdText`), so it cannot close the tag.
      dangerouslySetInnerHTML={{ __html: jsonLdText(data) }}
    />
  );
}
