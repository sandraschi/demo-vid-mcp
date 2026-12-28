import { FileText, Video } from "lucide-react";
import { useEffect, useState } from "react";
import { apiUrl } from "../lib/api";
import { openScript } from "../lib/navigate";

interface Script {
  repo: string;
  source: "video" | "repo";
  title: string;
  steps: number;
  script: string;
}

export default function Scripts() {
  const [scripts, setScripts] = useState<Script[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    fetch(apiUrl("/api/scripts"))
      .then((r) => r.json())
      .then((d) => setScripts(d.scripts || []))
      .catch(() => setFailed(true));
  }, []);

  return (
    <div className="p-6 max-w-3xl mx-auto">
      <div className="flex items-center gap-3 mb-2">
        <FileText className="h-7 w-7 text-amber-400" />
        <h1 className="text-xl font-bold text-zinc-100">Narration Scripts</h1>
      </div>
      <p className="text-sm text-zinc-400 mb-6">
        Every recorded video keeps the script it was made from. A repo can also bring its own, in{" "}
        <code className="text-zinc-300">docs/demo-vid/narration.yaml</code>.
      </p>
      {failed && <p className="text-sm text-red-300">The scripts could not be loaded.</p>}
      {!failed && !scripts && <p className="text-sm text-zinc-500">Loading scripts...</p>}
      {scripts?.length === 0 && (
        <p data-testid="no-scripts" className="text-sm text-zinc-400">
          No scripts yet. Draft one on the Generate page.
        </p>
      )}
      {scripts && scripts.length > 0 && (
        <div className="bg-zinc-900 rounded-lg border border-zinc-800 overflow-hidden">
          {scripts.map((s) => {
            const key = `${s.source}-${s.repo}`;
            return (
              <div key={key} className="border-b border-zinc-800 last:border-0">
                <div className="flex items-center gap-3 px-4 py-3">
                  <button
                    type="button"
                    onClick={() => setOpen(open === key ? null : key)}
                    className="min-w-0 flex-1 text-left cursor-pointer"
                    aria-expanded={open === key}
                  >
                    <div className="text-sm text-zinc-200 truncate">{s.repo}</div>
                    <div className="text-xs text-zinc-400 truncate">
                      {s.title} - {s.steps} steps
                    </div>
                  </button>
                  <span className="text-xs px-2 py-0.5 rounded-full bg-zinc-800 text-zinc-300">
                    {s.source === "video" ? "From the video" : "From the repo"}
                  </span>
                  <button
                    type="button"
                    onClick={() => openScript(s.repo, s.script)}
                    className="flex items-center gap-1.5 px-2 py-1 rounded text-xs text-amber-400 hover:text-amber-300 hover:bg-zinc-800 border border-zinc-700 cursor-pointer"
                  >
                    <Video className="h-3 w-3" /> Use
                  </button>
                </div>
                {open === key && (
                  <pre className="bg-zinc-950 p-3 text-xs text-zinc-300 overflow-auto max-h-80">
                    {s.script}
                  </pre>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
