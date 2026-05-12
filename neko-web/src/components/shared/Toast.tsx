// neko-web/src/components/shared/Toast.tsx
import { useToastStore } from "../../stores/toastStore";

const COLORS = {
  error: "bg-red-900 border-red-700",
  success: "bg-green-900 border-green-700",
  info: "bg-neutral-800 border-neutral-600",
};

export default function Toast() {
  const toasts = useToastStore((s) => s.toasts);
  const dismiss = useToastStore((s) => s.dismiss);

  if (toasts.length === 0) return null;

  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2">
      {toasts.map((t) => (
        <div
          key={t.id}
          className={`rounded border px-4 py-2 text-sm text-white shadow-lg ${COLORS[t.type]}`}
          onClick={() => dismiss(t.id)}
        >
          {t.message}
        </div>
      ))}
    </div>
  );
}
