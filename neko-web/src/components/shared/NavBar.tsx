// neko-web/src/components/shared/NavBar.tsx
import { Link, useLocation } from "react-router";
import ConnectionStatus from "./ConnectionStatus";

const NAV_ITEMS = [
  { path: "/", label: "Library" },
  { path: "/settings", label: "Settings" },
];

export default function NavBar() {
  const location = useLocation();

  return (
    <nav className="flex items-center gap-6 border-b border-neutral-700 bg-neutral-900 px-6 py-3">
      <span className="text-lg font-bold tracking-wide text-white">NEKO</span>
      {NAV_ITEMS.map((item) => (
        <Link
          key={item.path}
          to={item.path}
          className={`text-sm ${
            location.pathname === item.path
              ? "text-white"
              : "text-neutral-400 hover:text-neutral-200"
          }`}
        >
          {item.label}
        </Link>
      ))}
      <div className="ml-auto">
        <ConnectionStatus />
      </div>
    </nav>
  );
}
