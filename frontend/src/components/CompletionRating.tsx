// How likely a throw is to be completed, as a word with the percentage under it.
// Bands (chosen by you, 2026-12-24): 90%+ Excellent, 75-90 Good, 60-75
// Contested, 40-60 50-50, under 40 Incomplete.
export function completionRating(p: number): { label: string; color: string } {
  const pct = p * 100;
  if (pct >= 90) return { label: "Excellent", color: "text-volt" };
  if (pct >= 75) return { label: "Good", color: "text-lime-300" };
  if (pct >= 60) return { label: "Contested", color: "text-amber-300" };
  if (pct >= 40) return { label: "50-50", color: "text-orange-400" };
  return { label: "Incomplete", color: "text-coral" };
}

export function CompletionRating({ p, size = "lg" }: { p: number; size?: "lg" | "sm" }) {
  const { label, color } = completionRating(p);
  return (
    <div className="flex flex-col items-end text-right leading-none" title="Chance the throw is completed">
      <span
        className={`font-display font-bold uppercase tracking-wider ${color} ${
          size === "lg" ? "text-[0.95rem]" : "text-[0.8rem]"
        }`}
      >
        {label}
      </span>
      <span
        className={`mt-1 font-display font-extrabold tabular-nums text-chalk ${
          size === "lg" ? "text-[2rem]" : "text-[1.4rem]"
        }`}
      >
        {(p * 100).toFixed(0)}%
      </span>
    </div>
  );
}
