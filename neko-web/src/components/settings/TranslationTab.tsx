/**
 * TranslationTab — language pair · routing defaults · glossary entries.
 */

import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { RegionType, RoutingStage } from "../../api/types";
import InkButton from "../shared/InkButton";
import { cn } from "../../util/cn";

const REGION_TYPES: RegionType[] = ["bubble", "caption", "sfx"];
const STAGES: RoutingStage[] = ["ocr", "translate", "inpaint"];

export default function TranslationTab() {
  const { data: cfg } = useQuery({ queryKey: ["config"], queryFn: api.getConfig });
  const { data: glossary = [] } = useQuery({ queryKey: ["glossary"], queryFn: api.getGlossary });

  return (
    <div className="max-w-[640px]">
      <FormBlock title="Language pair">
        <div className="grid items-end gap-3.5" style={{ gridTemplateColumns: "1fr auto 1fr" }}>
          <Field label="Source" value="Japanese (ja)" select />
          <span className="font-serif text-[22px] italic text-ink-3 self-center pb-1.5">→</span>
          <Field label="Target" value="English (en)" select />
        </div>
      </FormBlock>

      <FormBlock title="Routing defaults" hint="The pipeline runs every region of these types through each stage. Override per region on the canvas.">
        <div className="bg-page border border-ink-3/30 rounded-[2px]">
          <div className="grid px-3.5 py-2.5 border-b border-ink-3/15 label-section" style={{ gridTemplateColumns: "120px 1fr 1fr 1fr" }}>
            <span>stage</span>
            {REGION_TYPES.map((t) => <span key={t} className="text-center">{t}</span>)}
          </div>
          {STAGES.map((stage) => {
            const defaults = cfg?.routingDefaults?.[stage] ?? ["bubble", "caption"];
            return (
              <div key={stage} className="grid items-center py-2.5 px-3.5 border-b border-ink-3/[0.07] last:border-b-0" style={{ gridTemplateColumns: "120px 1fr 1fr 1fr" }}>
                <span className="font-serif text-[13px]">{stage}</span>
                {REGION_TYPES.map((t) => {
                  const on = defaults.includes(t);
                  return (
                    <span key={t} className="flex justify-center">
                      <span
                        className={cn(
                          "w-[18px] h-[18px] rounded-[2px] flex items-center justify-center font-serif-ja font-bold text-[11px]",
                          on ? "bg-ink text-page border-[1.5px] border-ink" : "border-[1.5px] border-ink-3/40 text-transparent",
                        )}
                      >
                        {on ? "✓" : ""}
                      </span>
                    </span>
                  );
                })}
              </div>
            );
          })}
        </div>
      </FormBlock>

      <FormBlock title="Glossary" hint="Force consistent translations for names, places, terms.">
        {glossary.map((g) => (
          <div key={g.id} className="grid gap-3.5 py-2.5 border-b border-ink-3/[0.07] items-center" style={{ gridTemplateColumns: "1fr 22px 1fr 1.5fr" }}>
            <span className="font-serif-ja text-[15px] text-ink">{g.term}</span>
            <span className="text-ink-3 font-serif italic text-center">→</span>
            <span className="font-serif text-[14px] text-ink">{g.gloss}</span>
            <span className="font-serif italic text-[11px] text-ink-3">{g.note}</span>
          </div>
        ))}
        <div className="mt-3">
          <InkButton variant="ghost" small>+ new entry</InkButton>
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

function Field({ label, value, select }: { label: string; value: string; select?: boolean }) {
  return (
    <div className="mb-3.5">
      <div className="font-serif italic text-ink-3 text-[12px] mb-1">{label}</div>
      <div className="flex items-center gap-2 bg-page border border-ink-3/30 rounded-[2px] px-3 py-2 text-ink text-[13px] font-serif">
        <span className="flex-1">{value}</span>
        {select && <span className="text-ink-3">›</span>}
      </div>
    </div>
  );
}
