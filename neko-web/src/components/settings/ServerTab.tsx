// neko-web/src/components/settings/ServerTab.tsx
import { useState, useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

export default function ServerTab() {
  const [url, setUrl] = useState(localStorage.getItem("serverUrl") || "");
  const [token, setToken] = useState(localStorage.getItem("authToken") || "");
  const queryClient = useQueryClient();

  useEffect(() => {
    localStorage.setItem("serverUrl", url);
  }, [url]);

  useEffect(() => {
    localStorage.setItem("authToken", token);
  }, [token]);

  return (
    <div className="max-w-md space-y-4">
      <div>
        <label className="mb-1 block text-sm text-neutral-400">Server URL</label>
        <input
          className="w-full rounded bg-neutral-800 px-3 py-2 text-sm text-white focus:outline-none focus:ring-1 focus:ring-blue-500"
          placeholder="http://localhost:8080"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
        <p className="mt-1 text-xs text-neutral-500">Leave empty for same-origin (default)</p>
      </div>
      <div>
        <label className="mb-1 block text-sm text-neutral-400">Auth Token</label>
        <input
          type="password"
          className="w-full rounded bg-neutral-800 px-3 py-2 text-sm text-white focus:outline-none focus:ring-1 focus:ring-blue-500"
          placeholder="Optional"
          value={token}
          onChange={(e) => setToken(e.target.value)}
        />
      </div>
      <button
        className="rounded bg-blue-600 px-4 py-2 text-sm hover:bg-blue-700"
        onClick={() => queryClient.invalidateQueries({ queryKey: ["health"] })}
      >
        Test Connection
      </button>
    </div>
  );
}
