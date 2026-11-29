"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useUnsubscribe, useUnsubscribeLink } from "@/hooks/use-account";
import { useMessages } from "@/i18n/locale-provider";
import { ApiError } from "@/lib/api-client";
import { routes } from "@/lib/routes";

const EMAIL_SETTINGS = `${routes.account}#emails`;

/** M50: an email's "Unsubscribe from this kind of email" link. It asks first (a mail
 * scanner that opens the link changes nothing), then turns the kind off. */
export function UnsubscribePage() {
  const token = useSearchParams().get("token");
  const text = useMessages().unsubscribe;
  return (
    <div className="mx-auto flex w-full max-w-lg flex-col gap-5 px-4 py-16">
      <h1 className="font-display text-2xl font-semibold tracking-[-0.02em]">{text.title}</h1>
      {token ? <UnsubscribeLink token={token} /> : <LinkProblem reason="invalid" />}
    </div>
  );
}

function UnsubscribeLink({ token }: { token: string }) {
  const text = useMessages().unsubscribe;
  const link = useUnsubscribeLink(token);
  const unsubscribe = useUnsubscribe(token);

  if (link.error) {
    const reason = linkProblem(link.error);
    return reason ? <LinkProblem reason={reason} /> : <ErrorAlert error={link.error} />;
  }
  if (!link.data) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted" role="status">
        <Spinner />
        {text.checking}
      </p>
    );
  }
  const isStudio = link.data.category === "studio";
  if (!link.data.is_enabled) {
    return (
      <div className="flex flex-col gap-4">
        <Alert tone="success" title={isStudio ? text.studioDone : text.creditsDone}>
          {text.doneBody}
        </Alert>
        <div>
          <Link href={EMAIL_SETTINGS} className={buttonClasses("secondary")}>
            {text.settings}
          </Link>
        </div>
      </div>
    );
  }
  const reason = unsubscribe.error ? linkProblem(unsubscribe.error) : null;
  if (reason) {
    return <LinkProblem reason={reason} />;
  }
  return (
    <div className="flex flex-col gap-4">
      <h2 className="text-lg font-semibold">{isStudio ? text.studioTitle : text.creditsTitle}</h2>
      <p className="text-sm text-muted-strong">{isStudio ? text.studioBody : text.creditsBody}</p>
      {unsubscribe.error && (
        <ErrorAlert error={unsubscribe.error} onDismiss={() => unsubscribe.reset()} />
      )}
      <div className="flex flex-wrap gap-3">
        <Button
          variant="primary"
          disabled={unsubscribe.isPending}
          onClick={() => unsubscribe.mutate()}
        >
          {unsubscribe.isPending ? text.confirming : text.confirm}
        </Button>
        <Link href={EMAIL_SETTINGS} className={buttonClasses("secondary")}>
          {text.settings}
        </Link>
      </div>
    </div>
  );
}

type Problem = "invalid" | "expired";

/** A forged, incomplete, or old link (`422`, `details.reason`); null for anything else. */
function linkProblem(error: unknown): Problem | null {
  if (!(error instanceof ApiError) || error.status !== 422) {
    return null;
  }
  return error.details.reason === "expired" ? "expired" : "invalid";
}

function LinkProblem({ reason }: { reason: Problem }) {
  const text = useMessages().unsubscribe;
  return (
    <div className="flex flex-col gap-4">
      <Alert tone="warning" title={reason === "expired" ? text.expiredTitle : text.invalidTitle}>
        {reason === "expired" ? text.expiredBody : text.invalidBody}
      </Alert>
      <div>
        <Link href={EMAIL_SETTINGS} className={buttonClasses("secondary")}>
          {text.settings}
        </Link>
      </div>
    </div>
  );
}
