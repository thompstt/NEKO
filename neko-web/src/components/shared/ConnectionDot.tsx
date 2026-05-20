/**
 * ConnectionDot — 6×6 dot + small italic status text. Reflects the
 * server-health query. Tappable to open the disconnect banner / retry.
 *
 * Originally `ConnectionStatus.tsx`. Re-skinned for Reader's Desk.
 */

import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";

export default function ConnectionDot() {
  const { data, isError } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 10_000,
    retry: false,
  });
  const connected = !!data && !isError;

  return (
    <span className="inline-flex items-center gap-2 font-serif italic text-[12px] text-ink-2">
      <span
        className="w-1.5 h-1.5 rounded-full"
        style={{ background: connected ? "var(--color-status-ok)" : "var(--color-hanko)" }}
      />
      {connected ? `connected · v${data!.version}` : "disconnected"}
    </span>
  );
}
