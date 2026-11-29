import { Suspense } from "react";

import { SignInPage } from "@/components/sign-in-page";

/** M40: a soft navigation to `/sign-in` (the landing header's "Sign in") opens the card over
 * the page it came from; a direct visit or reload renders `app/sign-in/page.tsx` instead. */
export default function SignInModal() {
  return (
    <Suspense>
      <SignInPage isIntercepted />
    </Suspense>
  );
}
