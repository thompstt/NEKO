/**
 * ServerTab — connection, concurrency, and storage paths.
 *
 * Base URL and bearer token are persisted in localStorage (`serverUrl` /
 * `authToken`), the same keys the API client reads on every request. Save
 * writes them back and invalidates `["health"]` + `["config"]` so the rest of
 * the app re-fetches against the new origin. Concurrency and storage paths
 * are read-only here — the server only round-trips `active_providers` on
 * PUT /config today, so edits have to happen in neko-config.toml.
 */

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import InkButton from "../shared/InkButton";
import { useToastStore } from "../../stores/toastStore";
import { cn } from "../../util/cn";

const PLACEHOLDER_URL = "http://localhost:8080";

export default function ServerTab() {
  const qc = useQueryClient();
  const toast = useToastStore((s) => s.show);

  const [url, setUrl] = useState(() => localStorage.getItem("serverUrl") ?? "");
  const [token, setToken] = useState(() => localStorage.getItem("authToken") ?? "");
  const [showToken, setShowToken] = useState(false);
  const [testing, setTesting] = useState(false);

  const initialUrl = localStorage.getItem("serverUrl") ?? "";
  const initialToken = localStorage.getItem("authToken") ?? "";
  const dirty = url !== initialUrl || token !== initialToken;

  const health = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 30_000,
    retry: false,
  });
  const { data: cfg } = useQuery({ queryKey: ["config"], queryFn: api.getConfig, retry: false });

  // Pull live health back into the form if it ever changes (e.g. another tab).
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === "serverUrl") setUrl(e.newValue ?? "");
      if (e.key === "authToken") setToken(e.newValue ?? "");
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const save = () => {
    const trimmed = url.trim().replace(/\/+$/, "");
    if (trimmed) localStorage.setItem("serverUrl", trimmed);
    else localStorage.removeItem("serverUrl");
    if (token) localStorage.setItem("authToken", token);
    else localStorage.removeItem("authToken");
    setUrl(trimmed);
    toast("Server settings saved", "info");
    qc.invalidateQueries({ queryKey: ["health"] });
    qc.invalidateQueries({ queryKey: ["config"] });
    qc.invalidateQueries({ queryKey: ["providers"] });
  };

  const test = async () => {
    setTesting(true);
    try {
      // Mirror the API client: empty URL → relative fetch (Vite dev proxy
      // routes /api → backend). Absolute URL → fetch that origin directly.
      const trimmed = url.trim().replace(/\/+$/, "");
      const target = trimmed ? `${trimmed}/api/health` : "/api/health";
      const res = await fetch(target, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const body = await res.json();
      toast(`Connected · v${body.version ?? "?"}`, "info");
    } catch (e) {
      toast(`Connection failed: ${(e as Error).message}`, "error");
    } finally {
      setTesting(false);
    }
  };

  const connected = !health.isError && health.data;

  return (
    <div className="max-w-[640px]">
      <FormBlock title="Connection" hint="The web client connects over HTTP. Server-Sent Events drive live pipeline updates.">
        <TextField
          label="Base URL"
          value={url}
          onChange={setUrl}
          placeholder={PLACEHOLDER_URL}
          mono
          hint="Default · localhost development."
        />
        <TextField
          label="Authorization"
          value={token}
          onChange={setToken}
          type={showToken ? "text" : "password"}
          placeholder="Bearer token"
          mono
          hint="Stored locally in this browser."
          rightSlot={
            <button
              type="button"
              onClick={() => setShowToken((v) => !v)}
              className="font-serif italic text-[11px] text-ink-3 hover:text-ink no-underline cursor-pointer"
            >
              {showToken ? "hide" : "show"}
            </button>
          }
        />
        <div className="flex gap-2.5 mt-3.5 items-center">
          <InkButton variant="primary" onClick={save} disabled={!dirty}>
            Save & reconnect
          </InkButton>
          <InkButton variant="ghost" onClick={test} disabled={testing}>
            {testing ? "Testing…" : "Test connection"}
          </InkButton>
          <span
            className={cn(
              "ml-auto flex items-center gap-2 font-serif italic text-[12px]",
              connected ? "text-status-ok" : "text-ink-3",
            )}
          >
            <span
              className={cn(
                "w-1.5 h-1.5 rounded-full",
                connected ? "bg-status-ok" : "bg-ink-3",
              )}
            />
            {connected
              ? `connected · v${health.data?.version ?? "—"}`
              : health.isLoading
                ? "checking…"
                : "disconnected"}
          </span>
        </div>
      </FormBlock>

      <FormBlock
        title="Concurrency"
        hint="Per-resource semaphores gate the pipeline. Edit these in neko-config.toml — the server doesn't round-trip them on PUT /config yet."
      >
        <ConcurrencyRow label="GPU"     detail="Detect, OCR (paddleocr-vl), Inpaint" value={cfg?.gpuConcurrency ?? 1} />
        <ConcurrencyRow label="CPU"     detail="OCR (manga-ocr), Render"              value={cfg?.cpuConcurrency ?? 4} />
        <ConcurrencyRow label="Network" detail="Translate, cloud providers"           value={cfg?.networkConcurrency ?? 8} />
      </FormBlock>

      <FormBlock title="Storage" hint="Paths come from neko-config.toml. Sessions are written atomically — a kill mid-stage will not corrupt state.">
        <ReadOnlyField label="Model cache"     value={cfg?.modelCacheDir ?? "~/.neko/models"} />
        <ReadOnlyField label="Session storage" value={cfg?.sessionsDir   ?? "~/.neko/sessions"} />
      </FormBlock>
    </div>
  );
}

