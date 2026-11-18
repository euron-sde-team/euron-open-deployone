import type { Metadata } from "next";
import { Suspense } from "react";

import { ApprovalsScreen } from "@/features/approvals/components/approvals-screen";

export const metadata: Metadata = { title: "Approvals" };

export default function Page() {
  return (
    <Suspense>
      <ApprovalsScreen />
    </Suspense>
  );
}
