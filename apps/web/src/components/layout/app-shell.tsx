"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode, useEffect, useRef } from "react";
import { BillingBanner } from "@/components/billing/billing-banner";
import { CalendarBanner } from "@/components/layout/calendar-banner";
import { LogoMark, Wordmark } from "@/components/layout/logo";
import { Popover } from "@/components/layout/menu";
import { NotificationsBell } from "@/components/layout/notifications-bell";
import { RealtimeBridge } from "@/components/layout/realtime-bridge";
import { Avatar, LiveDot } from "@/components/ui/data";
import { Drawer } from "@/components/ui/drawer";
import {
  BoltIcon,
  CalendarIcon,
  CardIcon,
  ChartIcon,
  ChatIcon,
  ChevronDownIcon,
  CogIcon,
  DotsIcon,
  HelpIcon,
  HomeIcon,
  LogoutIcon,
  PanelIcon,
  PhoneIcon,
  PhoneMissedIcon,
  SearchIcon,
  UsersIcon,
} from "@/components/ui/icons";
import { useStoredFlag } from "@/hooks/use-stored-flag";
import { ToastProvider } from "@/components/ui/toast";
import { cx } from "@/components/ui/primitives";
import { useConversations, useSettings } from "@/lib/api/hooks";
import { clearSessionCache } from "@/lib/session-cache";
import { getSupabaseBrowser } from "@/lib/supabase/client";

type IconType = typeof HomeIcon;
interface NavItem {
  href: string;
  label: string;
  icon: IconType;
  badge?: "chats";
}

interface NavGroup {
  title: string;
  items: NavItem[];
}

const NAV_GROUPS: NavGroup[] = [
  {
    title: "Overview",
    items: [{ href: "/dashboard", label: "Dashboard", icon: HomeIcon }],
  },
  {
    title: "Customers",
    items: [
      { href: "/calls", label: "Missed Calls", icon: PhoneMissedIcon },
      { href: "/leads", label: "Leads", icon: UsersIcon },
      { href: "/conversations", label: "Conversations", icon: ChatIcon, badge: "chats" },
      { href: "/appointments", label: "Appointments", icon: CalendarIcon },
    ],
  },
  {
    title: "AI",
    items: [
      { href: "/ai-voice", label: "AI Voice Calls", icon: PhoneIcon },
      { href: "/automations", label: "Automations", icon: BoltIcon },
    ],
  },
  {
    title: "Insights",
    items: [{ href: "/analytics", label: "Analytics", icon: ChartIcon }],
  },
  {
    title: "Business & Account",
    items: [
      { href: "/settings", label: "Settings", icon: CogIcon },
      { href: "/billing", label: "Billing", icon: CardIcon },
      { href: "/help", label: "Help & Support", icon: HelpIcon },
    ],
  },
];

// Phones: five thumb-reachable destinations; everything else lives under "More".
const MOBILE_TABS: NavItem[] = [
  { href: "/dashboard", label: "Home", icon: HomeIcon },
  { href: "/calls", label: "Calls", icon: PhoneMissedIcon },
  { href: "/leads", label: "Leads", icon: UsersIcon },
  { href: "/conversations", label: "Chats", icon: ChatIcon, badge: "chats" },
];
const MORE_LINKS: NavItem[] = [
  { href: "/ai-voice", label: "AI Voice Calls", icon: PhoneIcon },
  { href: "/appointments", label: "Appointments", icon: CalendarIcon },
  { href: "/analytics", label: "Analytics", icon: ChartIcon },
  { href: "/automations", label: "Automations", icon: BoltIcon },
  { href: "/settings", label: "Settings", icon: CogIcon },
  { href: "/billing", label: "Billing", icon: CardIcon },
  { href: "/help", label: "Help & Support", icon: HelpIcon },
];

const COLLAPSE_KEY = "mc.sidebar.collapsed";

