import { useEffect, useState } from "react";
import { api, type User } from "../lib/api";
import { ClaudeDashboardPage } from "./ClaudeDashboardPage";
import { Header } from "../components/Header";
import { JarvisPage } from "./JarvisPage";
import { MeetingsPage } from "./MeetingsPage";

type Tab = "meetings" | "jarvis" | "claude";
const TABS: { id: Tab; label: string }[] = [{ id: "meetings", label: "Meetings" }, { id: "jarvis", label: "Jarvis" }, { id: "claude", label: "Claude" }];

/** One window, two apps: the Meetings Agent and Jarvis. Both stay mounted, so switching never loses what you were doing. */
export function MainPage({ user, onLogout }: { user: User; onLogout: () => void }) {
  const [tab, setTab] = useState<Tab>(() => (window.location.hash === "#/jarvis" ? "jarvis" : window.location.hash === "#/claude" ? "claude" : "meetings"));
  const choose = (t: Tab) => {
    setTab(t);
    window.history.replaceState(null, "", t === "jarvis" ? "#/jarvis" : t === "claude" ? "#/claude" : "#/");
  };
  // The Claude tab (accounts, tokens, models, who answers Jarvis) is for admins only (ADMIN_EMAILS on the server).
  const [isAdmin, setIsAdmin] = useState(false);
  const [adminKnown, setAdminKnown] = useState(false);
  useEffect(() => { api.claudeMe().then((r) => setIsAdmin(r.isAdmin)).catch(() => setIsAdmin(false)).finally(() => setAdminKnown(true)); }, []);
  useEffect(() => { if (adminKnown && !isAdmin && tab === "claude") choose("meetings"); }, [adminKnown, isAdmin, tab]);
  // Jarvis is mounted the first time it is opened, then kept.
  const [jarvisOpened, setJarvisOpened] = useState(tab === "jarvis");
  const open = (t: Tab) => { if (t === "jarvis") setJarvisOpened(true); choose(t); };

  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <Header user={user} onLogout={onLogout} />
      <nav className="flex shrink-0 gap-1 border-b border-slate-800 bg-white px-4" role="tablist" aria-label="Apps">
        {TABS.filter((t) => t.id !== "claude" || isAdmin).map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => open(t.id)}
            className={`px-4 py-2 text-sm font-semibold ${tab === t.id ? "border-b-2 border-sky-600 text-sky-600" : "text-slate-400 hover:text-slate-200"}`}
          >
            {t.label}
          </button>
        ))}
      </nav>
      <main className={`min-h-0 min-w-0 flex-1 overflow-hidden ${tab === "meetings" ? "" : "hidden"}`}><MeetingsPage /></main>
      {isAdmin && tab === "claude" && <main className="min-h-0 min-w-0 flex-1 overflow-hidden"><ClaudeDashboardPage /></main>}
      {jarvisOpened && <main className={`min-h-0 min-w-0 flex-1 overflow-hidden ${tab === "jarvis" ? "" : "hidden"}`}><JarvisPage /></main>}
    </div>
  );
}
