// neko-web/src/views/SettingsView.tsx
import { useState } from "react";
import ServerTab from "../components/settings/ServerTab";
import ModelsTab from "../components/settings/ModelsTab";
import TranslationTab from "../components/settings/TranslationTab";

const TABS = ["Server", "Models", "Translation"] as const;

export default function SettingsView() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Server");

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mb-6 flex gap-4 border-b border-neutral-700">
        {TABS.map((t) => (
          <button
            key={t}
            className={`pb-2 text-sm ${
              tab === t
                ? "border-b-2 border-blue-500 text-white"
                : "text-neutral-400 hover:text-neutral-200"
            }`}
            onClick={() => setTab(t)}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "Server" && <ServerTab />}
      {tab === "Models" && <ModelsTab />}
      {tab === "Translation" && <TranslationTab />}
    </div>
  );
}
