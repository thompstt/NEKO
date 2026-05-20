/**
 * DisconnectBanner — full-width hatched banner that appears when the server
 * health check fails. Auto-retries; shows the next retry countdown.
 *
 * Renders nothing if connected. Sits ABOVE the workspace body, BELOW the
 * DeskHeader.
 */

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import HankoStamp from "../shared/HankoStamp";
import InkButton from "../shared/InkButton";

export default function DisconnectBanner() {
  const { data, isError, refetch, failureCount } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 10_000,
    retry: false,
  });
  const connected = !!data && !isError;

  // Countdown to next retry, purely cosmetic — the actual refetch is on the
  // 10s interval above.
  const [countdown, setCountdown] = useState(4);
  useEffect(() => {
    if (connected) return;
    const t = setInterval(() => setCountdown((n) => (n <= 1 ? 4 : n - 1)), 1000);
    return () => clearInterval(t);
  }, [connected]);

  if (connected) return null;

  return (
    <div
      className="flex items-center gap-3 px-10 py-2.5 border-b border-hanko shrink-0"
      style={{
        background: "repeating-linear-gradient(45deg, #c8332b1c 0 8px, transparent 8px 16px)",
      }}
    >
      <HankoStamp glyph="断" outlined size={28} tilt={-4} />
      <div className="flex-1">
        <div className="font-serif text-[14px] font-semibold text-ink">Lost contact with neko-server.</div>
        <div className="font-serif italic text-[12px] text-ink-2 mt-0.5">
          Edits will save once the connection returns. Retrying in {countdown}s · attempt {failureCount} of ∞.
        </div>
      </div>
      <InkButton variant="ghost" small>view logs</InkButton>
      <InkButton variant="hanko" small onClick={() => refetch()}>retry now</InkButton>
    </div>
  );
}
