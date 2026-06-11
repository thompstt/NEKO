import { cn } from "../../util/cn";

interface Props {
  title: string;
  current: number; // 0-based
  total: number;
  visible: boolean;
  onExit: () => void;
}

export default function ReaderHeader({ title, current, total, visible, onExit }: Props) {
  return (
    <header
      className={cn(
        "absolute top-0 left-0 right-0 z-30 flex items-center gap-4 px-6 h-14",
        "bg-ink/85 backdrop-blur-sm border-b border-paper/10 text-paper",
        "transition-transform duration-150",
        visible ? "translate-y-0" : "-translate-y-full",
      )}
    >
      <button
        type="button"
        aria-label="Exit reader"
        onClick={onExit}
        className="font-serif text-[18px] leading-none text-paper/80 hover:text-hanko cursor-pointer select-none shrink-0 focus-visible:outline focus-visible:outline-2 focus-visible:outline-hanko focus-visible:outline-offset-2"
      >
        ✕
      </button>
      <span className="font-serif text-[15px] truncate min-w-0 flex-1">{title}</span>
      <span className="ml-auto font-serif italic text-[13px] text-paper/70 tabular-nums shrink-0">
        {current + 1} / {total}
      </span>
    </header>
  );
}
