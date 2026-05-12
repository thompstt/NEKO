// neko-web/src/App.tsx
import { Routes, Route } from "react-router";
import NavBar from "./components/shared/NavBar";
import Toast from "./components/shared/Toast";
import LibraryView from "./views/LibraryView";
import WorkspaceView from "./views/WorkspaceView";
import SettingsView from "./views/SettingsView";

export default function App() {
  return (
    <div className="flex h-screen flex-col bg-neutral-950 text-white">
      <NavBar />
      <main className="flex-1 overflow-hidden">
        <Routes>
          <Route path="/" element={<LibraryView />} />
          <Route path="/workspace/:pageId" element={<WorkspaceView />} />
          <Route path="/settings" element={<SettingsView />} />
        </Routes>
      </main>
      <Toast />
    </div>
  );
}
