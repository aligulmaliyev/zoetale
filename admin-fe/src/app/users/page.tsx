import type { Metadata } from "next";
import { Suspense } from "react";

import { UsersPage } from "@/components/pages/users-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).nav.users };
}

export default function Users() {
  return (
    <Suspense>
      <UsersPage />
    </Suspense>
  );
}
