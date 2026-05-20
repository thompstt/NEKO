/**
 * HankoStamp — the small kanji ink stamp used in many contexts:
 *  - on chapter covers ("完" when complete)
 *  - on page tiles ("完")
 *  - on the export dialog ("承認" READY)
 *  - on disconnect banner ("断")
 *  - on glossary popover ("用")
 *  - inside settings stage cards (the stage kanji at 38px)
 *
 * One small reusable primitive replaces 6+ near-duplicates in the mockups.
 */

import { cn } from "../../util/cn";

interface Props {
  /** The kanji glyph. */
  glyph: string;
  /** Hex color (defaults to vermillion). */
  color?: string;
  /** Pixel size (square). */
  size?: number;
  /** Outlined variant (transparent fill, colored border + text). */
  outlined?: boolean;
  /** Rotation in degrees (defaults to -3°). */
  tilt?: number;
  className?: string;
}

export default function HankoStamp({
  glyph,
  color = "var(--color-hanko)",
  size = 28,
  outlined,
  tilt = -3,
  className,
}: Props) {
  return (
    <span
      className={cn(
        "inline-flex items-center justify-center font-serif-ja font-bold leading-none rounded-stamp shadow-stamp shrink-0",
        outlined ? "bg-transparent" : "",
        className,
      )}
      style={{
        width: size,
        height: size,
        background: outlined ? "transparent" : color,
        color: outlined ? color : "var(--color-page)",
        border: outlined ? `2px solid ${color}` : `1.5px solid ${color}`,
        transform: `rotate(${tilt}deg)`,
        fontSize: size * 0.58,
      }}
      aria-hidden
    >
      {glyph}
    </span>
  );
}
