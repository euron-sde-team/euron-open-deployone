"use client";

import { useRouter } from "next/navigation";
import * as React from "react";

import { BrandMark } from "@/components/brand";
import { useMe } from "@/features/auth/api";

/** The front door: the overview for a signed-in person, else sign in. */
export default function Home() {
  const router = useRouter();
  const me = useMe();
  React.useEffect(() => {
    if (me.data === null) router.replace("/login");
    else if (me.data) router.replace("/overview");
  }, [me.data, router]);
  return (
    <div className="flex min-h-dvh items-center justify-center bg-background" aria-busy>
      <div className="flex flex-col items-center gap-3 text-muted-foreground">
        <BrandMark className="size-10 animate-pulse" />
        <span className="text-[13px]">Opening DeployOne...</span>
      </div>
    </div>
  );
}
