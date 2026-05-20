/**
 * Tiny className-joiner. We don't pull in `clsx` to keep deps minimal —
 * Tailwind's `tailwind-merge` isn't needed because we never compose
 * conflicting utilities through this.
 */
export function cn(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}
