import { useRef, useState, useEffect, type CSSProperties } from "react";
import type { Player, SimulateResponse } from "../types";
import { CompletionRating } from "./CompletionRating";
import {
  FIELD_LENGTH,
  FIELD_WIDTH,
  OFF_ENDZONE_X,
  DEF_ENDZONE_X,
} from "../types";

interface Props {
  players: Player[];
  setPlayers: (p: Player[]) => void;
  selectedId: string | null;
  setSelectedId: (id: string | null) => void;
  result: SimulateResponse | null;
  targetId: string | null;
  setTargetId: (id: string | null) => void;
  mode: "user" | "ai";
  stall: number; // the stall count you set (shown in setup view)
  stallAtStart: number; // the stall count when the shown play began
  // Set up the continuation: everyone where they ended, the catcher on the disc.
  onNextPlay: (ends: Record<string, [number, number]>, catcherId: string) => void;
}

const PX_PER_M = 9; // 100m * 9 = 900px wide
const W = FIELD_LENGTH * PX_PER_M;
const H = FIELD_WIDTH * PX_PER_M;

// The simulated disc path (in meters), cut off at the point closest to where the
// disc is caught (or intercepted), then ending exactly on the catch point.
function trimPath(path: [number, number][], catchX: number, catchY: number): [number, number][] {
  let end = path.length - 1;
  let best = Infinity;
  path.forEach(([x, y], i) => {
    const d = Math.hypot(x - catchX, y - catchY);
    if (d < best) {
      best = d;
      end = i;
    }
  });
  return [...path.slice(0, end + 1), [catchX, catchY]];
}

// Turn points in meters into an SVG points string, e.g. "90,166 120,170".
function pathPoints(points: [number, number][]): string {
  return points.map(([x, y]) => `${x * PX_PER_M},${y * PX_PER_M}`).join(" ");
}

// The part of the world to show, in pixels. Normally just the field; if the
// throw's path leaves the field, zoom out so the whole curve fits, plus 3 m.
function viewFor(points: [number, number][]) {
  const PAD = 3;
  let minX = 0;
  let minY = 0;
  let maxX = FIELD_LENGTH;
  let maxY = FIELD_WIDTH;
  for (const [x, y] of points) {
    if (x < 0) minX = Math.min(minX, x - PAD);
    if (y < 0) minY = Math.min(minY, y - PAD);
    if (x > FIELD_LENGTH) maxX = Math.max(maxX, x + PAD);
    if (y > FIELD_WIDTH) maxY = Math.max(maxY, y + PAD);
  }
  const zoomed = minX < 0 || minY < 0 || maxX > FIELD_LENGTH || maxY > FIELD_WIDTH;
  return {
    x: minX * PX_PER_M,
    y: minY * PX_PER_M,
    w: (maxX - minX) * PX_PER_M,
    h: (maxY - minY) * PX_PER_M,
    zoomed,
  };
}

// Playback runs slower than real life so you can follow it (real throws last ~1 s).
const SLOW_MOTION = 1.8;
const MIN_PLAYBACK_MS = 1400;
const MAX_FLIGHT_MS = 4500;
const SETUP_MS = 900; // shortest wait shown, so zone defenders can walk to their spots
const BANNER_MS = 1100; // the "DISC IN" banner plays before anyone moves (see tailwind.config.js)

// The backend's sprint model (keep in step with main.py): from standing,
// accelerate at ACCEL up to TOP_SPEED. A cut lasts CUT_S, then the cutter pulls
// up; a man defender copies the cut REACTION_S behind.
const TOP_SPEED = 7.5;
const ACCEL = 5.0;
const CUT_S = 2.0;
const REACTION_S = 0.15;
function sprintDistance(t: number): number {
  if (t <= 0) return 0;
  const tTop = TOP_SPEED / ACCEL;
  return t <= tTop ? 0.5 * ACCEL * t * t : 0.5 * ACCEL * tTop * tTop + TOP_SPEED * (t - tTop);
}
// How much of their pre-throw run someone has done after `elapsed` of a
// `wait`-second hold (0 to 1), starting `lag` seconds late.
function cutFraction(elapsed: number, wait: number, lag: number): number {
  const total = sprintDistance(Math.min(wait - lag, CUT_S));
  if (total <= 0) return 1;
  return sprintDistance(Math.min(elapsed - lag, CUT_S)) / total;
}

