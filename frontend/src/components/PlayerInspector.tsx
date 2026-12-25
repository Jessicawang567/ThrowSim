import { useState } from "react";
import type { Player } from "../types";

// A number box that lets you type freely. While editing it shows your text as-is
// and only sends real numbers up; when you click away it shows the saved value.
function NumberField({ value, onCommit }: { value: number; onCommit: (v: number) => void }) {
  const [text, setText] = useState<string | null>(null); // null = not editing
  return (
    <input
      type="number"
      step={0.5}
      value={text ?? value.toFixed(1)}
      onFocus={() => setText(value.toFixed(1))}
      onChange={(e) => {
        setText(e.target.value);
        const v = parseFloat(e.target.value);
        if (Number.isFinite(v)) onCommit(v);
      }}
      onBlur={() => setText(null)}
      className="mt-1 w-full rounded-md border border-ink-600 bg-ink-850 px-2 py-1 font-display text-[1rem] font-semibold tabular-nums text-chalk focus:border-volt focus:outline-none"
    />
  );
}

interface Props {
  player: Player | null;
  onChange: (p: Player) => void;
  onMakeHandler: (id: string) => void;
  onDelete: (id: string) => void;
}

// The eight run directions, laid out like a compass on screen (3 x 3 grid,
// "stand still" in the middle). Angles are in radians from "deep" (to the
// right on screen). SVG y grows downward, so negative angles point up the
// screen, toward the top sideline.
const COMPASS: ({ arrow: string; label: string; rad: number } | null)[] = [
  { arrow: "↖", label: "Under, toward the top sideline", rad: -(3 * Math.PI) / 4 },
  { arrow: "↑", label: "Across, to the top sideline", rad: -Math.PI / 2 },
  { arrow: "↗", label: "Deep, toward the top sideline", rad: -Math.PI / 4 },
  { arrow: "←", label: "Under (back to the thrower)", rad: Math.PI },
  null, // stand still
  { arrow: "→", label: "Deep", rad: 0 },
  { arrow: "↙", label: "Under, toward the bottom sideline", rad: (3 * Math.PI) / 4 },
  { arrow: "↓", label: "Across, to the bottom sideline", rad: Math.PI / 2 },
  { arrow: "↘", label: "Deep, toward the bottom sideline", rad: Math.PI / 4 },
];

const sameAngle = (a: number, b: number) =>
  Math.abs(((a - b + 3 * Math.PI) % (2 * Math.PI)) - Math.PI) < 0.01;

export function PlayerInspector({ player, onChange, onMakeHandler, onDelete }: Props) {
  if (!player) {
    return (
      <section className="panel p-4">
        <div className="eyebrow mb-2">Player</div>
        <p className="text-[0.9rem] leading-relaxed text-muted">
          Click a player on the field to move them precisely or set their cut.
        </p>
        <p className="mt-2 text-[0.8rem] leading-relaxed text-faint">
          <span className="text-chalk">Drag</span> to reposition ·{" "}
          <span className="text-chalk">Shift-drag</span> an offensive player to aim their cut ·
          in <span className="text-chalk">You pick</span> mode, click a cutter to throw to them.
        </p>
      </section>
    );
  }
  const current = COMPASS.find((d) => d && player.direction !== null && sameAngle(player.direction, d.rad));
  const dirLabel =
    player.direction === null ? "Standing still" : current ? current.label : "Custom angle (shift-drag)";
  return (
    <section className="panel space-y-4 p-4">
      <div className="flex items-start justify-between">
        <div>
          <div className="eyebrow">
            {player.team}
            {player.is_handler && " · handler"}
          </div>
          <div className="font-display text-[2rem] font-extrabold leading-none">{player.id}</div>
        </div>
        <button
          className="text-[0.8rem] text-coral hover:text-coral-300"
          onClick={() => onDelete(player.id)}
        >
          Remove
        </button>
      </div>

      <div className="grid grid-cols-2 gap-2 text-[0.85rem]">
        <label className="text-muted">
          Downfield (m)
          <NumberField
            key={`${player.id}-x`}
            value={player.x}
            onCommit={(v) => onChange({ ...player, x: v })}
          />
        </label>
        <label className="text-muted">
          Across (m)
          <NumberField
            key={`${player.id}-y`}
            value={player.y}
            onCommit={(v) => onChange({ ...player, y: v })}
          />
        </label>
      </div>

      {player.team === "offense" && !player.is_handler && (
        <div>
          <div className="eyebrow mb-2">Cut</div>
          <div className="flex items-center gap-4">
            <div className="grid grid-cols-3 gap-1">
              {COMPASS.map((d, i) => {
                const on = d ? current === d : player.direction === null;
                return (
                  <button
                    key={i}
                    title={d ? d.label : "Stand still"}
                    aria-label={d ? d.label : "Stand still"}
                    onClick={() => onChange({ ...player, direction: d ? d.rad : null })}
                    className={`flex h-[2.3rem] w-[2.3rem] items-center justify-center rounded-md border text-[1.1rem] transition-colors ${
                      on
                        ? "border-volt bg-volt text-ink-950"
                        : "border-ink-600 bg-ink-850 text-muted hover:border-ink-500 hover:text-chalk"
                    }`}
                  >
                    {d ? d.arrow : "●"}
                  </button>
                );
              })}
            </div>
            <p className="text-[0.85rem] leading-snug text-chalk/90">{dirLabel}</p>
          </div>
        </div>
      )}

      {player.team === "offense" && !player.is_handler && (
        <button
          onClick={() => onMakeHandler(player.id)}
          className="w-full rounded-lg bg-handler px-3 py-2 font-display text-[1rem] font-bold uppercase tracking-wide text-ink-950 hover:brightness-110"
        >
          Give them the disc
        </button>
      )}
    </section>
  );
}
