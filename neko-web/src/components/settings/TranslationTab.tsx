/**
 * TranslationTab — translation provider, language pair, and a glossary
 * placeholder. Routing defaults live on their own tab now. Language pair is
 * read-only until the pipeline grows additional source/target languages.
 */

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { ProviderInfo } from "../../api/types";
import InkButton from "../shared/InkButton";
import { cn } from "../../util/cn";
import { useToastStore } from "../../stores/toastStore";

export default function TranslationTab() {
  const qc = useQueryClient();
  const toast = useToastStore((s) => s.show);
  const { data: cfg } = useQuery({ queryKey: ["config"], queryFn: api.getConfig });
  const { data: providers = [] } = useQuery({ queryKey: ["providers"], queryFn: api.listProviders });

  const translateProviders = providers.filter(
    (p) => p.stage === "translate" && p.role === "primary",
  );
  const activeTranslate = cfg?.activeProviders?.translate ?? null;

  const activate = useMutation({
    mutationFn: (p: ProviderInfo) => api.updateConfig({ translate: p.name }),
    onSuccess: (_data, p) => {
      qc.invalidateQueries({ queryKey: ["config"] });
      qc.invalidateQueries({ queryKey: ["providers"] });
      toast(`Activated ${p.name}`, "info");
    },
    onError: (e) => toast(`Activate failed: ${(e as Error).message}`, "error"),
  });
  const activatingName = activate.isPending ? activate.variables?.name : null;

  return (
    <div className="max-w-[640px]">
      <FormBlock title="Translation provider" hint="The translation API the pipeline uses. Cloud APIs activate immediately — no model download.">
        <div className="bg-page border border-ink-3/30 rounded-[2px]">
          {translateProviders.length === 0 && (
            <p className="font-serif italic text-[12px] text-ink-3 px-3.5 py-3 m-0">
              No translation providers registered.
            </p>
          )}
          {translateProviders.map((p, i) => {
            const isActive = p.name === activeTranslate;
            const isActivating = activatingName === p.name;
            return (
              <div
                key={p.name}
                className={cn(
                  "grid items-center gap-4 px-3.5 py-3",
                  i > 0 && "border-t border-ink-3/[0.07]",
                )}
                style={{ gridTemplateColumns: "auto 1fr auto" }}
              >
                <span
                  className={cn(
                    "w-3.5 h-3.5 rounded-full border-[1.5px]",
                    isActive ? "bg-ink border-ink" : "border-ink-3/40",
                  )}
                  aria-hidden
                />
                <div>
                  <div className="font-serif text-[14px] font-medium">{p.name}</div>
                  <div className="font-serif italic text-[11px] text-ink-3 mt-0.5">
                    {isActive ? "active" : "inactive"}
                  </div>
                </div>
                {isActive ? (
                  <span className="font-serif italic text-[11px] text-ink-3">active</span>
                ) : (
                  <InkButton
                    variant="ghost"
                    small
                    disabled={isActivating}
                    onClick={() => activate.mutate(p)}
                  >
                    {isActivating ? "activating…" : "activate"}
                  </InkButton>
                )}
              </div>
            );
          })}
        </div>
      </FormBlock>

      <FormBlock title="Language pair" hint="Currently fixed to Japanese → English. Multi-language support is on the roadmap.">
        <div className="grid items-end gap-3.5" style={{ gridTemplateColumns: "1fr auto 1fr" }}>
          <Field label="Source" value="Japanese (ja)" />
          <span className="font-serif text-[22px] italic text-ink-3 self-center pb-1.5">→</span>
          <Field label="Target" value="English (en)" />
        </div>
      </FormBlock>

      <FormBlock title="Glossary" hint="Force consistent translations for names, places, terms.">
        <div className="bg-page border border-ink-3/30 rounded-[2px] px-4 py-5 text-center">
          <p className="font-serif italic text-[13px] text-ink-2 m-0 mb-1">
            Glossary editor is coming soon.
          </p>
          <p className="font-serif italic text-[11px] text-ink-3 m-0">
            Term overrides will let you pin names, honorifics, and recurring terms across a series.
          </p>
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

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="mb-3.5">
      <div className="font-serif italic text-ink-3 text-[12px] mb-1">{label}</div>
      <div className="flex items-center gap-2 bg-page border border-ink-3/30 rounded-[2px] px-3 py-2 text-ink text-[13px] font-serif opacity-80">
        <span className="flex-1">{value}</span>
      </div>
    </div>
  );
}