const lerp = (a: number, b: number, f: number) => a + (b - a) * f;

// Where the disc is after fraction f (0 to 1) of its flight. The path's points
// are evenly spaced in time, so moving evenly through them keeps the real timing.
function discAt(points: [number, number][], f: number): [number, number] {
  if (points.length === 0) return [0, 0];
  if (points.length === 1) return points[0];
  const pos = Math.max(0, Math.min(1, f)) * (points.length - 1);
  const i = Math.min(Math.floor(pos), points.length - 2);
  const k = pos - i;
  return [lerp(points[i][0], points[i + 1][0], k), lerp(points[i][1], points[i + 1][1], k)];
}

// Where each player is when the disc arrives. The backend predicts this; the
// player who comes down with the disc is moved exactly onto the catch point.
function endPositions(
  players: Player[],
  result: SimulateResponse | null,
  releaseAt: (p: Player) => [number, number],
) {
  const ends: Record<string, [number, number]> = {};
  for (const p of players) {
    ends[p.id] =
      result?.receiver_predicted_positions[p.id] ??
      result?.defender_predicted_positions[p.id] ?? [p.x, p.y];
  }
  const offense = players.filter((p) => p.team === "offense");
  const defense = players.filter((p) => p.team === "defense");

  // 1) Who comes down with the disc goes exactly to the catch point.
  const c = result?.chosen;
  let hero: Player | null = null; // a defender who blocks or intercepts
  if (c) {
    const catchPt: [number, number] = [c.catch_x, c.catch_y];
    if (result?.outcome === "catch") ends[c.receiver_id] = catchPt;
    const defenseWins = ["block", "interception", "callahan"].includes(result?.outcome ?? "");
    if (defenseWins && defense.length) {
      // The defender who makes the play is the one who gets closest to the disc.
      const near = (d: Player) => Math.hypot(ends[d.id][0] - c.catch_x, ends[d.id][1] - c.catch_y);
      hero = defense.reduce((a, b) => (near(b) < near(a) ? b : a));
      ends[hero.id] = catchPt;
    }
  }

  // 2) The backend sends a man defender to the exact spot of their receiver,
  // which would hide the receiver under them. Stop each defender a step short.
  const GAP = 2.8; // meters: two player circles side by side, not overlapping
  for (const d of defense) {
    if (d === hero) continue; // they really are on the disc
    for (const o of offense) {
      const [ox, oy] = ends[o.id];
      const [dx, dy] = ends[d.id];
      const dist = Math.hypot(dx - ox, dy - oy);
      if (dist >= GAP) continue;
      // Push back toward where the defender came from (or straight up if they
      // started on the same spot).
      const [sx, sy] = releaseAt(d);
      let ux = sx - ox;
      let uy = sy - oy;
      if (ux === 0 && uy === 0) uy = -1;
      const len = Math.hypot(ux, uy);
      ux /= len;
      uy /= len;
      ends[d.id] = [ox + ux * GAP, oy + uy * GAP];
    }
  }
  return ends;
}

// Colours (keep in step with tailwind.config.js and the legend in App.tsx).
export const COLORS = {
  handler: "#ffd23f",
  offense: "#f4f8f5",
  defense: "#ff5a4a",
  target: "#c8f43c",
  complete: "#c8f43c",
  turnover: "#ff6b57",
  ink: "#07140e",
};

const teamColor = (t: Player["team"], isHandler: boolean, isTarget: boolean) => {
  if (t === "offense") {
    if (isHandler) return COLORS.handler;
    if (isTarget) return COLORS.target;
    return COLORS.offense;
  }
  return COLORS.defense;
};

// Stall count styling: calm, then amber at 8, orange at 9, red and pulsing at 10.
function stallStyle(n: number) {
  if (n >= 10) return "bg-coral text-ink-950 border-coral animate-stall-pulse";
  if (n >= 9) return "bg-orange-500 text-ink-950 border-orange-400";
  if (n >= 8) return "bg-amber-400 text-ink-950 border-amber-300";
  return "bg-ink-900/85 text-chalk border-ink-600";
}

