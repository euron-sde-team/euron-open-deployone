import {
  ActivityIcon,
  FolderGit2Icon,
  GaugeIcon,
  RocketIcon,
  ServerIcon,
  SettingsIcon,
  ShieldCheckIcon,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Shows the pending production confirmations count. */
  badge?: "approvals";
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    label: "Ship",
    items: [
      { href: "/overview", label: "Overview", icon: GaugeIcon },
      { href: "/projects", label: "Projects", icon: FolderGit2Icon },
      { href: "/deployments", label: "Deployments", icon: RocketIcon },
      { href: "/approvals", label: "Approvals", icon: ShieldCheckIcon, badge: "approvals" },
    ],
  },
  {
    label: "Run",
    items: [
      { href: "/servers", label: "Servers", icon: ServerIcon },
      { href: "/settings", label: "Settings", icon: SettingsIcon },
    ],
  },
];

export const ADMIN_NAV: NavItem[] = [{ href: "/admin/system", label: "System", icon: ActivityIcon }];

/** The nav item a path belongs to: the longest matching prefix. */
export function activeHref(pathname: string): string | null {
  const path = pathname.replace(/\/+$/, "") || "/";
  const hrefs = [...NAV.flatMap((g) => g.items), ...ADMIN_NAV].map((i) => i.href);
  return hrefs.filter((h) => path === h || path.startsWith(`${h}/`)).sort((a, b) => b.length - a.length)[0] ?? null;
}
