"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

// Short labels on a phone, so all six fit on one row at 390px.
const LINKS = [
  { href: "/", label: "Apply by hand", short: "Jobs" },
  { href: "/ready", label: "Ready to send", short: "Ready" },
  { href: "/projects", label: "Projects", short: "Leads" },
  { href: "/tracker", label: "Tracker", short: "Tracker" },
  { href: "/health", label: "Health", short: "Health" },
  { href: "/settings", label: "Settings", short: "Settings" },
];

export function NavLinks() {
  const path = usePathname();
  return (
    <nav className="flex gap-1 overflow-x-auto text-sm [scrollbar-width:none]">
      {LINKS.map((l) => {
        const active = l.href === "/" ? path === "/" : path.startsWith(l.href);
        return (
          <Link
            key={l.href}
            href={l.href}
            className={`whitespace-nowrap rounded-md px-2 py-1.5 sm:px-3 ${
              active ? "bg-accent text-accent-ink" : "text-muted hover:bg-line/60 hover:text-ink"
            }`}
          >
            <span className="sm:hidden">{l.short}</span>
            <span className="hidden sm:inline">{l.label}</span>
          </Link>
        );
      })}
    </nav>
  );
}
