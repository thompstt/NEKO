// neko-web/src/components/settings/TranslationTab.tsx
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useToastStore } from "../../stores/toastStore";

interface KeySectionProps {
  label: string;
  isSet: boolean;
  onSave: (value: string) => Promise<void>;
  onClear: () => Promise<void>;
}

function KeySection({ label, isSet, onSave, onClear }: KeySectionProps) {
  const [input, setInput] = useState("");
  const [saving, setSaving] = useState(false);
  const [clearing, setClearing] = useState(false);

  async function handleSave() {
    if (!input) return;
    setSaving(true);
    try {
      await onSave(input);
      setInput("");
    } finally {
      setSaving(false);
    }
  }

  async function handleClear() {
    setClearing(true);
    try {
      await onClear();
    } finally {
      setClearing(false);
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <span className="text-sm font-medium text-white">{label}</span>
        {isSet ? (
          <span className="rounded px-2 py-0.5 text-xs bg-green-900 text-green-300">Set</span>
        ) : (
          <span className="rounded px-2 py-0.5 text-xs bg-neutral-700 text-neutral-400">Not set</span>
        )}
      </div>
      <div className="flex gap-2">
        <input
          type="password"
          className="flex-1 rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500 text-white placeholder-neutral-500"
          placeholder="Enter API key..."
          value={input}
          onChange={(e) => setInput(e.target.value)}
        />
        <button
          className="rounded bg-blue-600 px-3 py-1.5 text-xs hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40"
          disabled={!input || saving}
          onClick={handleSave}
        >
          Save
        </button>
        <button
          className="rounded bg-neutral-600 px-3 py-1.5 text-xs hover:bg-neutral-700 disabled:cursor-not-allowed disabled:opacity-40"
          disabled={!isSet || clearing}
          onClick={handleClear}
        >
          Clear
        </button>
      </div>
    </div>
  );
}

export default function TranslationTab() {
  const queryClient = useQueryClient();
  const toast = useToastStore((s) => s.show);

  const { data } = useQuery({
    queryKey: ["secrets"],
    queryFn: api.getSecrets,
  });

  async function handleSave(field: "deeplApiKey" | "googleApiKey", value: string) {
    try {
      await api.updateSecrets({ [field]: value });
      await queryClient.invalidateQueries({ queryKey: ["secrets"] });
      toast("API key saved", "success");
    } catch {
      toast("Failed to save API key", "error");
    }
  }

  async function handleClear(field: "deeplApiKey" | "googleApiKey") {
    try {
      await api.updateSecrets({ [field]: "" });
      await queryClient.invalidateQueries({ queryKey: ["secrets"] });
      toast("API key cleared", "success");
    } catch {
      toast("Failed to clear API key", "error");
    }
  }

  return (
    <div className="max-w-md space-y-6">
      <KeySection
        label="DeepL"
        isSet={data?.deeplApiKey ?? false}
        onSave={(value) => handleSave("deeplApiKey", value)}
        onClear={() => handleClear("deeplApiKey")}
      />
      <KeySection
        label="Google Translate"
        isSet={data?.googleApiKey ?? false}
        onSave={(value) => handleSave("googleApiKey", value)}
        onClear={() => handleClear("googleApiKey")}
      />
    </div>
  );
}