export function AppShell({
  businessName,
  email,
  children,
}: {
  businessName: string;
  email: string | null;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const [collapsed, setCollapsed] = useStoredFlag(COLLAPSE_KEY);
  // The sheet is "open for" one path: navigating anywhere closes it without an effect.
  const [morePath, setMorePath] = useState<string | null>(null);
  const moreOpen = morePath === pathname;
  const setMoreOpen = (open: boolean) => setMorePath(open ? pathname : null);
  const [signingOut, setSigningOut] = useState(false);
  const [query, setQuery] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);

  // "/" jumps to search (unless the person is already typing somewhere).
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      const el = document.activeElement as HTMLElement | null;
      if (el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))) return;
      if (!searchRef.current || searchRef.current.offsetParent === null) return;
      e.preventDefault();
      searchRef.current.focus();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const { data: convos } = useConversations();
  const { data: settings } = useSettings();

  const unread = (convos?.items ?? []).reduce((n, c) => n + (c.unread_count > 0 ? 1 : 0), 0);
  const aiOn = settings?.ai_enabled ?? true;

  const toggleCollapsed = () => setCollapsed(!collapsed);

  async function signOut() {
    setSigningOut(true);
    await getSupabaseBrowser().auth.signOut();
    clearSessionCache(); // so the next sign-in on this tab never renders this account's cached data
    router.replace("/login");
  }

  function onSearch(event: FormEvent) {
    event.preventDefault();
    const q = query.trim();
    router.push(q ? `/leads?q=${encodeURIComponent(q)}` : "/leads");
  }

  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`);
  const badgeFor = (item: NavItem) => (item.badge === "chats" && unread > 0 ? unread : 0);

  return (
    <ToastProvider>
      <div className="min-h-dvh bg-background">
        {/* ------------------------------------------------------------ desktop sidebar */}
        <aside
          className={cx(
            "fixed inset-y-0 left-0 z-30 hidden flex-col overflow-hidden bg-ink text-slate-300 transition-[width] duration-200 ease-out md:flex",
            collapsed ? "w-[72px]" : "w-[252px]",
          )}
        >
          <SidebarAmbience collapsed={collapsed} />

          <div className={cx("relative z-10 flex h-16 items-center gap-2.5 px-4", collapsed && "justify-center px-0")}>
            <LogoMark />
            {!collapsed && <Wordmark dark />}
          </div>

          <nav className="relative z-10 flex-1 space-y-3 overflow-y-auto sidebar-scroll px-3 pt-2" aria-label="Main">
            {NAV_GROUPS.map((group) => (
              <div key={group.title} className="space-y-0.5">
                {!collapsed && (
                  <p className="px-3 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400/80">
                    {group.title}
                  </p>
                )}
                {group.items.map((item) => (
                  <SideLink
                    key={item.href}
                    item={item}
                    active={isActive(item.href)}
                    collapsed={collapsed}
                    badge={badgeFor(item)}
                  />
                ))}
              </div>
            ))}
          </nav>

          <div className="relative z-10 space-y-2 border-t border-white/[0.08] p-3">
            <button
              type="button"
              onClick={toggleCollapsed}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-pressed={collapsed}
              className={cx(
                "flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm text-slate-400/80 transition hover:bg-white/[0.06] hover:text-slate-200",
                collapsed && "justify-center px-0",
              )}
            >
              <PanelIcon />
              {!collapsed && <span>Collapse</span>}
            </button>
            <div className={cx("flex items-center gap-3 rounded-xl bg-white/[0.07] p-2.5 ring-1 ring-inset ring-white/[0.08] shadow-[inset_0_1px_0_rgb(255_255_255/0.06)]", collapsed && "justify-center bg-transparent p-0 ring-0 shadow-none")}>
              <Avatar name={businessName} />
              {!collapsed && (
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-white" title={businessName}>
                    {businessName}
                  </p>
                  <p className="flex items-center gap-1.5 text-xs text-slate-400">
                    <LiveDot tone={aiOn ? "success" : "warning"} />
                    {aiOn ? "AI assistant on" : "AI assistant paused"}
                  </p>
                </div>
              )}
            </div>
          </div>
        </aside>

        {/* ---------------------------------------------------------------- top bar */}
        <div className={cx("transition-[padding] duration-200 ease-out", collapsed ? "md:pl-[72px]" : "md:pl-[252px]")}>
          <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-line/80 bg-white/90 px-4 shadow-[0_1px_3px_rgb(11_16_32/0.06)] backdrop-blur-xl backdrop-saturate-150 md:h-16 md:px-8">
            <Link href="/dashboard" className="flex items-center gap-2 md:hidden" aria-label="MissedCall AI home">
              <LogoMark className="h-7 w-7" />
              <Wordmark />
            </Link>

            <form onSubmit={onSearch} role="search" className="relative hidden max-w-md flex-1 md:block">
              <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                ref={searchRef}
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search leads by name, phone or service  ( / )"
                aria-label="Search leads"
                maxLength={100}
                className="h-10 w-full rounded-xl border border-slate-200 bg-slate-50/80 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400/70 shadow-[inset_0_1px_2px_rgb(11_16_32/0.04)] transition focus:border-indigo-400 focus:bg-white focus:outline-none focus:ring-4 focus:ring-indigo-500/10 focus:shadow-[0_0_0_4px_rgb(79_70_229/0.08)]"
              />
            </form>

            <div className="ml-auto flex items-center gap-1">
              <RealtimeBridge />
              <NotificationsBell />

              <Link
                href="/help"
                aria-label="Help and support"
                className="hidden h-10 w-10 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 hover:text-slate-900 md:flex"
              >
                <HelpIcon />
              </Link>

              <span className="mx-1.5 hidden h-6 w-px bg-line md:block" aria-hidden="true" />

              <span className="hidden max-w-[10rem] truncate rounded-lg border border-line px-2.5 py-1.5 text-sm font-medium text-slate-700 lg:block" title={businessName}>
                {businessName}
              </span>

              <Popover
                label="Account"
                width="w-64"
                trigger={({ open, toggle }) => (
                  <button
                    type="button"
                    data-trigger
                    onClick={toggle}
                    aria-expanded={open}
                    aria-label="Account menu"
                    className="ml-1 flex items-center gap-1.5 rounded-lg p-1 transition hover:bg-slate-100"
                  >
                    <Avatar name={email ?? businessName} size="sm" />
                    <ChevronDownIcon className="hidden h-4 w-4 text-slate-400 md:block" />
                  </button>
                )}
              >
                {(close) => (
                  <div>
                    <div className="border-b border-line px-2.5 pb-2.5 pt-2">
                      <p className="truncate text-sm font-medium text-slate-900">{businessName}</p>
                      <p className="truncate text-xs text-slate-500">{email}</p>
                    </div>
                    <div className="py-1">
                      <MenuLink href="/settings" onClick={close} icon={<CogIcon className="h-4 w-4" />} label="Settings" />
                      <MenuLink href="/billing" onClick={close} icon={<CardIcon className="h-4 w-4" />} label="Billing" />
                      <MenuLink href="/help" onClick={close} icon={<HelpIcon className="h-4 w-4" />} label="Help & Support" />
                    </div>
                    <div className="border-t border-line pt-1">
                      <button
                        type="button"
                        onClick={signOut}
                        disabled={signingOut}
                        className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm text-slate-700 transition hover:bg-slate-100 disabled:opacity-60"
                      >
                        <LogoutIcon className="h-4 w-4" />
                        {signingOut ? "Signing out…" : "Sign out"}
                      </button>
                    </div>
                  </div>
                )}
              </Popover>
            </div>
          </header>

          <main className="px-4 pb-28 pt-6 sm:px-6 md:px-8 md:pb-10 md:pt-8">
            <div className="mx-auto max-w-[1400px]">
              <BillingBanner />
              <CalendarBanner />
              <div key={pathname.split("/")[1]} className="animate-fade-up">
                {children}
              </div>
            </div>
          </main>
        </div>

        {/* ----------------------------------------------------- mobile bottom navigation */}
        <nav
          className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line/70 bg-white/92 pb-[env(safe-area-inset-bottom)] shadow-[0_-1px_3px_rgb(11_16_32/0.06)] backdrop-blur-xl backdrop-saturate-150 md:hidden"
          aria-label="Main"
        >
          {MOBILE_TABS.map((item) => (
            <MobileTab key={item.href} item={item} active={isActive(item.href)} badge={badgeFor(item)} />
          ))}
          <button
            type="button"
            onClick={() => setMoreOpen(true)}
            className={cx(
              "flex min-h-14 flex-col items-center justify-center gap-0.5 text-[11px] font-medium transition",
              MORE_LINKS.some((l) => isActive(l.href)) ? "text-indigo-700" : "text-slate-500",
            )}
          >
            <DotsIcon />
            More
          </button>
        </nav>

        <Drawer open={moreOpen} onClose={() => setMoreOpen(false)} title="More" subtitle={businessName}>
          <ul className="space-y-1">
            {MORE_LINKS.map(({ href, label, icon: Icon }) => (
              <li key={href}>
                <Link
                  href={href}
                  className={cx(
                    "flex min-h-12 items-center gap-3 rounded-xl px-3 text-[15px] font-medium transition",
                    isActive(href) ? "bg-indigo-50 text-indigo-700" : "text-slate-700 hover:bg-slate-100",
                  )}
                >
                  <Icon />
                  {label}
                </Link>
              </li>
            ))}
          </ul>
          <button
            type="button"
            onClick={signOut}
            disabled={signingOut}
            className="mt-4 flex min-h-12 w-full items-center gap-3 rounded-xl border border-line px-3 text-[15px] font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
          >
            <LogoutIcon />
            {signingOut ? "Signing out…" : "Sign out"}
          </button>
        </Drawer>
      </div>
    </ToastProvider>
  );
}

// A quiet "this is an AI product" backdrop for the sidebar: a two-tone (violet + cyan) glow, and, only in the
// blank band below the nav links, a small node cluster (the same idea as the dashboard's AI Business Core, at
// rest). Both are masked/positioned to stay OUT of the nav-links band, so they can never sit behind a link's
// text or icon. The node cluster is dropped entirely in collapsed mode, where there is no room for it. Pure
// CSS/SVG, no images to fetch; frozen under prefers-reduced-motion (globals.css). aria-hidden throughout.
function SidebarAmbience({ collapsed }: { collapsed: boolean }) {
  // Confined to the lower-right of a 100x100 tile that is itself only painted over the blank band
  // (see the wrapper's `top-[44%] bottom-[16%]` below) — nowhere near the icon column on the left.
  const nodes: [number, number][] = [
    [58, 20], [86, 34], [70, 58], [94, 70], [64, 86],
  ];
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-0 z-0">
      <div className="sidebar-glow" />
      {!collapsed && (
        <svg
          className="sidebar-network absolute inset-x-0 top-[44%] h-[40%] w-full opacity-[0.22]"
          viewBox="0 0 100 100"
          preserveAspectRatio="xMidYMid slice"
        >
          {nodes.slice(1).map(([x, y], i) => {
            const [px, py] = nodes[i];
            return <line key={`l${i}`} x1={px} y1={py} x2={x} y2={y} stroke="#67e8f9" strokeWidth="0.35" />;
          })}
          {nodes.map(([x, y], i) => (
            <circle key={`n${i}`} cx={x} cy={y} r={i === 2 ? 1.8 : 1.1} fill={i === 2 ? "#c4b5fd" : "#67e8f9"} />
          ))}
        </svg>
      )}
    </div>
  );
}

function SideLink({ item, active, collapsed, badge }: { item: NavItem; active: boolean; collapsed: boolean; badge: number }) {
  const Icon = item.icon;
  return (
    <Link
      href={item.href}
      aria-current={active ? "page" : undefined}
      aria-label={collapsed ? item.label : undefined}
      title={collapsed ? item.label : undefined}
      className={cx(
        "group relative flex min-h-10 items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors duration-150",
        collapsed && "justify-center px-0",
        active
          ? "bg-white/[0.11] text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.12),inset_0_0_0_1px_rgb(255_255_255/0.07),0_6px_20px_-6px_rgb(124_58_237/0.5)]"
          : "text-slate-400/90 hover:bg-white/[0.06] hover:text-slate-200",
      )}
    >
      {active && <span className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-full bg-violet-400 shadow-[0_0_10px_2px_rgb(167_139_250/0.7)]" aria-hidden="true" />}
      <Icon className="h-[18px] w-[18px] shrink-0" />
      {!collapsed && <span className="flex-1 truncate">{item.label}</span>}
      {badge > 0 && (
        <span
          className={cx(
            "tnum rounded-full bg-indigo-500 px-1.5 text-[11px] font-semibold text-white",
            collapsed && "absolute right-1.5 top-1 px-1 text-[10px]",
          )}
          aria-label={`${badge} unread`}
        >
          {badge}
        </span>
      )}
    </Link>
  );
}

function MobileTab({ item, active, badge }: { item: NavItem; active: boolean; badge: number }) {
  const Icon = item.icon;
  return (
    <Link
      href={item.href}
      aria-current={active ? "page" : undefined}
      className={cx(
        "relative flex min-h-14 flex-col items-center justify-center gap-0.5 text-[11px] font-medium transition",
        active ? "text-indigo-700" : "text-slate-500",
      )}
    >
      {active && <span className="absolute inset-x-6 top-0 h-0.5 rounded-full bg-indigo-600" aria-hidden="true" />}
      <Icon />
      {item.label}
      {badge > 0 && (
        <span className="tnum absolute right-[22%] top-1.5 rounded-full bg-indigo-600 px-1.5 text-[10px] font-semibold text-white" aria-label={`${badge} unread`}>
          {badge}
        </span>
      )}
    </Link>
  );
}

function MenuLink({ href, label, icon, onClick }: { href: string; label: string; icon: ReactNode; onClick: () => void }) {
  return (
    <Link href={href} onClick={onClick} className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm text-slate-700 transition hover:bg-slate-100">
      {icon}
      {label}
    </Link>
  );
}