function FormBlock({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="mb-7 pb-5 border-b border-ink-3/15">
      <h2 className="font-serif text-[17px] font-semibold mt-0 mb-1">{title}</h2>
      {hint && <p className="font-serif italic text-ink-3 text-[12px] mb-4 max-w-[540px]">{hint}</p>}
      {children}
    </section>
  );
}

function TextField({
  label, value, onChange, type = "text", placeholder, hint, mono, rightSlot,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  type?: string;
  placeholder?: string;
  hint?: string;
  mono?: boolean;
  rightSlot?: React.ReactNode;
}) {
  return (
    <div className="mb-3.5">
      <div className="font-serif italic text-ink-3 text-[12px] mb-1">{label}</div>
      <div
        className={cn(
          "flex items-center gap-2 bg-page border border-ink-3/30 rounded-[2px] px-3 py-2 text-ink text-[13px]",
          mono ? "font-mono" : "font-serif",
          "focus-within:border-ink-3",
        )}
      >
        <input
          type={type}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className={cn(
            "flex-1 bg-transparent outline-none text-ink",
            mono ? "font-mono" : "font-serif",
          )}
        />
        {rightSlot}
      </div>
      {hint && <div className="font-serif italic text-ink-3 text-[11px] mt-1">{hint}</div>}
    </div>
  );
}

function ReadOnlyField({ label, value }: { label: string; value: string }) {
  return (
    <div className="mb-3.5">
      <div className="font-serif italic text-ink-3 text-[12px] mb-1">{label}</div>
      <div className="flex items-center gap-2 bg-page border border-ink-3/30 rounded-[2px] px-3 py-2 text-ink text-[13px] font-mono opacity-80">
        <span className="flex-1">{value}</span>
      </div>
    </div>
  );
}

function ConcurrencyRow({ label, detail, value }: { label: string; detail: string; value: number }) {
  return (
    <div className="flex items-center gap-4.5 py-2.5 border-b border-ink-3/10">
      <span className="w-20 font-serif font-semibold text-[13px]">{label}</span>
      <span className="flex-1 font-serif italic text-[12px] text-ink-2">{detail}</span>
      <span className="font-serif text-[16px] font-semibold w-7 text-center text-ink-2">{value}</span>
    </div>
  );
}
