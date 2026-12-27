import { useEffect, useState, type ReactNode } from "react";
import { FieldCanvas, COLORS } from "./components/FieldCanvas";
import { PlayerInspector } from "./components/PlayerInspector";
import { ResultPanel } from "./components/ResultPanel";
import { SavedPlays } from "./components/SavedPlays";
import { defaultPlayers } from "./presets";
import type { Force, Player, PlaySummary, SavedPlay, Scheme, SimulateResponse, Wind } from "./types";
import { FIELD_LENGTH, FIELD_WIDTH } from "./types";
import { listPlays, loadPlay, savePlay, simulate } from "./api";
import { Play, RotateCcw, Bot, MousePointerClick, Loader2 } from "lucide-react";

export default function App() {
  const [players, setPlayers] = useState<Player[]>(defaultPlayers());
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<"user" | "ai">("ai");
  const [scheme, setScheme] = useState<Scheme>("man");
  const [targetId, setTargetId] = useState<string | null>(null);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const [result, setResult] = useState<SimulateResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wind, setWind] = useState<Wind>({ vx: 0, vy: 0, vz: 0 });
  const [force, setForce] = useState<Force>("none");
  const [stallCount, setStallCount] = useState<number>(0);
  // The stall count when the shown play began, so the field can count up from it.
  const [stallAtStart, setStallAtStart] = useState<number>(0);
  const [playNumber, setPlayNumber] = useState(1);
  // Saved plays: the recent list (null while loading), the play in the
  // address bar, and a short message after saving or loading.
  const [savedPlays, setSavedPlays] = useState<PlaySummary[] | null>(null);
  const [currentPlayId, setCurrentPlayId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<{ text: string; ok: boolean } | null>(null);

  const refreshSavedPlays = () =>
    listPlays()
      .then(setSavedPlays)
      .catch(() => setSavedPlays([])); // backend down: show an empty list, not an error

  // Put ?play=<id> in the address bar (or take it out) without reloading.
  const setPlayInUrl = (id: string | null) => {
    setCurrentPlayId(id);
    history.replaceState(null, "", id ? `?play=${id}` : location.pathname);
  };

  // Load a saved setup. One function for links and the list, so loading
  // always works the same way. Anything from the old play is cleared, and
  // fields an older saved play might lack fall back to defaults.
  const applySetup = (play: SavedPlay) => {
    const d = play.data;
    if (!Array.isArray(d?.players)) throw new Error("That saved play is damaged");
    setPlayers(d.players);
    setScheme(d.scheme ?? "man");
    setForce(d.force ?? "none");
    setWind(d.wind ?? { vx: 0, vy: 0, vz: 0 });
    setStallCount(d.stallCount ?? 0);
    setSelectedId(null);
    setTargetId(null);
    setResult(null);
    setError(null);
    setPlayNumber(1);
    setPlayInUrl(play.id);
  };

  const openPlay = async (id: string) => {
    try {
      applySetup(await loadPlay(id));
      setSaveMessage({ text: "Play loaded", ok: true });
    } catch (e) {
      setSaveMessage({ text: e instanceof Error ? e.message : String(e), ok: false });
    }
  };

  // Once, when the app opens: fill the list, and load the play a shared
  // link points to (?play=<id>).
  useEffect(() => {
    refreshSavedPlays();
    const id = new URLSearchParams(location.search).get("play");
    if (id) openPlay(id);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Save, then put the share link in the address bar and on the clipboard.
  // Returns whether it worked, so the card knows to clear the name box.
  const onSave = async (name: string): Promise<boolean> => {
    setSaving(true);
    try {
      const saved = await savePlay(name, { players, scheme, force, wind, stallCount });
      setPlayInUrl(saved.id);
      const link = `${location.origin}${location.pathname}?play=${saved.id}`;
      try {
        await navigator.clipboard.writeText(link);
        setSaveMessage({ text: "Saved. Share link copied", ok: true });
      } catch {
        // Clipboard needs localhost or https (and permission); the link is
        // still in the address bar.
        setSaveMessage({ text: "Saved. Copy the link from the address bar", ok: true });
      }
      refreshSavedPlays();
      return true;
    } catch (e) {
      setSaveMessage({ text: e instanceof Error ? e.message : String(e), ok: false });
      return false;
    } finally {
      setSaving(false);
    }
  };

  // Clear the message a few seconds after it appears.
  useEffect(() => {
    if (!saveMessage) return;
    const t = setTimeout(() => setSaveMessage(null), 4000);
    return () => clearTimeout(t);
  }, [saveMessage]);

  const selected = players.find((p) => p.id === selectedId) ?? null;

  const updatePlayer = (np: Player) =>
    setPlayers(players.map((p) => (p.id === np.id ? np : p)));

  const makeHandler = (id: string) =>
    setPlayers(
      players.map((p) =>
        p.team === "offense" ? { ...p, is_handler: p.id === id } : p,
      ),
    );

  const deletePlayer = (id: string) => {
    setPlayers(players.filter((p) => p.id !== id));
    if (selectedId === id) setSelectedId(null);
    if (targetId === id) setTargetId(null);
  };

  const reset = () => {
    setPlayers(defaultPlayers());
    setSelectedId(null);
    setTargetId(null);
    setResult(null);
    setError(null);
    setStallCount(0);
    setPlayNumber(1);
    setPlayInUrl(null); // a fresh setup isn't the saved play any more
  };

  const onSimulate = async () => {
    setLoading(true);
    setError(null);
    try {
      const r = await simulate(players, mode, targetId, scheme, wind, force, stallCount);
      setStallAtStart(stallCount);
      setResult(r);
      setStallCount(r.stall_count ?? 0);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setResult(null);
    } finally {
      setLoading(false);
    }
  };

  // The continuation after a catch: everyone stays where they ended up, the
  // catcher has the disc, the stall resets, and the cutters stand still until
  // you give them new cuts.
  const nextPlay = (ends: Record<string, [number, number]>, catcherId: string) => {
    const clampX = (x: number) => Math.max(0, Math.min(FIELD_LENGTH, x));
    const clampY = (y: number) => Math.max(0, Math.min(FIELD_WIDTH, y));
    setPlayers(
      players.map((p) => {
        const [x, y] = ends[p.id] ?? [p.x, p.y];
        return {
          ...p,
          x: clampX(x),
          y: clampY(y),
          direction: null,
          is_handler: p.team === "offense" && p.id === catcherId,
        };
      }),
    );
    setResult(null);
    setTargetId(null);
    setSelectedId(null);
    setStallCount(0);
    setPlayNumber((n) => n + 1);
  };

  const canSimulate =
    players.some((p) => p.is_handler && p.team === "offense") &&
    (mode === "ai" || targetId !== null);

  return (
    // Large screens: a full-window app (top bar, then field + side panel that
    // fill the rest). Small screens: a normal page that scrolls.
    <div className="flex min-h-screen flex-col lg:h-screen">
      <header className="shrink-0 border-b border-ink-700/80 bg-ink-950/70 backdrop-blur">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-[clamp(0.75rem,1.6vw,2rem)] py-3">
          <div className="flex items-center gap-3">
            <Logo />
            <div>
              <h1 className="font-display text-[1.75rem] font-extrabold uppercase italic leading-none tracking-wide">
                Throw<span className="text-volt">Sim</span>
              </h1>
              <p className="mt-0.5 text-[0.8rem] text-muted">
                Ultimate frisbee play simulator
              </p>
            </div>
          </div>

          <div className="ml-auto flex flex-wrap items-center gap-x-4 gap-y-2">
            <Control label="Defense">
              <div className="seg">
                {/* "Zone" uses the backend's cup scheme: in real ultimate, a zone is
                    built around a cup of three defenders on the thrower. */}
                {([["man", "Man"], ["cup", "Zone"]] as [Scheme, string][]).map(([s, label]) => (
                  <button
                    key={s}
                    onClick={() => setScheme(s)}
                    className={`seg-btn ${scheme === s ? "seg-btn-on" : ""}`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </Control>
            <Control label="Force">
              <div className="seg">
                {(["none", "flick", "backhand"] as Force[]).map((f) => (
                  <button
                    key={f}
                    onClick={() => setForce(f)}
                    className={`seg-btn ${force === f ? "seg-btn-on" : ""}`}
                  >
                    {f}
                  </button>
                ))}
              </div>
            </Control>
            <Control label="Throw">
              <div className="seg">
                <button
                  onClick={() => setMode("ai")}
                  className={`seg-btn ${mode === "ai" ? "seg-btn-on" : ""}`}
                >
                  <Bot className="h-[1em] w-[1em]" /> AI picks
                </button>
                <button
                  onClick={() => setMode("user")}
                  className={`seg-btn ${mode === "user" ? "seg-btn-on" : ""}`}
                >
                  <MousePointerClick className="h-[1em] w-[1em]" /> You pick
                </button>
              </div>
            </Control>
            <div className="flex items-center gap-2 self-end">
              <button onClick={reset} className="btn-ghost">
                <RotateCcw className="h-[1em] w-[1em]" /> Reset
              </button>
              <button
                onClick={onSimulate}
                disabled={!canSimulate || loading}
                className="flex min-w-[8.5rem] items-center justify-center gap-2 rounded-lg bg-volt px-5 py-1.5 font-display text-[1.1rem] font-bold uppercase tracking-wide text-ink-950 shadow-[0_0_1.5rem_rgba(200,244,60,0.25)] transition hover:bg-volt-300 disabled:cursor-not-allowed disabled:opacity-40 disabled:shadow-none"
              >
                {loading ? (
                  <>
                    <Loader2 className="h-[1em] w-[1em] animate-spin" /> Reading
                  </>
                ) : (
                  <>
                    <Play className="h-[1em] w-[1em] fill-current" /> Simulate
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
        {mode === "user" && (
          <div className="border-t border-ink-700/80 bg-ink-900/60 px-[clamp(0.75rem,1.6vw,2rem)] py-1.5 text-[0.85rem] text-muted">
            Target:{" "}
            {targetId ? (
              <span className="font-semibold text-volt">{targetId}</span>
            ) : (
              <span className="text-amber-300">
                click an offensive player (not the handler) on the field to pick a target
              </span>
            )}
          </div>
        )}
      </header>

      <main className="grid flex-1 grid-cols-1 gap-[clamp(0.75rem,1.2vw,1.5rem)] p-[clamp(0.75rem,1.6vw,2rem)] lg:min-h-0 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <section className="flex min-w-0 flex-col gap-3 lg:min-h-0">
          <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
            <div className="eyebrow">
              Play {playNumber}
              <span className="ml-3 normal-case tracking-normal text-faint">
                {scheme === "man" ? "Man defense" : "Zone defense"}
                {force !== "none" && ` · forcing ${force}`}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[0.8rem] text-muted">
              <Legend swatch={COLORS.handler} label="Handler" />
              <Legend swatch={COLORS.offense} label="Offense" />
              <Legend swatch={COLORS.defense} label="Defense" />
              <Legend swatch={COLORS.complete} label="Completed throw" line />
              <Legend swatch={COLORS.turnover} label="Turnover" line />
            </div>
          </div>
          {/* A size container: the field inside fits itself to this box. */}
          <div className="lg:flex lg:min-h-0 lg:flex-1 lg:items-center lg:[container-type:size]">
            <FieldCanvas
              players={players}
              setPlayers={setPlayers}
              selectedId={selectedId}
              setSelectedId={setSelectedId}
              result={result}
              targetId={targetId}
              setTargetId={setTargetId}
              mode={mode}
              stall={stallCount}
              stallAtStart={stallAtStart}
              onNextPlay={nextPlay}
            />
          </div>
          <p className="text-center text-[0.8rem] text-faint">
            <b className="font-semibold text-chalk">Drag</b> a player to move them ·{" "}
            <b className="font-semibold text-chalk">Shift-drag</b> a cutter to aim their cut ·
            dashed rings show where each player started
          </p>
        </section>

        {/* Cards keep their natural height ([&>*]:shrink-0); the panel scrolls instead
            of squashing them when they don't all fit. */}
        <aside className="flex flex-col gap-3 lg:min-h-0 lg:overflow-y-auto lg:pr-1 [&>*]:shrink-0">
          <ResultPanel
            loading={loading}
            error={error}
            result={result}
            highlightId={highlightId}
            onHighlight={setHighlightId}
          />
          <PlayerInspector
            player={selected}
            onChange={updatePlayer}
            onMakeHandler={makeHandler}
            onDelete={deletePlayer}
          />
          <Situation
            stall={stallCount}
            onStall={setStallCount}
            wind={wind}
            onWind={setWind}
          />
          <SavedPlays
            plays={savedPlays}
            currentId={currentPlayId}
            saving={saving}
            message={saveMessage}
            onSave={onSave}
            onOpen={openPlay}
          />
        </aside>
      </main>
    </div>
  );
}

function Logo() {
  // A disc seen from above, tilted like it's in flight.
  return (
    <svg viewBox="0 0 40 40" className="h-[2.6rem] w-[2.6rem]" aria-hidden>
      <ellipse cx="20" cy="20" rx="17" ry="11" transform="rotate(-18 20 20)" fill="#c8f43c" />
      <ellipse
        cx="20"
        cy="19"
        rx="10"
        ry="6"
        transform="rotate(-18 20 19)"
        fill="none"
        stroke="#07140e"
        strokeWidth="2"
        opacity="0.55"
      />
      <path d="M3 27 Q 10 33 20 33" stroke="#c8f43c" strokeWidth="2" fill="none" opacity="0.4" />
    </svg>
  );
}

function Control({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="eyebrow text-[0.72rem]">{label}</span>
      {children}
    </div>
  );
}

function Legend({ swatch, label, line }: { swatch: string; label: string; line?: boolean }) {
  return (
    <span className="flex items-center gap-1.5">
      {line ? (
        <span className="inline-block h-0 w-4 border-t-2 border-dashed" style={{ borderColor: swatch }} />
      ) : (
        <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: swatch }} />
      )}
      {label}
    </span>
  );
}

// Stall count and wind: the game situation before the throw.
function Situation({
  stall,
  onStall,
  wind,
  onWind,
}: {
  stall: number;
  onStall: (n: number) => void;
  wind: Wind;
  onWind: (w: Wind) => void;
}) {
  const shown = Math.min(10, Math.floor(stall + 1e-6));
  const dotColor = (i: number) => {
    if (i > shown) return "bg-ink-700 hover:bg-ink-600";
    if (i >= 10) return "bg-coral";
    if (i >= 9) return "bg-orange-500";
    if (i >= 8) return "bg-amber-400";
    return "bg-volt";
  };
  const calm = wind.vx === 0 && wind.vy === 0 && wind.vz === 0;
  return (
    <section className="panel p-4">
      <div className="eyebrow mb-3">Situation</div>

      <div className="mb-1.5 flex items-baseline justify-between">
        <span className="text-[0.85rem] text-muted">Stall count</span>
        <span className="font-display text-[1.4rem] font-bold tabular-nums">{shown}</span>
      </div>
      {/* Click a dot to set the stall count the thrower starts at. */}
      <div className="flex gap-1">
        {Array.from({ length: 11 }, (_, i) => (
          <button
            key={i}
            onClick={() => onStall(i)}
            title={`Stall ${i}`}
            aria-label={`Set stall count to ${i}`}
            className={`h-3 flex-1 rounded-sm transition-colors ${dotColor(i)}`}
          />
        ))}
      </div>

      <div className="mt-5 mb-2 flex items-center justify-between">
        <span className="text-[0.85rem] text-muted">Wind (m/s)</span>
        <div className="flex items-center gap-2">
          <WindArrow wind={wind} />
          <button
            onClick={() => onWind({ vx: 0, vy: 0, vz: 0 })}
            disabled={calm}
            className="rounded-md border border-ink-600 px-2 py-0.5 text-[0.75rem] text-muted hover:text-chalk disabled:opacity-40"
          >
            Calm
          </button>
        </div>
      </div>
      <div className="space-y-2">
        <WindSlider label="Along field" hint="+ tail" value={wind.vx} min={-10} max={10} onChange={(v) => onWind({ ...wind, vx: v })} />
        <WindSlider label="Across" value={wind.vy} min={-10} max={10} onChange={(v) => onWind({ ...wind, vy: v })} />
        <WindSlider label="Up / down" value={wind.vz} min={-5} max={5} onChange={(v) => onWind({ ...wind, vz: v })} />
      </div>
    </section>
  );
}

// A little compass showing which way the wind blows across the field.
function WindArrow({ wind }: { wind: Wind }) {
  const speed = Math.hypot(wind.vx, wind.vy);
  const angle = (Math.atan2(wind.vy, wind.vx) * 180) / Math.PI;
  return (
    <svg viewBox="-12 -12 24 24" className="h-[1.6rem] w-[1.6rem]" aria-label="Wind direction">
      <circle r="11" fill="none" stroke="#22493a" strokeWidth="1.5" />
      {speed > 0 ? (
        <g transform={`rotate(${angle})`}>
          <line x1={-6} y1={0} x2={5} y2={0} stroke="#c8f43c" strokeWidth="2" strokeLinecap="round" />
          <path d="M 7 0 L 2 -3.5 L 2 3.5 z" fill="#c8f43c" />
        </g>
      ) : (
        <circle r="2" fill="#5b7768" />
      )}
    </svg>
  );
}

function WindSlider({
  label,
  hint,
  value,
  min,
  max,
  onChange,
}: {
  label: string;
  hint?: string;
  value: number;
  min: number;
  max: number;
  onChange: (v: number) => void;
}) {
  return (
    <label className="grid grid-cols-[6.5rem_1fr_2.5rem] items-center gap-2 text-[0.8rem]">
      <span className="text-muted">
        {label} {hint && <span className="text-faint">{hint}</span>}
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={0.5}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        className="w-full accent-volt"
      />
      <span className="text-right font-display text-[0.95rem] font-semibold tabular-nums">
        {value.toFixed(1)}
      </span>
    </label>
  );
}
