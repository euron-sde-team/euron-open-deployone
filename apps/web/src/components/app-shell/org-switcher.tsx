"use client";

import { Building2Icon, CheckIcon, ChevronsUpDownIcon } from "lucide-react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useCurrentOrg, useOrgs } from "@/features/orgs/api";
import { cn } from "@/lib/cn";
import { roleLabel } from "@/lib/roles";
import { useUiPrefs } from "@/lib/store";

/** The current organization, with a menu to switch when there is more than one. */
export function OrgSwitcher({ collapsed = false, onNavigate }: { collapsed?: boolean; onNavigate?: () => void }) {
  const { data: orgs } = useOrgs();
  const { org } = useCurrentOrg();
  const setOrg = useUiPrefs((s) => s.setOrg);
  if (!orgs || !org) return <div className="h-12 animate-pulse rounded-xl bg-accent/60" aria-hidden />;
  const letter = org.name.slice(0, 1).toUpperCase();
  const button = (
    <span
      className={cn(
        "flex h-12 w-full items-center gap-2.5 rounded-xl bg-card px-2.5 text-left shadow-[var(--elev-1)] transition-colors hover:bg-accent/60",
        collapsed && "justify-center px-0",
      )}
    >
      <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-primary-soft text-[13px] font-semibold text-primary">{letter}</span>
      {!collapsed && (
        <>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-semibold">{org.name}</span>
            <span className="block text-[11.5px] text-muted-foreground">{roleLabel(org.role)}</span>
          </span>
          {orgs.length > 1 && <ChevronsUpDownIcon className="size-4 text-subtle" />}
        </>
      )}
    </span>
  );
  if (orgs.length < 2) return <div data-qa="org-name">{button}</div>;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className="w-full rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-label="Switch organization">
        {button}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-60">
        <DropdownMenuLabel>Organizations</DropdownMenuLabel>
        {orgs.map((o) => (
          <DropdownMenuItem
            key={o.id}
            onClick={() => {
              setOrg(o.id);
              onNavigate?.();
            }}
          >
            <Building2Icon />
            <span className="flex-1 truncate">{o.name}</span>
            {o.id === org.id && <CheckIcon className="text-primary" />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