// Goal confetti: pieces with random spots, colours, sizes and timings. A new
// seed (each play or replay) gives a new shower.
const CONFETTI_COLORS = ["#c8f43c", "#ffd23f", "#ffffff", "#ff6b57", "#7ee0b0"];
function Confetti({ seed }: { seed: number }) {
  let s = seed % 2147483647 || 1;
  const rand = () => (s = (s * 16807) % 2147483647) / 2147483647; // small seeded random
  const pieces = Array.from({ length: 90 }, (_, i) => {
    const w = 0.35 + rand() * 0.4; // rem
    const style = {
      left: `${rand() * 100}%`,
      width: `${w}rem`,
      height: `${w * (rand() < 0.5 ? 0.45 : 1.4)}rem`,
      background: CONFETTI_COLORS[i % CONFETTI_COLORS.length],
      borderRadius: rand() < 0.3 ? "50%" : "2px",
      animationDuration: `${2.2 + rand() * 1.6}s`,
      animationDelay: `${rand() * 0.6}s`,
      "--drift": `${(rand() - 0.5) * 8}rem`,
      "--spin": `${(rand() - 0.5) * 1440}deg`,
    } as CSSProperties;
    return <span key={i} className="confetti-piece" style={style} />;
  });
  return (
    <div className="pointer-events-none absolute inset-0 z-30 overflow-hidden" aria-hidden>
      {pieces}
    </div>
  );
}

const OUTCOME_TEXT: Record<string, string> = {
  catch: "Caught",
  block: "Blocked",
  incomplete: "Incomplete",
  out_of_bounds: "Out of bounds",
  interception: "Intercepted",
  callahan: "Callahan!",
};

