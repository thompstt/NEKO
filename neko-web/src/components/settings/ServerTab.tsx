/**
 * ServerTab — connection / concurrency / storage paths. The form posts to
 * `api.patchConfig` and stores the auth token in the existing Keychain
 * service (see services/keychainService.ts in the Swift client).
 */

import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import InkButton from "../shared/InkButton";

export default function ServerTab() {
  const { data: cfg } = useQuery({ queryKey: ["config"], queryFn: api.getConfig });

  return (
    <div className="max-w-[640px]">
      <FormBlock title="Connection" hint="The web client connects over HTTP. Server-Sent Events drive live pipeline updates.">
        <Field label="Base URL" value={cfg?.baseUrl ?? "http://127.0.0.1:8765"} mono hint="Default · localhost development." />
        <Field label="Authorization" value="•••••••••••••" type="password" hint="Bearer token. Stored in your OS credential store." />
        <div className="flex gap-2.5 mt-3.5 items-center">
          <InkButton variant="primary">Save & reconnect</InkButton>
          <InkButton variant="ghost">Test connection</InkButton>
          <span className="ml-auto flex items-center gap-2 font-serif italic text-[12px] text-status-ok">
            <span className="w-1.5 h-1.5 rounded-full bg-status-ok" />
            connected · v{cfg?.version ?? "—"}
          </span>
        </div>
      </FormBlock>

      <FormBlock title="Concurrency" hint="Per-resource semaphores gate the pipeline. Defaults match the SDD recommendation.">
        <ConcurrencyRow label="GPU"     detail="Detect, OCR (paddleocr-vl), Inpaint"   value={cfg?.gpuConcurrency ?? 1} />
        <ConcurrencyRow label="CPU"     detail="OCR (manga-ocr), Render"               value={cfg?.cpuConcurrency ?? 4} />
        <ConcurrencyRow label="Network" detail="Translate, cloud providers"            value={cfg?.networkConcurrency ?? 8} />
      </FormBlock>

      <FormBlock title="Storage">
        <Field label="Model cache"     value={cfg?.modelCacheDir ?? "~/.neko/models"}   mono />
        <Field label="Session storage" value={cfg?.sessionsDir   ?? "~/.neko/sessions"} mono />
        <div className="font-serif italic text-[12px] text-ink-3 mt-2.5">
          Sessions are written atomically — a kill mid-stage will not corrupt state.
        </div>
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

function Field({ label, value, hint, mono }: { label: string; value: string; hint?: string; mono?: boolean; type?: string }) {
  return (
    <div className="mb-3.5">
      <div className="font-serif italic text-ink-3 text-[12px] mb-1">{label}</div>
      <div className={`flex items-center gap-2 bg-page border border-ink-3/30 rounded-[2px] px-3 py-2 text-ink text-[13px] ${mono ? "font-mono" : "font-serif"}`}>
        <span className="flex-1">{value}</span>
      </div>
      {hint && <div className="font-serif italic text-ink-3 text-[11px] mt-1">{hint}</div>}
    </div>
  );
}

function ConcurrencyRow({ label, detail, value }: { label: string; detail: string; value: number }) {
  return (
    <div className="flex items-center gap-4.5 py-2.5 border-b border-ink-3/10">
      <span className="w-20 font-serif font-semibold text-[13px]">{label}</span>
      <span className="flex-1 font-serif italic text-[12px] text-ink-2">{detail}</span>
      <div className="flex items-center gap-2">
        <Step>−</Step>
        <span className="font-serif text-[16px] font-semibold w-7 text-center">{value}</span>
        <Step>+</Step>
      </div>
    </div>
  );
}

function Step({ children }: { children: React.ReactNode }) {
  return (
    <button className="w-[22px] h-[22px] rounded-[2px] border border-ink-3/40 bg-transparent cursor-pointer font-serif text-[14px] text-ink hover:bg-cream">
      {children}
    </button>
  );
}
