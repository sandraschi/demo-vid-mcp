import { FileText, Send } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { type GenerateResult, OtherTarget, ResultBox } from "../components/GenerateParts";
import { OFFLINE_HINT, apiUrl } from "../lib/api";
import { clearPendingScript, pendingScript } from "../lib/navigate";

interface RepoCategory {
  name: string;
  repos: string[];
}

type PageLevel = "skip" | "show" | "detail";

interface RepoPage {
  name: string;
  path: string;
  purpose: string | null;
  level: PageLevel;
}

// Set on the Speech/Music settings pages, read here at request time so a
// change made without reloading Generate still takes effect immediately.
// What was never set there is left out, so the script's own value counts.
function readAudioSettings() {
  const music = localStorage.getItem("demo_vid_music_enabled");
  return {
    voice: localStorage.getItem("demo_vid_voice") || undefined,
    music_enabled: music === null ? undefined : music === "1",
    music_prompt: localStorage.getItem("demo_vid_music_prompt") || undefined,
  };
}

const OFFLINE: GenerateResult = {
  success: false,
  error: `The backend does not answer. ${OFFLINE_HINT}`,
};

export default function Generate() {
  const [categories, setCategories] = useState<RepoCategory[]>([]);
  const [selectedCat, setSelectedCat] = useState("");
  const [selectedRepo, setSelectedRepo] = useState("");
  const [reposMessage, setReposMessage] = useState("");
  const [otherName, setOtherName] = useState(() => pendingScript()?.repo || "");
  const [address, setAddress] = useState("");
  const [script, setScript] = useState(() => pendingScript()?.script || "");
  const repo = otherName.trim() || selectedRepo;
  const [busy, setBusy] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [result, setResult] = useState<GenerateResult | null>(null);
  const [pages, setPages] = useState<RepoPage[]>([]);
  const [pageLevels, setPageLevels] = useState<Record<string, PageLevel>>({});
  const [loadingPages, setLoadingPages] = useState(false);

  useEffect(() => {
    fetch(apiUrl("/api/repos"))
      .then((r) => r.json())
      .then((d) => {
        setCategories(d.categories || []);
        setReposMessage(d.message || "");
      })
      .catch(() => setReposMessage("The repos could not be loaded."));
    clearPendingScript();
  }, []);

  useEffect(() => {
    if (!selectedRepo) {
      setPages([]);
      setPageLevels({});
      return;
    }
    setLoadingPages(true);
    fetch(apiUrl(`/api/repos/${encodeURIComponent(selectedRepo)}/pages`))
      .then((r) => r.json())
      .then((d) => {
        const found: RepoPage[] = d.pages || [];
        setPages(found);
        setPageLevels(Object.fromEntries(found.map((p) => [p.name, p.level])));
      })
      .catch(() => {
        setPages([]);
        setPageLevels({});
      })
      .finally(() => setLoadingPages(false));
  }, [selectedRepo]);

  // Only send overrides that differ from the backend's own default - an
  // empty object means "just use the keyword heuristic", same as before
  // this checklist existed.
  const pageConfig = useMemo(() => {
    const overrides: Record<string, string> = {};
    for (const p of pages) {
      const level = pageLevels[p.name];
      if (level && level !== p.level) overrides[p.name] = level;
    }
    return overrides;
  }, [pages, pageLevels]);

  const currentRepos = categories.find((c) => c.name === selectedCat)?.repos || [];

  const handleDraft = useCallback(async () => {
    if (!repo) return;
    setDrafting(true);
    setResult(null);
    try {
      const r = await fetch(apiUrl("/api/script-draft"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repo, page_config: pageConfig }),
      });
      const d = await r.json();
      if (d.success && d.script) {
        setScript(JSON.stringify(d.script, null, 2));
      } else {
        setResult({ success: false, error: d.error || "No script could be drafted" });
      }
    } catch {
      setResult(OFFLINE);
    } finally {
      setDrafting(false);
    }
  }, [repo, pageConfig]);

  const [aspectRatio, setAspectRatio] = useState("");
  const [resolution, setResolution] = useState("");
  const [enqueueing, setEnqueueing] = useState(false);

  // Empty choices are left out: the backend then uses the script's own value.
  const requestBody = useCallback(
    () =>
      JSON.stringify({
        repo,
        base_url: address.trim() || undefined,
        aspect_ratio: aspectRatio || undefined,
        resolution: resolution || undefined,
        page_config: pageConfig,
        script_yaml: script.trim() || undefined,
        ...readAudioSettings(),
      }),
    [repo, address, aspectRatio, resolution, pageConfig, script],
  );

  const handleGenerate = useCallback(async () => {
    if (!repo) return;
    setBusy(true);
    setResult(null);
    try {
      const r = await fetch(apiUrl("/api/generate"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: requestBody(),
      });
      setResult(await r.json());
    } catch {
      setResult(OFFLINE);
    } finally {
      setBusy(false);
    }
  }, [repo, requestBody]);

  const handleEnqueue = useCallback(async () => {
    if (!repo) return;
    setEnqueueing(true);
    setResult(null);
    try {
      const r = await fetch(apiUrl("/api/queue"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: requestBody(),
      });
      const d = await r.json();
      setResult(
        d.success
          ? { success: true, message: `Added as ${d.job.id}. The Queue page shows its progress.` }
          : d,
      );
    } catch {
      setResult(OFFLINE);
    } finally {
      setEnqueueing(false);
    }
  }, [repo, requestBody]);

  return (
    <div className="p-6 max-w-3xl mx-auto">
      <h1 className="text-xl font-bold text-zinc-100 mb-6">Generate Video</h1>
      <div className="bg-zinc-900 rounded-lg p-4 border border-zinc-800 space-y-4">
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="block text-sm text-zinc-400 mb-1">Category</label>
            <select
              value={selectedCat}
              onChange={(e) => {
                setSelectedCat(e.target.value);
                setSelectedRepo("");
              }}
              data-testid="category-select"
              className="w-full bg-zinc-800 text-zinc-200 border border-zinc-700 rounded-md px-3 py-2 text-sm"
            >
              <option value="">Select category...</option>
              {categories.map((c) => (
                <option key={c.name} value={c.name}>
                  {c.name} ({c.repos.length})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-sm text-zinc-400 mb-1">Repo</label>
            <select
              value={selectedRepo}
              onChange={(e) => setSelectedRepo(e.target.value)}
              data-testid="repo-select"
              disabled={!selectedCat}
              className="w-full bg-zinc-800 text-zinc-200 border border-zinc-700 rounded-md px-3 py-2 text-sm disabled:opacity-50"
            >
              <option value="">{selectedCat ? "Select repo..." : "Pick a category first"}</option>
              {currentRepos.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </div>
        </div>

        {reposMessage && (
          <p data-testid="repos-message" className="text-sm text-amber-300">
            {reposMessage}
          </p>
        )}

        <OtherTarget
          name={otherName}
          address={address}
          onName={setOtherName}
          onAddress={setAddress}
        />

        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="block text-sm text-zinc-400 mb-1">Aspect Ratio</label>
            <select
              value={aspectRatio}
              onChange={(e) => setAspectRatio(e.target.value)}
              className="w-full bg-zinc-800 text-zinc-200 border border-zinc-700 rounded-md px-3 py-2 text-sm"
            >
              <option value="">As in the script, else 16:9</option>
              <option value="16:9">16:9 Landscape (Desktop Walkthrough)</option>
              <option value="9:16">9:16 Vertical (Mobile / Social Reel)</option>
            </select>
          </div>
          <div>
            <label className="block text-sm text-zinc-400 mb-1">Resolution</label>
            <select
              value={resolution}
              onChange={(e) => setResolution(e.target.value)}
              className="w-full bg-zinc-800 text-zinc-200 border border-zinc-700 rounded-md px-3 py-2 text-sm"
            >
              <option value="">As in the script, else 720p</option>
              <option value="720p">720p (Fast)</option>
              <option value="1080p">1080p (High Definition)</option>
            </select>
          </div>
        </div>

        {selectedRepo && (loadingPages || pages.length > 0) && (
          <div>
            <label className="block text-sm text-zinc-400 mb-1">Pages to include</label>
            {loadingPages ? (
              <p className="text-xs text-zinc-500">Loading pages...</p>
            ) : (
              <div className="border border-zinc-700 rounded-md divide-y divide-zinc-800">
                {pages.map((p) => (
                  <div key={p.name} className="flex items-center justify-between gap-3 px-3 py-2">
                    <div className="min-w-0">
                      <div className="text-sm text-zinc-200 truncate">{p.name}</div>
                      {p.purpose && (
                        <div className="text-xs text-zinc-500 truncate">{p.purpose}</div>
                      )}
                    </div>
                    <div className="flex shrink-0 rounded-md border border-zinc-700 overflow-hidden text-xs">
                      {(["skip", "show", "detail"] as PageLevel[]).map((lvl) => (
                        <button
                          key={lvl}
                          type="button"
                          onClick={() => setPageLevels((prev) => ({ ...prev, [p.name]: lvl }))}
                          className={`px-2.5 py-1 capitalize cursor-pointer ${
                            (pageLevels[p.name] ?? p.level) === lvl
                              ? "bg-amber-600 text-white"
                              : "bg-zinc-800 text-zinc-400 hover:text-white"
                          }`}
                        >
                          {lvl}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        <div>
          <div className="flex items-center justify-between mb-1">
            <label className="block text-sm text-zinc-400">Script YAML (optional)</label>
            <button
              type="button"
              onClick={handleDraft}
              disabled={!repo || drafting}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs text-zinc-400 hover:text-white hover:bg-zinc-800 disabled:opacity-50 cursor-pointer border border-zinc-700"
            >
              <FileText className="h-3.5 w-3.5" />
              {drafting ? "Drafting..." : "Draft script"}
            </button>
          </div>
          <textarea
            value={script}
            onChange={(e) => setScript(e.target.value)}
            rows={8}
            className="w-full bg-zinc-800 text-zinc-200 border border-zinc-700 rounded-md px-3 py-2 text-sm font-mono"
            placeholder="Click 'Draft script' or paste YAML manually"
          />
        </div>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={handleGenerate}
            disabled={busy || enqueueing || !repo}
            data-testid="generate-btn"
            className="flex items-center gap-2 px-4 py-2 bg-amber-600 text-white rounded-md text-sm font-medium hover:bg-amber-500 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
          >
            <Send className="h-4 w-4" />
            {busy ? "Generating..." : "Generate Now"}
          </button>
          <button
            type="button"
            onClick={handleEnqueue}
            disabled={busy || enqueueing || !repo}
            data-testid="enqueue-btn"
            className="flex items-center gap-2 px-4 py-2 bg-zinc-800 text-zinc-200 rounded-md text-sm font-medium hover:bg-zinc-700 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer border border-zinc-700"
          >
            {enqueueing ? "Enqueueing..." : "Add to Background Queue"}
          </button>
        </div>

        {busy && (
          <p className="text-sm text-zinc-400">
            Recording takes as long as the video itself, plus the voiceover and the final encoding.
          </p>
        )}
        {result && <ResultBox result={result} />}
      </div>
    </div>
  );
}
