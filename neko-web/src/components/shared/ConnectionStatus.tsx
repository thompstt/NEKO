// neko-web/src/components/shared/ConnectionStatus.tsx
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";

export default function ConnectionStatus() {
  const { data, isError } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 10_000,
    retry: false,
  });

  const connected = !!data && !isError;

  return (
    <div className="flex items-center gap-2 text-xs">
      <span
        className={`h-2 w-2 rounded-full ${
          connected ? "bg-green-500" : "bg-red-500"
        }`}
      />
      <span className="text-neutral-400">
        {connected ? `v${data.version}` : "disconnected"}
      </span>
    </div>
  );
}
