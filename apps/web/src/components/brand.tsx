import { cn } from "@/lib/cn";

/** The DeployOne mark: a release rising from a server rack. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 44 44" aria-hidden className={cn("size-7", className)}>
      <rect width="44" height="44" rx="12" className="fill-primary" />
      <g className="stroke-primary-foreground" strokeWidth="2.4" fill="none" strokeLinecap="round" strokeLinejoin="round">
        <rect x="11" y="25" width="22" height="9" rx="2.5" />
        <path d="M15.5 29.5h0.01" strokeWidth="3" />
        <path d="M22 21V9.5" />
        <path d="M16.5 15 22 9.5 27.5 15" />
      </g>
    </svg>
  );
}

export function BrandLogo({ collapsed = false, className }: { collapsed?: boolean; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <BrandMark />
      {!collapsed && <span className="text-[15px] font-semibold tracking-[-0.02em]">DeployOne</span>}
    </span>
  );
}
