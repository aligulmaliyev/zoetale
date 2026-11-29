import { Suspense } from "react";

import { ConfirmAgePage } from "@/components/sign-in-page";

export default function ConfirmAge() {
  return (
    <Suspense>
      <ConfirmAgePage />
    </Suspense>
  );
}
