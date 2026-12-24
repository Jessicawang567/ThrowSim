import { useState } from "react";
import { FieldCanvas } from "./components/FieldCanvas";
import { PlayerInspector } from "./components/PlayerInspector";
import { ResultPanel } from "./components/ResultPanel";
import { defaultPlayers } from "./presets";
import type { Force, Player, Scheme, SimulateResponse, Wind } from "./types";
import { simulate } from "./api";
import { Play, RotateCcw, Bot, MousePointerClick } from "lucide-react";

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
  };

  const onSimulate = async () => {
    setLoading(true);
    setError(null);
    try {
      const r = await simulate(players, mode, targetId, scheme, wind, force, stallCount);
      setResult(r);
      setStallCount(r.stall_count ?? 0);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setResult(null);
    } finally {
      setLoading(false);
    }
  };

  const canSimulate =
    players.some((p) => p.is_handler && p.team === "offense") &&
    (mode === "ai" || targetId !== null);

  return (
    <div className="min-h-screen text-slate-100">
      <header className="border-b border-slate-800 bg-slate-950/80 backdrop-blur md:sticky top-0 z-10">
        <div className="max-w-[1400px] mx-auto px-4 py-3 flex flex-wrap items-center gap-4">
          <div>
            <h1 className="text-xl font-bold tracking-tight">ThrowSim</h1>
            <p className="text-xs text-slate-400">
              Set up a play, then see where the disc goes and who comes down with it.
            </p>
          </div>
          <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
            <div className="flex items-center gap-1.5 text-xs text-slate-400">
              <span className="uppercase tracking-wider whitespace-nowrap">Defense</span>
              <div className="flex rounded-md ring-1 ring-slate-700 overflow-hidden text-sm">
                {/* "Zone" uses the backend's cup scheme: in real ultimate, a zone is
                    built around a cup of three defenders on the thrower. */}
                {([["man", "Man"], ["cup", "Zone"]] as [Scheme, string][]).map(([s, label]) => (
                  <button
                    key={s}
                    onClick={() => setScheme(s)}
                    className={`px-2.5 py-1.5 ${
                      scheme === s ? "bg-slate-700 text-white" : "text-slate-400"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center gap-1.5 text-xs text-slate-400">
              <span className="uppercase tracking-wider whitespace-nowrap">Force</span>
              <div className="flex rounded-md ring-1 ring-slate-700 overflow-hidden text-sm">
                {(["none", "flick", "backhand"] as Force[]).map((f) => (
                  <button
                    key={f}
                    onClick={() => setForce(f)}
                    className={`px-2.5 py-1.5 capitalize ${
                      force === f ? "bg-slate-700 text-white" : "text-slate-400"
                    }`}
                  >
                    {f}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center gap-1.5 text-xs text-slate-400">
              <span className="uppercase tracking-wider whitespace-nowrap">Stall</span>
              <input
                type="number"
                min={0}
                max={10}
                step={1}
                value={stallCount}
                onChange={(e) => setStallCount(parseFloat(e.target.value) || 0)}
                className="w-14 bg-slate-900 text-slate-100 ring-1 ring-slate-700 rounded px-2 py-1 text-sm tabular-nums"
              />
            </div>
            <div className="flex rounded-md ring-1 ring-slate-700 overflow-hidden text-sm">
              <button
                onClick={() => setMode("ai")}
                className={`flex items-center gap-1.5 px-3 py-1.5 ${
                  mode === "ai" ? "bg-slate-700 text-white" : "text-slate-400"
                }`}
              >
                <Bot size={14} /> AI picks throw
              </button>
              <button
                onClick={() => setMode("user")}
                className={`flex items-center gap-1.5 px-3 py-1.5 ${
                  mode === "user" ? "bg-slate-700 text-white" : "text-slate-400"
                }`}
              >
                <MousePointerClick size={14} /> User picks target
              </button>
            </div>
            <button
              onClick={reset}
              className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm ring-1 ring-slate-700 hover:bg-slate-800"
            >
              <RotateCcw size={14} /> Reset
            </button>
            <button
              onClick={onSimulate}
              disabled={!canSimulate || loading}
              className="flex items-center gap-1.5 rounded-md bg-cyan-500 px-4 py-1.5 text-sm font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Play size={14} /> Simulate
            </button>
          </div>
        </div>
        {mode === "user" && (
          <div className="bg-slate-900/70 border-t border-slate-800 px-4 py-1.5 text-xs text-slate-300 max-w-[1400px] mx-auto">
            Target: {targetId ? <span className="text-cyan-300">{targetId}</span> : (
              <span className="text-amber-300">
                click an offensive player (non-handler) on the field to pick a target
              </span>
            )}
          </div>
        )}
        <div className="bg-slate-900/70 border-t border-slate-800 px-4 py-2 max-w-[1400px] mx-auto flex flex-wrap items-center gap-4 text-xs text-slate-300">
          <span className="uppercase tracking-wider text-slate-400">Wind (m/s)</span>
          <WindSlider
            label="along field (+tail)"
            value={wind.vx}
            min={-10}
            max={10}
            onChange={(v) => setWind({ ...wind, vx: v })}
          />
          <WindSlider
            label="cross"
            value={wind.vy}
            min={-10}
            max={10}
            onChange={(v) => setWind({ ...wind, vy: v })}
          />
          <WindSlider
            label="vertical"
            value={wind.vz}
            min={-5}
            max={5}
            onChange={(v) => setWind({ ...wind, vz: v })}
          />
          <button
            onClick={() => setWind({ vx: 0, vy: 0, vz: 0 })}
            className="ml-auto rounded px-2 py-1 ring-1 ring-slate-700 hover:bg-slate-800 text-slate-300"
          >
            Calm
          </button>
        </div>
      </header>

      <main className="max-w-[1400px] mx-auto p-4 grid grid-cols-1 lg:grid-cols-[1fr_360px] gap-4">
        <div className="space-y-3">
          <FieldCanvas
            players={players}
            setPlayers={setPlayers}
            selectedId={selectedId}
            setSelectedId={setSelectedId}
            result={result}
            targetId={targetId}
            setTargetId={setTargetId}
            mode={mode}
          />
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
            <Legend swatch="#fde047" label="Handler (holds disc)" />
            <Legend swatch="#f8fafc" label="Offense" />
            <Legend swatch="#ef4444" label="Defense" />
            <Legend swatch="#22d3ee" label="Target · path of a completed throw" />
            <Legend swatch="#f87171" label="Path of a turnover" />
          </div>
          <p className="text-xs text-slate-400">
            <span className="text-slate-200">Drag</span> to move ·
            <span className="text-slate-200"> Shift-drag</span> an offensive player to
            set running direction · <span className="text-slate-200">Simulate</span> plays
            the throw: the handler waits while the cuts develop, then throws; defenders chase,
            and dashed rings show where each player started. Touch any player to go back to your setup.
          </p>
          {highlightId && result && (
            <div className="text-xs text-slate-300">
              Hover preview:{" "}
              <span className="text-cyan-300">{highlightId}</span>
            </div>
          )}
        </div>
        <aside className="space-y-3">
          <PlayerInspector
            player={selected}
            onChange={updatePlayer}
            onMakeHandler={makeHandler}
            onDelete={deletePlayer}
          />
          <ResultPanel
            loading={loading}
            error={error}
            result={result}
            highlightId={highlightId}
            onHighlight={setHighlightId}
          />
        </aside>
      </main>
    </div>
  );
}

function Legend({ swatch, label }: { swatch: string; label: string }) {
  return (
    <div className="flex items-center gap-2 text-slate-300">
      <span
        className="inline-block h-3 w-3 rounded-full ring-1 ring-slate-700"
        style={{ background: swatch }}
      />
      {label}
    </div>
  );
}

function WindSlider({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (v: number) => void;
}) {
  return (
    <label className="flex items-center gap-2">
      <span className="text-slate-400 w-28">{label}</span>
      <input
        type="range"
        min={min}
        max={max}
        step={0.5}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        className="accent-cyan-400 w-32"
      />
      <span className="tabular-nums w-10 text-right text-slate-200">
        {value.toFixed(1)}
      </span>
    </label>
  );
}
