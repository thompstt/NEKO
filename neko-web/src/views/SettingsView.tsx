/**
 * SettingsView — the route-level container. Picks which tab to render
 * based on the `:tab` URL param. Add new tabs by adding a NAV entry to
 * SettingsShell and a case here.
 */

import { useParams } from "react-router";
import SettingsShell from "../components/settings/SettingsShell";
import ServerTab from "../components/settings/ServerTab";
import ModelsTab from "../components/settings/ModelsTab";
import TranslationTab from "../components/settings/TranslationTab";

export default function SettingsView() {
  const { tab = "server" } = useParams<{ tab?: string }>();
  return (
    <>
      {tab === "server" && (
        <SettingsShell
          title="Server"
          description="The neko-server is the source of truth for sessions and pipeline state. Set the address and auth."
        >
          <ServerTab />
        </SettingsShell>
      )}
      {tab === "models" && (
        <SettingsShell
          title="Models"
          description="One provider runs per stage at a time. Swap freely — models load lazily on first use."
        >
          <ModelsTab />
        </SettingsShell>
      )}
      {tab === "translation" && (
        <SettingsShell
          title="Translation"
          description="Language pair, glossary, and which region types route to which stages by default. Per-region overrides live on the canvas."
        >
          <TranslationTab />
        </SettingsShell>
      )}
      {/* Add Routing / Export / Shortcuts tabs here when implemented. */}
    </>
  );
}
