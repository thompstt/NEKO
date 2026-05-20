/**
 * InkButton — the workhorse button of the Reader's Desk theme.
 * Serif typography, italic phrasing, sharp 3px corners.
 *
 * Variants:
 *   primary — solid ink-on-paper (most CTAs)
 *   ghost   — paper with thin ink border (secondary)
 *   hanko   — vermillion (destructive-or-important, e.g. "Export & seal")
 *   subtle  — text-only, no chrome (tertiary links)
 */

import { cn } from "../../util/cn";

type Variant = "primary" | "ghost" | "hanko" | "subtle";

interface Props extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  small?: boolean;
}

const VARIANT_CLASSES: Record<Variant, string> = {
  primary: "bg-ink text-page hover:bg-ink-2",
  ghost: "bg-transparent text-ink border border-ink-3/40 hover:border-ink-3 hover:bg-cream",
  hanko: "bg-hanko text-page hover:bg-hanko-dk",
  subtle: "bg-transparent text-ink-2 hover:text-ink",
};

export default function InkButton({ variant = "primary", small, className, children, ...rest }: Props) {
  return (
    <button
      type="button"
      {...rest}
      className={cn(
        "font-serif italic rounded-[3px] transition-colors cursor-pointer leading-tight disabled:opacity-40 disabled:cursor-not-allowed",
        small ? "text-xs px-3 py-1.5" : "text-[13px] px-[18px] py-2.5",
        VARIANT_CLASSES[variant],
        variant === "subtle" && (small ? "px-2.5" : "px-3.5"),
        className,
      )}
    >
      {children}
    </button>
  );
}
