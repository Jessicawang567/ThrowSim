export type Team = "offense" | "defense";

export interface Player {
  id: string;
  team: Team;
  x: number; // meters
  y: number;
  direction: number | null; // radians, offense only
  is_handler: boolean;
}

export interface ThrowOption {
  receiver_id: string;
  catch_x: number;
  catch_y: number;
  flight_time: number;
  receiver_arrival: number;
  defender_arrival: number;
  defender_id: string | null;
  catch_probability: number;
  yards_gained: number;
  expected_value: number;
  throw_type: string; // backhand, flick, hammer, scoober, or an _io / _oi variant
  outcome:
    | "catch"
    | "block"
    | "incomplete"
    | "out_of_bounds"
    | "interception"
    | "callahan";
  flight_path: [number, number][];
  release_delay: number; // seconds the thrower held the disc while the cut developed
  defender_beat: boolean; // the cutter started ahead of their defender along the cut
  into_space: boolean; // a floaty throw led into space for the cutter to run onto
}

export type Scheme = "man" | "zone" | "cup";
export type Force = "flick" | "backhand" | "none";

export interface Wind {
  vx: number;
  vy: number;
  vz: number;
}

export interface SimulateResponse {
  handler_id: string;
  chosen: ThrowOption | null;
  outcome:
    | "catch"
    | "block"
    | "incomplete"
    | "no_throw"
    | "out_of_bounds"
    | "interception"
    | "callahan";
  outcome_detail: string;
  options: ThrowOption[];
  receiver_predicted_positions: Record<string, [number, number]>;
  defender_predicted_positions: Record<string, [number, number]>;
  // Where everyone stands when the disc is released: cutters part-way through
  // their cuts, man defenders shadowing them, zone defenders on their spots.
  release_positions: Record<string, [number, number]>;
  scheme: Scheme;
  stall_count: number;
  force: Force;
}

export const FIELD_LENGTH = 100;
export const FIELD_WIDTH = 37;
export const OFF_ENDZONE_X = 82;
export const DEF_ENDZONE_X = 18;

// A saved play: the setup before the throw, so it can be loaded or shared.
export interface PlaySetup {
  players: Player[];
  scheme: Scheme;
  force: Force;
  wind: Wind;
  stallCount: number;
}

// Mirrors the backend's PlaySummary / PlayOut. JSON has no date type, so
// created_at arrives as text like "2026-12-25T15:11:59".
export interface PlaySummary {
  id: string;
  name: string;
  created_at: string;
}

export interface SavedPlay extends PlaySummary {
  data: PlaySetup;
}
