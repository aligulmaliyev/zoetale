import { HEADLINE } from "@/components/landing/hero";

/** A landing section's small label, title, and introduction. */
export function SectionIntro({
  eyebrow,
  title,
  intro,
  headingId,
  headingLevel = 2,
}: {
  eyebrow: string;
  title: string;
  intro?: string;
  headingId: string;
  headingLevel?: 1 | 2;
}) {
  const Heading = headingLevel === 1 ? "h1" : "h2";
  return (
    <div className="reveal flex max-w-2xl flex-col gap-4">
      <p className="slate text-muted">{eyebrow}</p>
      <Heading id={headingId} className={`${HEADLINE} text-3xl leading-[1.1] sm:text-[2.5rem]`}>
        {title}
      </Heading>
      {intro && <p className="text-base leading-7 text-muted-strong">{intro}</p>}
    </div>
  );
}
