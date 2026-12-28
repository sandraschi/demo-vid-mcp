/** Name and address of a webapp that is not one of the listed repos. */
export function OtherTarget({
  name,
  address,
  onName,
  onAddress,
}: {
  name: string;
  address: string;
  onName: (v: string) => void;
  onAddress: (v: string) => void;
}) {
  const input =
    "w-full bg-zinc-800 text-zinc-200 border border-zinc-700 rounded-md px-3 py-2 text-sm placeholder-zinc-500";
  return (
    <div className="grid grid-cols-2 gap-4">
      <label className="block text-sm text-zinc-400">
        Or a name for any other webapp
        <input
          value={name}
          onChange={(e) => onName(e.target.value)}
          data-testid="other-name"
          className={`${input} mt-1`}
          placeholder="my-app"
        />
      </label>
      <label className="block text-sm text-zinc-400">
        Its address
        <input
          value={address}
          onChange={(e) => onAddress(e.target.value)}
          data-testid="other-address"
          className={`${input} mt-1`}
          placeholder="http://127.0.0.1:3080"
        />
      </label>
    </div>
  );
}

export interface GenerateResult {
  success: boolean;
  message?: string;
  error?: string;
  suggestions?: string[];
  video_path?: string;
  stages?: { voiceover?: { success: boolean; error?: string } };
}

/** What came out of a generate or queue call, in words. */
export function ResultBox({ result }: { result: GenerateResult }) {
  const voice = result.stages?.voiceover;
  return (
    <div
      data-testid="generate-result"
      className={`rounded-md p-3 text-sm border ${
        result.success
          ? "bg-green-950/40 border-green-800/60 text-green-200"
          : "bg-red-950/40 border-red-800/60 text-red-200"
      }`}
    >
      <div>{result.success ? result.message : result.error || "Failed"}</div>
      {result.video_path && (
        <div className="mt-1 text-xs font-mono break-all">{result.video_path}</div>
      )}
      {result.success && voice && !voice.success && (
        <div className="mt-1 text-amber-300">The video has no voiceover: {voice.error}</div>
      )}
      {result.suggestions && result.suggestions.length > 0 && (
        <ul className="mt-2 list-disc pl-5 space-y-0.5 text-zinc-300">
          {result.suggestions.map((s) => (
            <li key={s}>{s}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
