import type { Metadata } from "next";

import { ServerDetailScreen } from "@/features/servers/components/server-detail-screen";

export const metadata: Metadata = { title: "Server" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ServerDetailScreen id={id} />;
}
