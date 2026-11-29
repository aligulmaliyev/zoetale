import { Suspense } from "react";

import { SignInPage } from "@/components/sign-in-page";

export default function SignIn() {
  return (
    <Suspense>
      <SignInPage />
    </Suspense>
  );
}
