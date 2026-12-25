import type { Force, Player, PlaySetup, PlaySummary, SavedPlay, Scheme, SimulateResponse, Wind } from "./types";

const BASE =
  ((import.meta as unknown as { env?: { VITE_API_BASE?: string } }).env
    ?.VITE_API_BASE) || "http://localhost:8000";

export async function simulate(
  players: Player[],
  mode: "user" | "ai",
  targetId: string | null,
  scheme: Scheme = "man",
  wind: Wind = { vx: 0, vy: 0, vz: 0 },
  force: Force = "none",
  stallCount: number = 0,
): Promise<SimulateResponse> {
  const res = await fetch(`${BASE}/api/simulate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      players,
      mode,
      target_id: targetId,
      scheme,
      wind,
      force,
      stall_count: stallCount,
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`Simulation failed: ${res.status} ${text}`);
  }
  return res.json();
}

// ---- Saved plays ----

// Throws an Error with the server's message (or a friendly one for 404s), so
// callers can show it as-is.
async function readJson<T>(res: Response, what: string): Promise<T> {
  if (res.status === 404) throw new Error("That play doesn't exist");
  if (!res.ok) throw new Error(`${what} failed: ${res.status} ${await res.text()}`);
  return res.json();
}

export async function savePlay(name: string, data: PlaySetup): Promise<SavedPlay> {
  const res = await fetch(`${BASE}/api/plays`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, data }),
  });
  return readJson(res, "Saving the play");
}

export async function loadPlay(id: string): Promise<SavedPlay> {
  // encodeURIComponent: the id comes from the address bar, so make sure it
  // can only ever be one piece of the path.
  const res = await fetch(`${BASE}/api/plays/${encodeURIComponent(id)}`);
  return readJson(res, "Loading the play");
}

export async function listPlays(): Promise<PlaySummary[]> {
  const res = await fetch(`${BASE}/api/plays`);
  return readJson(res, "Listing plays");
}