export function FieldCanvas(props: Props) {
  const {
    players, setPlayers, selectedId, setSelectedId, result, targetId, setTargetId, mode,
    stall, stallAtStart, onNextPlay,
  } = props;
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [drag, setDrag] = useState<
    | { id: string; kind: "move" }
    | { id: string; kind: "direction" }
    | null
  >(null);

  const toFieldCoords = (clientX: number, clientY: number) => {
    const svg = svgRef.current!;
    const pt = svg.createSVGPoint();
    pt.x = clientX;
    pt.y = clientY;
    const ctm = svg.getScreenCTM();
    if (!ctm) return { x: 0, y: 0 };
    const loc = pt.matrixTransform(ctm.inverse());
    return { x: loc.x / PX_PER_M, y: loc.y / PX_PER_M };
  };

  useEffect(() => {
    const onMove = (e: PointerEvent) => {
      if (!drag) return;
      const { x, y } = toFieldCoords(e.clientX, e.clientY);
      setPlayers(
        players.map((p) => {
          if (p.id !== drag.id) return p;
          if (drag.kind === "move") {
            return {
              ...p,
              x: Math.max(0, Math.min(FIELD_LENGTH, x)),
              y: Math.max(0, Math.min(FIELD_WIDTH, y)),
            };
          } else {
            const dx = x - p.x;
            const dy = y - p.y;
            if (Math.hypot(dx, dy) < 0.4) return p;
            return { ...p, direction: Math.atan2(dy, dx) };
          }
        }),
      );
    };
    const onUp = () => setDrag(null);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [drag, players, setPlayers]);

  const path = result?.chosen
    ? trimPath(result.chosen.flight_path, result.chosen.catch_x, result.chosen.catch_y)
    : [];
  const view = viewFor(path);

  // --- Playback -------------------------------------------------------------
  // playKey is null in "setup" view (players where you put them, draggable).
  // Any number means "show the play"; a new number restarts it (Replay).
  const [playKey, setPlayKey] = useState<number | null>(null);
  // Milliseconds since the play started.
  const [clock, setClock] = useState(0);

  // Where each player stands when the disc is released: cutters part-way
  // through their cuts, man defenders shadowing, zone defenders on their spots.
  const releaseAt = (p: Player): [number, number] =>
    result?.release_positions?.[p.id] ?? [p.x, p.y];
  // Before the throw: the handler holds the disc for release_delay seconds
  // while the cuts develop (shown in the same slow motion as the flight).
  const wait = result?.chosen?.release_delay ?? 0;
  const needsSetup = players.some((p) => {
    const [rx, ry] = releaseAt(p);
    return Math.hypot(rx - p.x, ry - p.y) > 0.3;
  });
  const setupMs = needsSetup ? Math.max(SETUP_MS, wait * 1000 * SLOW_MOTION) : 0;
  // Short throws play in slow motion; long hucks play near real speed so they
  // don't drag (never longer than MAX_FLIGHT_MS unless real life is longer).
  const realMs = (result?.chosen?.flight_time ?? 0) * 1000;
  const flightMs = result?.chosen
    ? Math.max(MIN_PLAYBACK_MS, Math.min(realMs * SLOW_MOTION, Math.max(MAX_FLIGHT_MS, realMs)))
    : 0;
  const reducedMotion =
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const bannerMs = result?.chosen && !reducedMotion ? BANNER_MS : 0;
  const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
  const playClock = clock - bannerMs; // time since players started moving
  const s = setupMs ? clamp01(playClock / setupMs) : 1; // set-up progress, 0 to 1
  const t = clamp01((playClock - setupMs) / flightMs); // throw progress: 0 = release, 1 = arrival

  // A new result plays automatically.
  useEffect(() => {
    setPlayKey(result?.chosen ? Date.now() : null);
  }, [result]);

  // Editing the play (dragging, the inspector, Reset) goes back to setup view.
  useEffect(() => {
    setPlayKey(null);
  }, [players]);

  // The animation loop: each frame, record how much time has passed.
  // requestAnimationFrame runs once per screen refresh (~60 a second).
  const totalMs = bannerMs + setupMs + flightMs;
  useEffect(() => {
    if (playKey === null || !totalMs) return;
    if (reducedMotion) {
      setClock(totalMs); // people who turn off motion in their OS just see the end
      return;
    }
    const start = performance.now();
    let frame = 0;
    const tick = (now: number) => {
      const elapsed = Math.min(totalMs, now - start);
      setClock(elapsed);
      if (elapsed < totalMs) frame = requestAnimationFrame(tick);
    };
    setClock(0);
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame); // stop if we leave or replay
  }, [playKey, totalMs, reducedMotion]);

  const playing = playKey !== null && !!result?.chosen;
  const ends = endPositions(players, result, releaseAt);
  // Set-up part: walk from where you put them to the release spot.
  // Throw part: run from the release spot to where they are at the catch.
  const shownAt = (p: Player): [number, number] => {
    if (!playing) return [p.x, p.y];
    const [rx, ry] = releaseAt(p);
    if (s < 1) {
      // Cutters (and man defenders, a step late) speed up from standing;
      // zone defenders just walk evenly to their spots.
      const shadows = p.team === "offense" || result?.scheme === "man";
      const f = shadows && wait > 0 ? cutFraction(s * wait, wait, p.team === "defense" ? REACTION_S : 0) : s;
      return [lerp(p.x, rx, f), lerp(p.y, ry, f)];
    }
    return [lerp(rx, ends[p.id][0], t), lerp(ry, ends[p.id][1], t)];
  };
  const disc = playing ? discAt(path, t) : null;
  const done = playing && clock >= totalMs;

  // The stall count on the field. While the thrower holds the disc it counts
  // up live (one count per second of hold); after a catch the new thrower
  // starts again at 0.
  const caught = result?.outcome === "catch";
  let liveStall = stall;
  if (playing) {
    liveStall = stallAtStart + wait * s;
    if (done) liveStall = caught ? 0 : result?.stall_count ?? liveStall;
  }
  const stallShown = Math.min(10, Math.floor(liveStall + 1e-6));
  const goal = caught && (result?.chosen?.catch_x ?? 0) >= OFF_ENDZONE_X;

  return (
    // The box always has the field's shape (wider when zoomed out to show a
    // throw that leaves the field). Small screens: full width. Large screens:
    // as big as fits in the space App gives it (a CSS "size container"), using
    // container units: 100cqw = its width, 100cqh = its height.
    <div
      className="relative mx-auto w-full overflow-hidden rounded-xl border border-ink-700 bg-ink-900 lg:w-[var(--fit-w)]"
      style={
        {
          aspectRatio: `${view.w} / ${view.h}`,
          "--fit-w": `min(100cqw, calc(100cqh * ${view.w / view.h}))`,
        } as CSSProperties
      }
    >
      {/* Scoreboard: the stall count */}
      <div
        key={stallShown >= 8 ? `hot-${stallShown}` : "calm"}
        className={`absolute left-1.5 top-1.5 z-10 flex items-baseline gap-1.5 rounded-md border px-2 py-0.5 shadow-lg sm:left-3 sm:top-3 sm:gap-2 sm:rounded-lg sm:px-3 sm:py-1 transition-colors ${stallStyle(stallShown)} ${stallShown >= 8 ? "animate-pop-in" : ""}`}
        aria-live="polite"
      >
        <span className="font-display text-[0.6rem] font-bold uppercase tracking-[0.16em] opacity-80 sm:text-[0.8rem]">
          Stall
        </span>
        <span className="font-display text-[1.1rem] leading-none font-extrabold tabular-nums sm:text-[1.9rem]">
          {stallShown}
        </span>
      </div>

      {result?.chosen && (
        <div className="absolute right-1.5 top-1.5 z-10 flex gap-2 sm:right-3 sm:top-3">
          <button onClick={() => setPlayKey(Date.now())} className="btn-ghost bg-ink-900/85">
            {playing ? "↻ Replay" : "▶ Play throw"}
          </button>
          {playing && (
            <button onClick={() => setPlayKey(null)} className="btn-ghost bg-ink-900/85">
              Back to setup
            </button>
          )}
        </div>
      )}

      {/* "DISC IN": sweeps across the middle of the field as each play starts. */}
      {playing && bannerMs > 0 && clock < bannerMs && (
        <div
          key={playKey}
          className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center"
        >
          <div className="animate-banner-sweep flex items-center gap-4 bg-volt px-10 py-3 shadow-[0_0_3rem_rgba(200,244,60,0.45)]">
            <svg viewBox="0 0 24 24" className="h-[2.4rem] w-[2.4rem]" aria-hidden>
              <ellipse cx="12" cy="12" rx="10" ry="10" fill="#07140e" />
              <ellipse cx="12" cy="12" rx="6" ry="6" fill="none" stroke="#c8f43c" strokeWidth="1.5" />
            </svg>
            <span className="font-display text-[3rem] font-extrabold uppercase italic leading-none tracking-wider text-ink-950">
              Disc in
            </span>
          </div>
        </div>
      )}

      {done && goal && playKey !== null && <Confetti key={playKey} seed={playKey} />}

      {/* When the play is over: what happened, and the next play after a catch.
          On a phone the field is short, so the card shrinks to one small line
          (the rating is in the result panel just below). */}
      {done && result?.chosen && (
        <div className="absolute inset-x-0 bottom-1.5 z-20 flex justify-center px-1.5 sm:bottom-4 sm:px-4">
          <div className="animate-pop-in flex items-center justify-center gap-2 rounded-lg border border-ink-600 bg-ink-900/90 px-2.5 py-0.5 shadow-2xl backdrop-blur sm:flex-wrap sm:gap-3 sm:rounded-xl sm:px-4 sm:py-2">
            <span
              className={`font-display text-[1.05rem] font-extrabold uppercase italic tracking-wide sm:text-[1.6rem] ${
                caught ? "text-volt" : "text-coral"
              }`}
            >
              {goal ? "Goal!" : OUTCOME_TEXT[result.outcome] ?? result.outcome}
            </span>
            <span className="hidden h-8 w-px bg-ink-600 sm:block" aria-hidden />
            <div className="hidden sm:block">
              <CompletionRating p={result.chosen.catch_probability} size="sm" />
            </div>
            {caught && !goal && (
              <button
                onClick={() => onNextPlay(ends, result.chosen!.receiver_id)}
                className="flex items-center gap-1.5 rounded-md bg-volt px-2.5 py-0.5 font-display text-[0.85rem] font-bold uppercase tracking-wide text-ink-950 hover:bg-volt-300 sm:rounded-lg sm:px-4 sm:py-1.5 sm:text-[1.05rem]"
              >
                Next play →
              </button>
            )}
            {goal && <span className="hidden text-sm text-muted sm:inline">Point over. Reset to line up again.</span>}
          </div>
        </div>
      )}

      <svg
        ref={svgRef}
        viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
        className="absolute inset-0 block h-full w-full"
        style={{ touchAction: "none" }}
      >
        {/* Out-of-bounds area, only visible when zoomed out */}
        {view.zoomed && (
          <rect x={view.x} y={view.y} width={view.w} height={view.h} fill="#0f3a22" />
        )}
        {/* Field */}
        <rect x={0} y={0} width={W} height={H} fill="#1f6f3a" />
        {/* Mowing stripes every 5 m, like a real pitch under the lights */}
        {Array.from({ length: FIELD_LENGTH / 5 }, (_, i) =>
          i % 2 ? (
            <rect key={i} x={i * 5 * PX_PER_M} y={0} width={5 * PX_PER_M} height={H} fill="#ffffff" opacity={0.035} />
          ) : null,
        )}
        {/* End zones */}
        <rect x={0} y={0} width={DEF_ENDZONE_X * PX_PER_M} height={H} fill="#174d29" opacity={0.85} />
        <rect
          x={OFF_ENDZONE_X * PX_PER_M}
          y={0}
          width={(FIELD_LENGTH - OFF_ENDZONE_X) * PX_PER_M}
          height={H}
          fill="#174d29"
          opacity={0.85}
        />
        {/* End zone lettering */}
        {[
          [DEF_ENDZONE_X / 2, "DEFEND"],
          [(OFF_ENDZONE_X + FIELD_LENGTH) / 2, "ATTACK"],
        ].map(([x, label]) => (
          <text
            key={label as string}
            x={(x as number) * PX_PER_M}
            y={H / 2}
            transform={`rotate(-90 ${(x as number) * PX_PER_M} ${H / 2})`}
            textAnchor="middle"
            dominantBaseline="middle"
            fontFamily="Barlow Condensed, sans-serif"
            fontWeight={800}
            fontSize={46}
            letterSpacing={10}
            fill="#ffffff"
            opacity={0.08}
            pointerEvents="none"
          >
            {label}
          </text>
        ))}
        {/* Lines */}
        <line
          x1={DEF_ENDZONE_X * PX_PER_M}
          x2={DEF_ENDZONE_X * PX_PER_M}
          y1={0}
          y2={H}
          stroke="white"
          strokeWidth={2}
        />
        <line
          x1={OFF_ENDZONE_X * PX_PER_M}
          x2={OFF_ENDZONE_X * PX_PER_M}
          y1={0}
          y2={H}
          stroke="white"
          strokeWidth={2}
        />
        {/* Brick marks */}
        {[(DEF_ENDZONE_X + 20) * PX_PER_M, (OFF_ENDZONE_X - 20) * PX_PER_M].map((x) => (
          <circle key={x} cx={x} cy={H / 2} r={4} fill="white" opacity={0.6} />
        ))}
        {/* Sidelines and end lines */}
        <rect x={0} y={0} width={W} height={H} fill="none" stroke="white" strokeWidth={2} />

        {/* Prediction overlays */}
        {result?.chosen && (
          <>
            <polyline
              points={pathPoints(path)}
              fill="none"
              stroke={result.outcome === "catch" ? COLORS.complete : COLORS.turnover}
              strokeWidth={3}
              strokeDasharray="6 4"
              strokeLinejoin="round"
            />
            <circle
              cx={result.chosen.catch_x * PX_PER_M}
              cy={result.chosen.catch_y * PX_PER_M}
              r={10}
              fill="none"
              stroke={result.outcome === "catch" ? COLORS.complete : COLORS.turnover}
              strokeWidth={2}
            />
          </>
        )}

        {/* During playback: a faint dashed ring where each moving player started,
            and a trail showing the run they made since. */}
        {playing &&
          players.map((p) => {
            const now = shownAt(p);
            const [rx, ry] = releaseAt(p);
            const [ex, ey] = ends[p.id];
            const moves = Math.hypot(rx - p.x, ry - p.y) + Math.hypot(ex - rx, ey - ry);
            if (moves < 0.3) return null;
            const color = p.team === "offense" ? COLORS.offense : COLORS.defense;
            // The trail goes via the release spot once the set-up part is done.
            const trail: [number, number][] = s < 1 ? [[p.x, p.y], now] : [[p.x, p.y], [rx, ry], now];
            return (
              <g key={`start-${p.id}`} opacity={0.45} pointerEvents="none">
                <polyline
                  points={pathPoints(trail)}
                  fill="none"
                  stroke={color}
                  strokeWidth={2}
                  strokeDasharray="3 4"
                />
                <circle
                  cx={p.x * PX_PER_M}
                  cy={p.y * PX_PER_M}
                  r={11}
                  fill="none"
                  stroke={color}
                  strokeWidth={1.5}
                  strokeDasharray="3 3"
                />
              </g>
            );
          })}

        {/* Players */}
        {players.map((p) => {
          const [px, py] = shownAt(p);
          const cx = px * PX_PER_M;
          const cy = py * PX_PER_M;
          const isTarget = mode === "user" && p.id === targetId;
          const sel = selectedId === p.id;
          return (
            <g key={p.id}>
              {/* Direction arrow for offense */}
              {!playing && p.team === "offense" && p.direction !== null && (
                <line
                  x1={cx}
                  y1={cy}
                  x2={cx + Math.cos(p.direction) * 30}
                  y2={cy + Math.sin(p.direction) * 30}
                  stroke={COLORS.target}
                  strokeWidth={3}
                  markerEnd="url(#arrow)"
                />
              )}
              <circle
                cx={cx}
                cy={cy}
                r={12}
                fill={teamColor(p.team, p.is_handler, isTarget)}
                stroke={sel ? COLORS.target : COLORS.ink}
                strokeWidth={sel ? 3 : 1.5}
                style={{ cursor: "grab", touchAction: "none" }}
                onPointerDown={(e) => {
                  e.preventDefault();
                  setPlayKey(null); // touching a player goes back to setup view
                  setSelectedId(p.id);
                  if (e.shiftKey && p.team === "offense") {
                    setDrag({ id: p.id, kind: "direction" });
                  } else {
                    setDrag({ id: p.id, kind: "move" });
                  }
                }}
                onClick={() => {
                  if (mode === "user" && p.team === "offense" && !p.is_handler) {
                    setTargetId(p.id);
                  }
                }}
              />
              <text
                x={cx}
                y={cy + 4}
                textAnchor="middle"
                fontSize={13}
                fontWeight={700}
                fill={p.team === "offense" ? COLORS.ink : "white"}
                fontFamily="Barlow Condensed, sans-serif"
                pointerEvents="none"
              >
                {p.id}
              </text>
            </g>
          );
        })}

        {/* The disc. The path is flat (seen from above), so it grows a little
            mid-flight to hint that it is higher off the ground. At release and
            at the catch it sits at the player's top-right, "in their hand", so
            it doesn't cover their label; mid-flight it is right on the path. */}
        {disc && (
          <g
            transform={`translate(${disc[0] * PX_PER_M + 11 * (1 - Math.sin(Math.PI * t))} ${
              disc[1] * PX_PER_M - 11 * (1 - Math.sin(Math.PI * t))
            }) scale(${1 + 0.45 * Math.sin(Math.PI * t)})`}
            pointerEvents="none"
          >
            <circle r={7} fill="#ffffff" stroke={COLORS.ink} strokeWidth={1.5} />
            <circle r={4} fill="none" stroke="#8aa597" strokeWidth={1} />
          </g>
        )}

        <defs>
          <marker
            id="arrow"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 0 0 L 10 5 L 0 10 z" fill={COLORS.target} />
          </marker>
        </defs>
      </svg>
    </div>
  );
}
