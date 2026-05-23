/**
 * RoutingTab — editable defaults for which region types flow through each
 * routing stage.
 *
 * Per region type (bubble / caption / sfx), toggle whether it gets sent
 * through OCR, translate, and inpaint by default. Per-region overrides on
 * the canvas always win at runtime.
 *
 * Saves through PUT /config (ocr_region_types / translate_region_types /
 * inpaint_region_types), which the scheduler picks up live and persists to
 * neko-config.toml under a `[routing]` section.
 */

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { ConfigResponse } from "../../api/types";
import InkButton from "../shared/InkButton";
import { useToastStore } from "../../stores/toastStore";
import { cn } from "../../util/cn";

const REGION_TYPES = ["bubble", "caption", "sfx"] as const;
const STAGES = [
  { key: "ocr",       label: "OCR",       field: "ocrRegionTypes" },
  { key: "translate", label: "Translate", field: "translateRegionTypes" },
  { key: "inpaint",   label: "Inpaint",   field: "inpaintRegionTypes" },
] as const;

type StageKey = (typeof STAGES)[number]["key"];
type RegionType = (typeof REGION_TYPES)[number];

type Matrix = Record<StageKey, Set<RegionType>>;

function matrixFromConfig(cfg: ConfigResponse | undefined): Matrix {
  return {
    ocr:       new Set((cfg?.ocrRegionTypes ?? []) as RegionType[]),
    translate: new Set((cfg?.translateRegionTypes ?? []) as RegionType[]),
    inpaint:   new Set((cfg?.inpaintRegionTypes ?? []) as RegionType[]),
  };
}

function setsEqual(a: Set<RegionType>, b: Set<RegionType>): boolean {
  if (a.size !== b.size) return false;
  for (const v of a) if (!b.has(v)) return false;
  return true;
}

export default function RoutingTab() {
  const qc = useQueryClient();
  const toast = useToastStore((s) => s.show);
  const { data: cfg, isLoading, error } = useQuery({
    queryKey: ["config"],
    queryFn: api.getConfig,
  });

  const serverMatrix = useMemo(() => matrixFromConfig(cfg), [cfg]);
  const [local, setLocal] = useState<Matrix>(serverMatrix);

  // Re-seed when the server data arrives or changes (e.g., after save).
  useEffect(() => {
    setLocal(matrixFromConfig(cfg));
  }, [cfg]);

  const dirty =
    !setsEqual(local.ocr,       serverMatrix.ocr) ||
    !setsEqual(local.translate, serverMatrix.translate) ||
    !setsEqual(local.inpaint,   serverMatrix.inpaint);

  const save = useMutation({
    mutationFn: () =>
      api.patchConfig({
        ocrRegionTypes:       [...local.ocr],
        translateRegionTypes: [...local.translate],
        inpaintRegionTypes:   [...local.inpaint],
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["config"] });
      toast("Routing defaults saved", "info");
    },
    onError: (e) => toast(`Save failed: ${(e as Error).message}`, "error"),
  });

  const toggle = (stage: StageKey, type: RegionType) => {
    setLocal((m) => {
      const next = new Set(m[stage]);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return { ...m, [stage]: next };
    });
  };

  const reset = () => setLocal(matrixFromConfig(cfg));

  if (error) {
    return (
      <p className="font-serif italic text-[13px] text-hanko-dk">
        Couldn’t load config: {(error as Error).message}
      </p>
    );
  }
  if (isLoading || !cfg) {
    return <p className="font-serif italic text-[13px] text-ink-3">Loading…</p>;
  }

  return (
    <div className="max-w-[600px]">
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="text-left font-serif text-[12px] font-semibold text-ink-2 pb-2 border-b border-ink-3/30">
              region type
            </th>
            {STAGES.map((s) => (
              <th key={s.key} className="text-center font-serif text-[12px] font-semibold text-ink-2 pb-2 border-b border-ink-3/30 w-[100px]">
                {s.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {REGION_TYPES.map((rt) => (
            <tr key={rt}>
              <td className="font-serif italic text-[13px] text-ink py-2.5 border-b border-ink-3/[0.07]">
                {rt}
              </td>
              {STAGES.map((s) => {
                const on = local[s.key].has(rt);
                return (
                  <td key={s.key} className="text-center py-2.5 border-b border-ink-3/[0.07]">
                    <button
                      type="button"
                      onClick={() => toggle(s.key, rt)}
                      aria-pressed={on}
                      aria-label={`${on ? "Disable" : "Enable"} ${s.label} for ${rt}`}
                      className={cn(
                        "w-[22px] h-[22px] rounded-[3px] flex items-center justify-center cursor-pointer transition-colors mx-auto",
                        on
                          ? "bg-ink text-page border-[1.5px] border-ink hover:bg-ink-2"
                          : "border-[1.5px] border-ink-3/40 text-transparent hover:border-ink-3 hover:bg-cream",
                      )}
                    >
                      <span className="font-serif font-bold text-[12px] leading-none">
                        {on ? "✓" : ""}
                      </span>
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>

      <div className="flex items-center gap-2.5 mt-5">
        <InkButton
          variant="primary"
          onClick={() => save.mutate()}
          disabled={!dirty || save.isPending}
        >
          {save.isPending ? "Saving…" : "Save"}
        </InkButton>
        <InkButton variant="ghost" onClick={reset} disabled={!dirty || save.isPending}>
          Reset
        </InkButton>
        <span className="ml-auto font-serif italic text-[11px] text-ink-3">
          {dirty ? "unsaved changes" : "in sync with server"}
        </span>
      </div>

      <p className="font-serif italic text-[12px] text-ink-3 mt-6 leading-relaxed">
        These are pipeline defaults. Per-region overrides set on the canvas
        always win at runtime. Saved changes write to
        <span className="font-mono not-italic text-[11px] px-1.5 py-0.5 bg-cream border border-ink-3/30 rounded-[2px] mx-1">
          neko-config.toml
        </span>
        under <code className="not-italic">[routing]</code>.
      </p>
    </div>
  );
}
