import { useEffect, useState } from "react";

/**
 * The full Jarvis dashboard, shown unchanged inside the Meetings Agent window. Jarvis is a separate app with its own owner key and
 * database; this page only shows it (/jarvis-ui/) and tells you when its service is not reachable.
 */
type Health = { ok: boolean; db?: boolean; ai?: boolean } | "down" | null;

export function JarvisPage() {
  const [health, setHealth] = useState<Health>(null);

  useEffect(() => {
    let alive = true;
    const check = () =>
      fetch("/api/jarvis/health")
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
        .then((d) => alive && setHealth({ ok: true, db: d.database ?? d.db, ai: d.ai ?? d.extraction }))
        .catch(() => alive && setHealth("down"));
    check();
    const t = setInterval(check, 20_000);
    return () => { alive = false; clearInterval(t); };
  }, []);

  return (
    <div className="flex h-full min-h-0 flex-col bg-white">
      {health === "down" && (
        <div role="alert" className="shrink-0 border-b border-[#f1bbbc] bg-[#fde7e9] px-4 py-2 text-sm text-[#a4262c]">
          Jarvis is not running or cannot be reached. Start the Jarvis service (see the README) and this page will come alive.
        </div>
      )}
      {typeof health === "object" && health && health.db === false && (
        <div role="status" className="shrink-0 border-b border-[#ffe8a3] bg-[#fff4ce] px-4 py-2 text-sm text-[#7a5200]">
          Jarvis is running but has no database yet. Set DATABASE_URL and JM_OWNER_KEY in the .env and restart.
        </div>
      )}
      <iframe title="Jarvis" src="/jarvis-ui/" className="min-h-0 w-full flex-1 border-0" />
    </div>
  );
}
