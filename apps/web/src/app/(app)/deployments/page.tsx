import type { Metadata } from "next";
import { Suspense } from "react";

import { DeploymentsScreen } from "@/features/deployments/components/deployments-screen";

export const metadata: Metadata = { title: "Deployments" };

export default function Page() {
  return (
    <Suspense>
      <DeploymentsScreen />
    </Suspense>
  );
}
