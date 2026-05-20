/**
 * EmptyState — "An empty desk." Shown when the library has no series yet.
 * Three editorial onboarding steps with kanji numerals, plus CTAs.
 */

import DeskHeader from "./shared/DeskHeader";
import InkButton from "./shared/InkButton";

interface Props {
  onCreateSeries: () => void;
}

export default function EmptyState({ onCreateSeries }: Props) {
  return (
    <div className="bg-desk h-full flex flex-col font-sans text-ink">
      <DeskHeader section="Library" />
      <main className="flex-1 flex items-center justify-center px-10">
        <div className="w-[640px] text-center relative">
          {/* kindly hanko top-right */}
          <div className="absolute -top-2.5 right-6 opacity-60">
            <div
              className="font-serif-ja text-[22px] font-bold"
              style={{
                transform: "rotate(8deg)",
                border: "2.5px solid rgba(200,51,43,0.4)",
                color: "rgba(200,51,43,0.67)",
                borderRadius: 4,
                padding: "10px 14px",
              }}
            >始</div>
          </div>

          <h1 className="font-serif text-[38px] font-semibold m-0">An empty desk.</h1>
          <p className="font-serif italic text-ink-2 text-[16px] mt-3 mb-7 max-w-[480px] mx-auto leading-[1.55]">
            A new translation begins with a single page. Upload a manga page,
            add it to a series, and the pipeline does the rest.
          </p>

          <div className="grid grid-cols-3 gap-4.5 mt-8 mb-9">
            <Step kanji="一" title="Create a series" hint="Vinland Saga, Berserk, anything" />
            <Step kanji="二" title="Upload pages"     hint="Drag PNG or JPEG into a chapter" />
            <Step kanji="三" title="Run the pipeline" hint="detect · ocr · translate · inpaint · render" />
          </div>

          <div className="flex gap-2.5 justify-center mt-2">
            <InkButton variant="primary" onClick={onCreateSeries} className="px-5.5 py-3 text-[14px]">
              + start your first series
            </InkButton>
            <InkButton variant="ghost" className="px-5.5 py-3 text-[14px]">read the docs ↗</InkButton>
          </div>

          <div className="mt-12 pt-5.5 font-serif italic text-[12px] text-ink-3" style={{ borderTop: "1px dashed rgba(138,122,102,0.33)" }}>
            <span className="inline-flex items-center gap-2">
              <span className="w-1.5 h-1.5 rounded-full bg-status-ok" />
              connected to neko-server · 5 stage providers loaded
            </span>
          </div>
        </div>
      </main>
    </div>
  );
}

function Step({ kanji, title, hint }: { kanji: string; title: string; hint: string }) {
  return (
    <div className="bg-cream rounded-[2px] px-4.5 pt-4.5 pb-5.5 border border-ink-3/15 relative">
      <div className="absolute -top-3 left-4.5 bg-paper text-hanko font-serif-ja font-bold text-[16px] px-2">
        {kanji}
      </div>
      <div className="font-serif text-[14px] font-semibold mb-1.5 mt-1.5">{title}</div>
      <div className="font-serif italic text-[11px] text-ink-3 leading-[1.5]">{hint}</div>
    </div>
  );
}
