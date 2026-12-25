import { useState, type FormEvent } from "react";
import { Bookmark, Check, Link2, Loader2 } from "lucide-react";
import type { PlaySummary } from "../types";

// Save the current setup under a name, and reopen recent saved plays.
// App does the real work (talking to the backend); this card just shows it.
export function SavedPlays({
  plays,
  currentId,
  saving,
  message,
  onSave,
  onOpen,
}: {
  plays: PlaySummary[] | null; // null while the list is loading
  currentId: string | null; // the play in the address bar, if any
  saving: boolean;
  message: { text: string; ok: boolean } | null;
  onSave: (name: string) => Promise<boolean>;
  onOpen: (id: string) => void;
}) {
  const [name, setName] = useState("");

  const submit = async (e: FormEvent) => {
    e.preventDefault(); // a form submit would otherwise reload the page
    if (await onSave(name)) setName("");
  };

  return (
    <section className="panel p-4">
      <div className="eyebrow mb-3">Saved plays</div>

      <form onSubmit={submit} className="flex gap-2">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Name this play"
          maxLength={80}
          aria-label="Play name"
          className="min-w-0 flex-1 rounded-lg border border-ink-600 bg-ink-950/60 px-3 py-1.5 text-[0.9rem] text-chalk placeholder:text-faint focus:border-volt focus:outline-none"
        />
        <button
          type="submit"
          disabled={saving || name.trim() === ""}
          className="btn-ghost disabled:cursor-not-allowed disabled:opacity-40"
        >
          {saving ? (
            <Loader2 className="h-[1em] w-[1em] animate-spin" />
          ) : (
            <Bookmark className="h-[1em] w-[1em]" />
          )}
          Save
        </button>
      </form>

      {message && (
        <p
          role="status"
          className={`mt-2 flex items-center gap-1.5 text-[0.8rem] ${message.ok ? "text-volt" : "text-coral"}`}
        >
          {message.ok && <Check className="h-[1em] w-[1em]" />}
          {message.text}
        </p>
      )}

      <ul className="mt-3 space-y-1">
        {plays === null ? (
          <li className="text-[0.8rem] text-faint">Loading…</li>
        ) : plays.length === 0 ? (
          <li className="text-[0.8rem] text-faint">
            No saved plays yet. Set one up, name it and save it to get a share link.
          </li>
        ) : (
          plays.map((p) => (
            <li key={p.id}>
              <button
                onClick={() => onOpen(p.id)}
                className={`flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left transition hover:bg-ink-800 ${
                  p.id === currentId ? "bg-ink-800 ring-1 ring-volt/50" : ""
                }`}
              >
                <Link2 className="h-[1em] w-[1em] shrink-0 text-faint" />
                <span className="min-w-0 flex-1 truncate text-[0.9rem]">{p.name}</span>
                <span className="shrink-0 text-[0.72rem] text-faint">
                  {new Date(p.created_at).toLocaleString(undefined, {
                    month: "short",
                    day: "numeric",
                    hour: "numeric",
                    minute: "2-digit",
                  })}
                </span>
              </button>
            </li>
          ))
        )}
      </ul>
    </section>
  );
}
