import type { SimulateResponse, ThrowOption } from "../types";
import { Loader2 } from "lucide-react";
import { CompletionRating } from "./CompletionRating";

interface Props {
  loading: boolean;
  error: string | null;
  result: SimulateResponse | null;
  highlightId: string | null;
  onHighlight: (id: string | null) => void;
}

// Headline and colour for each outcome: green-ish volt for good news for the
// offense, coral for turnovers, amber for "nobody got it".
const OUTCOMES: Record<string, { label: string; tone: string }> = {
  catch: { label: "Caught", tone: "border-volt/60 bg-volt/10 text-volt" },
  block: { label: "Blocked", tone: "border-coral/60 bg-coral/10 text-coral" },
  interception: { label: "Intercepted", tone: "border-coral/60 bg-coral/10 text-coral" },
  callahan: { label: "Callahan!", tone: "border-fuchsia-400/60 bg-fuchsia-400/10 text-fuchsia-300" },
  incomplete: { label: "Incomplete", tone: "border-amber-400/60 bg-amber-400/10 text-amber-300" },
  out_of_bounds: { label: "Out of bounds", tone: "border-amber-400/60 bg-amber-400/10 text-amber-300" },
  no_throw: { label: "No throw", tone: "border-ink-600 bg-ink-800 text-muted" },
};

const throwName = (t: string) =>
  t.replace("_io", " (inside-out)").replace("_oi", " (outside-in)");

function chanceColor(p: number) {
  if (p > 0.6) return "bg-volt";
  if (p > 0.35) return "bg-amber-400";
  return "bg-coral";
}

export function ResultPanel({ loading, error, result, highlightId, onHighlight }: Props) {
  if (loading)
    return (
      <section className="panel flex items-center gap-3 p-4 text-[0.9rem] text-muted">
        <Loader2 className="h-[1.1em] w-[1.1em] animate-spin text-volt" />
        Reading the field: trying every throw, hold and lead…
      </section>
    );
  if (error)
    return (
      <section className="panel border-coral/60 bg-coral/10 p-4 text-[0.9rem] text-coral-300">
        {error}
      </section>
    );
  if (!result)
    return (
      <section className="panel p-4">
        <div className="eyebrow mb-2">Result</div>
        <p className="text-[0.9rem] leading-relaxed text-muted">
          Line up the stack, give your cutters a direction, and press{" "}
          <span className="font-semibold text-volt">Simulate</span>. The thrower holds while the
          cuts develop, then throws, and you watch who comes down with it.
        </p>
      </section>
    );

  const o = OUTCOMES[result.outcome] ?? OUTCOMES.no_throw;
  const goal = result.outcome === "catch" && result.outcome_detail.includes("GOAL");
  // Same order the AI ranks throws in (main.py throw_preference): safe throws
  // (75%+) first, most ground first; then the rest, most likely first.
  const rank = (t: ThrowOption): [number, number] =>
    t.catch_probability >= 0.75 ? [1, t.yards_gained] : [0, t.catch_probability];
  const sorted = result.options.slice().sort((a, b) => {
    const [ta, va] = rank(a);
    const [tb, vb] = rank(b);
    return tb - ta || vb - va;
  });

  return (
    <section className="panel overflow-hidden">
      <div className={`flex items-center justify-between gap-3 border-b px-4 py-3 ${o.tone}`}>
        <div>
          <div className="font-display text-[1.9rem] font-extrabold uppercase italic leading-none tracking-wide">
            {goal ? "Goal!" : o.label}
          </div>
          {result.chosen && (
            <div className="mt-1 text-[0.8rem] text-chalk/80">
              to {result.chosen.receiver_id} · {throwName(result.chosen.throw_type)}
            </div>
          )}
        </div>
        {result.chosen && <CompletionRating p={result.chosen.catch_probability} />}
      </div>
      <div className="space-y-4 p-4">
        <p className="text-[0.9rem] leading-relaxed text-chalk/90">{result.outcome_detail}</p>
        {result.chosen && <Badges option={result.chosen} />}

        <div>
          <div className="eyebrow mb-2">Every option</div>
          <div className="space-y-1.5">
            {sorted.map((opt) => {
              const isChosen = result.chosen?.receiver_id === opt.receiver_id;
              const isHi = highlightId === opt.receiver_id;
              return (
                <div
                  key={opt.receiver_id}
                  onMouseEnter={() => onHighlight(opt.receiver_id)}
                  onMouseLeave={() => onHighlight(null)}
                  className={`rounded-lg border px-3 py-2 transition-colors ${
                    isChosen
                      ? "border-volt/50 bg-volt/[0.06]"
                      : isHi
                        ? "border-ink-500 bg-ink-800"
                        : "border-ink-700 bg-ink-850"
                  }`}
                >
                  <div className="flex items-center gap-3">
                    <span className="w-8 font-display text-[1.05rem] font-bold">{opt.receiver_id}</span>
                    {/* Catch chance as a bar */}
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink-700">
                      <div
                        className={`h-full rounded-full ${chanceColor(opt.catch_probability)}`}
                        style={{ width: `${Math.round(opt.catch_probability * 100)}%` }}
                      />
                    </div>
                    <span className="w-10 text-right font-display text-[1rem] font-semibold tabular-nums">
                      {(opt.catch_probability * 100).toFixed(0)}%
                    </span>
                  </div>
                  <div className="mt-1 flex flex-wrap justify-between gap-x-3 pl-11 text-[0.75rem] text-faint">
                    <span>
                      {opt.yards_gained >= 0 ? "+" : ""}
                      {opt.yards_gained.toFixed(1)} m
                    </span>
                    <span>value {opt.expected_value.toFixed(2)}</span>
                    <span>
                      {opt.release_delay > 0 && `hold ${opt.release_delay.toFixed(2)}s · `}
                      flight {opt.flight_time.toFixed(2)}s
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}

function Badges({ option }: { option: ThrowOption }) {
  const items: string[] = [];
  if (option.release_delay > 0) items.push(`Held ${option.release_delay.toFixed(2)} s`);
  if (option.into_space) items.push("Into space");
  if (option.defender_beat) items.push(`Beat ${option.defender_id ?? "defender"}`);
  if (!items.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {items.map((t) => (
        <span
          key={t}
          className="rounded-md border border-ink-600 bg-ink-800 px-2 py-0.5 font-display text-[0.8rem] font-semibold uppercase tracking-wide text-chalk/90"
        >
          {t}
        </span>
      ))}
    </div>
  );
}
