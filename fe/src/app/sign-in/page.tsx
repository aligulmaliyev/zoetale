import { Suspense } from "react";

import { SignInPage } from "@/components/sign-in-page";

/** A direct visit or reload of `/sign-in`: the sign-in card as a page. */
export default function SignIn() {
  return (
    <Suspense>
      <SignInPage />
    </Suspense>
  );
}
