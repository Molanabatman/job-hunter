"use client";

import type { ReactNode } from "react";
import { useFormStatus } from "react-dom";

/** Submit button for a card's status form: disabled while the action runs, so a double tap sends one request. */
export function StatusButton({ children, className }: { children: ReactNode; className: string }) {
  const { pending } = useFormStatus();
  return (
    <button type="submit" disabled={pending} className={`${className} disabled:opacity-60`}>
      {children}
    </button>
  );
}
