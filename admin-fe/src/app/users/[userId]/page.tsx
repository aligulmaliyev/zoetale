import type { Metadata } from "next";

import { UserDetailPage } from "@/components/pages/user-detail-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).nav.users };
}

export default async function UserDetail({ params }: PageProps<"/users/[userId]">) {
  const { userId } = await params;
  return <UserDetailPage userId={userId} />;
}
