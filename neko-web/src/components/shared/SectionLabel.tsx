/**
 * SectionLabel — the small UPPERCASE tracked label used as section markers
 * throughout the UI (e.g. "PAGES", "TRANSCRIPT", "ROUTING").
 */

import { cn } from "../../util/cn";

interface Props extends React.HTMLAttributes<HTMLSpanElement> {
  children: React.ReactNode;
}

export default function SectionLabel({ className, children, ...rest }: Props) {
  return (
    <span {...rest} className={cn("label-section", className)}>
      {children}
    </span>
  );
}
