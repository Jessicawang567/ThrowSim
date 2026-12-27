"""
Ultimate Frisbee top-down simulator backend.

Field coordinate system (meters):
  x: 0 .. 100  (length, attack toward x = 100; offense scores in x in [82, 100])
  y: 0 .. 37   (width)
  Defensive end zone:  x in [0, 18]
  Playing field:       x in [18, 82]
  Offensive end zone:  x in [82, 100]

Simulator pipeline
------------------
1. Each offensive player has an initial running direction (unit vector) and runs
   at world-class sprint speed (~7.5 m/s) along that direction.
2. The defender of each offensive player is assumed to be man-marking the
   nearest opposing player; defenders aim toward the receiver's predicted catch
   location at full speed from t=0 (smart, world-class anticipation).
3. For each candidate offensive target, the catch point is found by iterating
   the "lead pass" equation:
       t = distance(handler, lead_point(t)) / disc_speed
   where lead_point(t) = receiver_pos + receiver_vel * t.
4. The defender of the receiver is given the same flight time t to reach that
   point.  If the defender arrives within a small "play on the disc" radius
   before the receiver, it is a D/block; otherwise the receiver catches.
5. AI mode picks the throw maximizing expected gain toward the end zone, with
   a risk penalty for low catch probability (loosely inspired by EPV-style
   throw valuation literature for ultimate).
"""

from __future__ import annotations

import functools
import math
import os
import secrets
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import Play, engine

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
FIELD_LENGTH = 100.0  # meters end-to-end
FIELD_WIDTH = 37.0
OFF_ENDZONE_X = 82.0  # x >= this is offensive end zone
DEF_ENDZONE_X = 18.0
PLAYER_SPEED = 7.5     # m/s, world-class
DISC_SPEED = 22.0      # m/s typical fast throw average (legacy / fallback)
DEFENDER_REACH = 1.2   # meters: how close a defender must be to D the disc
RECEIVER_REACH = 1.5
REACTION_DELAY = 0.15  # seconds defender reaction handicap (world-class but human)
# Defenders don't know the play. Only the one guarding the receiver is watching
# for that throw; everyone else (the mark included) first has to read where the
# disc is going.
READ_DELAY = 0.5
LUNGE_M = 1.0     # a disc within one big step past arm's reach needs no reading: just lunge
BEAT_MIN_P = 0.9  # catch chance when the cutter has their defender beat
DEFAULT_REACH_HEIGHT = 2.4  # m: standing reach (~2.1m) + small jump (~0.3m)
VERTICAL_TOLERANCE = 0.4    # m: how much above reach is still contestable (lay-out)

# Magnus / Robins lateral force coefficient. With Ultimate disc spin rates
# (~10 rev/s -> omega ~ 60 rad/s) and v ~ 20 m/s, a small but non-trivial
# lateral acceleration arises from the spinning boundary layer (Potts &
# Crowther 2002). We model the lateral acceleration as
#     a_magnus = MAGNUS_K * spin_sign * v   (m/s^2 per (m/s))
# acting along the +left-perpendicular of the velocity for spin_sign=+1.
MAGNUS_K = 0.18


# ---------------------------------------------------------------------------
# Throw aerodynamics — 3D flight model
# ---------------------------------------------------------------------------
# Minimal 3-DOF translational state (x, y, z) + (vx, vy, vz), with a scalar
# pitch state theta evolved from an aerodynamic pitching moment and a bank
# state phi that carries the inside-out vs outside-in release roll.
#
# Forces (Hummel 2003, Potts & Crowther 2002 ranges):
#   Lift:   L = 0.5 * rho * v^2 * S * CL(alpha)
#   Drag:   D = drag_k * v^2  (per-throw effective coefficient; CD(alpha)
#                              implicit via the CL-induced drag polar below)
#   Gravity: -g on z
# CL(alpha): linear ramp through zero-lift at alpha ~= -4 deg, slope ~0.04/deg,
# stall at alpha ~= 25 deg with linear post-stall decay (Hummel Fig. 4).
# CD(alpha): CD = (1 + k_i*CL^2) * (drag_k/CD0_ref) -- folded into drag_k so
# the per-throw drag_k still calibrates the cruise drag, and induced drag
# scales with CL(alpha).
# Pitching moment: CM(alpha) = CM_ALPHA * (alpha - alpha_trim) with a small
# CP-CG offset; pitch evolves as dtheta/dt = M(alpha)/Iyy (gyroscopic damping
# folded into the use of Iyy as a first-order rate coefficient).
# Bank precession: dphi/dt = spin_sign * GYRO_GAIN * (alpha - alpha_trim) --
# late fade falls out of the physics rather than a hardcoded t/1.2 ramp.

RHO          = 1.225      # kg/m^3, sea-level air
DISC_MASS    = 0.175      # kg, 175g Ultimate disc
DISC_AREA    = 0.0568     # m^2, planform area (d ~ 0.27 m)
DISC_CHORD   = 0.27       # m, used for pitching moment
GRAV         = 9.81
IYY          = 1.0e-3     # kg*m^2, representative pitch inertia
RELEASE_HEIGHT = 1.5      # m

ALPHA_ZERO_LIFT_DEG = -4.0   # CL=0 here
ALPHA_STALL_DEG     = 25.0
CL_SLOPE_PER_DEG    = 0.04
CL_POST_STALL_DECAY = 0.04   # 1/deg, linear drop past stall

ALPHA_TRIM_DEG      = 5.0    # trim AoA (zero pitching moment)
CM_ALPHA_PER_DEG    = -3.0e-6  # restoring (very small; gyro-stiffened disc)
GYRO_GAIN           = 0.0006   # rad/(s*deg) bank-precession coupling
SPIN_EPS            = 0.05     # avoid /0 when spin magnitude is tiny

# Throwers match power and release angle to the distance: short passes are soft,
# hucks are full power, and the disc is aimed to arrive around chest height.
CATCH_HEIGHT        = 1.4      # m, height the thrower aims to deliver at
MIN_THROW_SPEED     = 10.0     # m/s, softest pass
THROW_SPEED_PER_M   = 0.4      # (m/s) added per metre of distance
AOA_SEARCH_DEG      = (-10.0, 12.0)  # release angles a thrower can use

# Receiver acceleration model: world-class sprinters reach ~7.5 m/s top speed
# in ~1.5 s from rest, giving ~5 m/s^2 effective accel. A direction-change cut
# costs a small replant time (~0.25 s) per radian of heading change.
DEFAULT_ACCEL = 5.0  # m/s^2
DIR_CHANGE_PENALTY_S_PER_RAD = 0.25 / math.pi * math.pi  # = 0.25 s per rad


def _standing_run_time(distance: float, top_speed: float, accel: float) -> float:
    """Seconds to run `distance` from standing, with v(t) = min(a*t, vmax)."""
    if distance <= 0.0:
        return 0.0
    t_to_top = top_speed / max(accel, 1e-6)
    d_to_top = 0.5 * accel * t_to_top * t_to_top
    if distance <= d_to_top:
        return math.sqrt(2.0 * distance / accel)
    return t_to_top + (distance - d_to_top) / top_speed


def distance_covered(t: float, top_speed: float, accel: float, head_start: float = 0.0) -> float:
    """Metres run in the next t seconds by someone who has already been
    sprinting for `head_start` seconds (0 = standing start)."""
    def from_standing(tt: float) -> float:
        if tt <= 0.0:
            return 0.0
        t_to_top = top_speed / max(accel, 1e-6)
        if tt <= t_to_top:
            return 0.5 * accel * tt * tt
        return 0.5 * accel * t_to_top * t_to_top + top_speed * (tt - t_to_top)

    if t <= 0.0:
        return 0.0
    return from_standing(head_start + t) - from_standing(head_start)


def receiver_run_time(distance: float, top_speed: float, accel: float,
                      dir_change_rad: float = 0.0, head_start: float = 0.0) -> float:
    """Time to cover `distance` with accel-then-top-speed kinematics, plus a
    direction-change replant penalty proportional to heading change.
    `head_start` is how long they have already been sprinting this way: a
    runner already at speed covers the distance sooner."""
    already = distance_covered(head_start, top_speed, accel)
    t = _standing_run_time(distance + already, top_speed, accel) - head_start
    return max(0.0, t) + DIR_CHANGE_PENALTY_S_PER_RAD * abs(dir_change_rad)


def receiver_position_at(px: float, py: float, dirx: float, diry: float,
                         t: float, top_speed: float, accel: float,
                         head_start: float = 0.0) -> Tuple[float, float]:
    """Position after t more seconds running in unit direction (dirx, diry)."""
    d = distance_covered(t, top_speed, accel, head_start)
    return px + dirx * d, py + diry * d


MOMENTUM_MAX_TURN = math.pi / 4  # keep your speed only if the new run is within 45 deg


def momentum(p: "Player", tx: float, ty: float) -> float:
    """Head start (seconds of sprinting) that player p keeps when running to
    (tx, ty): all of it if that is roughly the way they are already running,
    none if they have to change direction sharply."""
    if p.head_start <= 0.0 or p.direction is None:
        return 0.0
    if math.hypot(tx - p.x, ty - p.y) < 1e-6:
        return p.head_start
    new = math.atan2(ty - p.y, tx - p.x)
    turn = abs((new - p.direction + math.pi) % (2 * math.pi) - math.pi)
    return p.head_start if turn <= MOMENTUM_MAX_TURN else 0.0


def cl_of_alpha(alpha_deg: float) -> float:
    """Lift coefficient: linear from zero-lift to stall, linear decay after."""
    if alpha_deg <= ALPHA_STALL_DEG:
        return CL_SLOPE_PER_DEG * (alpha_deg - ALPHA_ZERO_LIFT_DEG)
    cl_peak = CL_SLOPE_PER_DEG * (ALPHA_STALL_DEG - ALPHA_ZERO_LIFT_DEG)
    return max(0.0, cl_peak * (1.0 - CL_POST_STALL_DECAY * (alpha_deg - ALPHA_STALL_DEG)))


class ThrowType(str, Enum):
    backhand = "backhand"
    flick = "flick"
    hammer = "hammer"
    scoober = "scoober"
    backhand_io = "backhand_io"  # inside-out release (negative bank for RHBH)
    backhand_oi = "backhand_oi"  # outside-in release (positive bank for RHBH)
    flick_io = "flick_io"
    flick_oi = "flick_oi"


# spin_sign: +1 = RHBH spin (clockwise viewed from above), -1 = flick spin.
# bank_deg: release roll angle phi about the velocity axis. Sign convention:
#   positive bank tilts lift toward the spin's natural fade direction
#   (OI: curve in same direction as fade -> exaggerated late fade)
#   negative bank tilts lift opposite spin's fade (IO: hyzer-flip / S-curve)
# aoa_deg: release pitch angle (initial theta).
THROW_PARAMS: dict = {
    ThrowType.backhand: {
        "release_speed": 24.0, "spin_sign": +1.0,
        "aoa_deg": 6.0, "bank_deg": 0.0, "drag_k": 0.0055,
    },
    ThrowType.flick: {
        "release_speed": 22.5, "spin_sign": -1.0,
        "aoa_deg": 7.0, "bank_deg": 0.0, "drag_k": 0.0065,
    },
    ThrowType.hammer: {
        "release_speed": 19.5, "spin_sign": +1.0,
        "aoa_deg": 12.0, "bank_deg": 15.0, "drag_k": 0.0090,
    },
    ThrowType.scoober: {
        "release_speed": 17.5, "spin_sign": -1.0,
        "aoa_deg": 10.0, "bank_deg": 15.0, "drag_k": 0.0085,
    },
    ThrowType.backhand_io: {
        "release_speed": 24.0, "spin_sign": +1.0,
        "aoa_deg": 6.0, "bank_deg": -8.0, "drag_k": 0.0055,
    },
    ThrowType.backhand_oi: {
        "release_speed": 24.0, "spin_sign": +1.0,
        "aoa_deg": 6.0, "bank_deg": +8.0, "drag_k": 0.0055,
    },
    ThrowType.flick_io: {
        "release_speed": 22.5, "spin_sign": -1.0,
        "aoa_deg": 7.0, "bank_deg": -8.0, "drag_k": 0.0065,
    },
    ThrowType.flick_oi: {
        "release_speed": 22.5, "spin_sign": -1.0,
        "aoa_deg": 7.0, "bank_deg": +8.0, "drag_k": 0.0065,
    },
}


def integrate_flight_3d(
    handler_x: float,
    handler_y: float,
    aim_x: float,
    aim_y: float,
    throw: ThrowType,
    dt: float = 0.02,
    max_t: float = 8.0,
    wind: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    speed: Optional[float] = None,
    aoa_deg: Optional[float] = None,
) -> Tuple[float, float, float, float, List[Tuple[float, float, float]]]:
    """3-DOF translational integrator with pitch/bank evolution.

    Returns (end_x, end_y, end_z, flight_time, samples_3d). Samples include z
    so downstream contest logic can use disc height vs defender reach.
    Termination: horizontal distance along the initial heading reaches dist0,
    OR the disc hits the ground (z <= 0), OR max_t expires.

    `wind` is the ambient wind velocity vector (vx, vy, vz) in m/s; aerodynamic
    forces (drag, lift, Magnus) are computed using the disc's velocity relative
    to this wind so that headwinds slow the disc, tailwinds extend flight, and
    cross-winds push the path laterally.

    `speed` and `aoa_deg` override the throw type's release speed and pitch.
    """
    params = THROW_PARAMS[throw]
    v0       = float(params["release_speed"] if speed is None else speed)
    spin     = float(params["spin_sign"])
    drag_k   = float(params["drag_k"])
    theta    = math.radians(float(params["aoa_deg"] if aoa_deg is None else aoa_deg))  # pitch
    phi      = math.radians(float(params["bank_deg"]))  # bank (release roll)
    wvx, wvy, wvz = wind

    dx = aim_x - handler_x
    dy = aim_y - handler_y
    dist0 = math.hypot(dx, dy)
    if dist0 < 1e-6:
        return handler_x, handler_y, RELEASE_HEIGHT, 0.0, [(handler_x, handler_y, RELEASE_HEIGHT)]
    hx, hy = dx / dist0, dy / dist0  # initial horizontal heading

    # Initial velocity: aim flat in the horizontal plane with the release pitch
    # already absorbed in theta. (gamma0 = 0  => alpha0 = theta.)
    x, y, z = handler_x, handler_y, RELEASE_HEIGHT
    vx = v0 * hx
    vy = v0 * hy
    vz = 0.0

    samples: List[Tuple[float, float, float]] = [(x, y, z)]
    t = 0.0
    travelled = 0.0
    while t < max_t and travelled < dist0:
        # Disc velocity RELATIVE TO WIND drives aerodynamic forces.
        rvx, rvy, rvz = vx - wvx, vy - wvy, vz - wvz
        v = math.sqrt(rvx * rvx + rvy * rvy + rvz * rvz)
        v_h = math.sqrt(rvx * rvx + rvy * rvy)
        if v < 1.0:
            break
        gamma = math.atan2(rvz, v_h)  # flight-path angle (relative-wind frame)
        alpha = theta - gamma         # angle of attack (rad)
        alpha_deg = math.degrees(alpha)
        CL = cl_of_alpha(alpha_deg)

        # Unit vectors (relative wind)
        vhx, vhy, vhz = rvx / v, rvy / v, rvz / v
        if v_h > 1e-6:
            hxv, hyv = rvx / v_h, rvy / v_h
        else:
            hxv, hyv = hx, hy
        # Left-perpendicular horizontal (lateral lift axis at zero bank)
        plx, ply = -hyv, hxv
        # In-plane lift axis (perpendicular to v, in vertical plane of flight):
        sg, cg = math.sin(gamma), math.cos(gamma)
        Lvx, Lvy, Lvz = -hxv * sg, -hyv * sg, cg

        # Lift acceleration magnitude
        q = 0.5 * RHO * v * v
        lift_acc = q * DISC_AREA * CL / DISC_MASS
        # Drag: existing v^2 drag with CD(alpha) shape via induced-drag polar
        cd_shape = 1.0 + 1.2 * CL * CL
        drag_acc = drag_k * v * v * cd_shape

        # Apply bank phi: lift rotates about velocity axis. spin_sign sets the
        # chirality so that for RHBH (spin=+1) +bank pushes lift toward natural
        # fade direction (left for an RHBH = +plx direction).
        cphi, sphi = math.cos(phi), math.sin(phi)
        lat = spin * sphi
        Lx = lift_acc * (cphi * Lvx + lat * plx)
        Ly = lift_acc * (cphi * Lvy + lat * ply)
        Lz = lift_acc * (cphi * Lvz)

        # Magnus / Robins lateral force from spin — INDEPENDENT of bank.
        # A flat (bank=0) throw still curves with spin: acts along the
        # left-perpendicular for spin_sign=+1 (RHBH fades left).
        magnus_acc = MAGNUS_K * spin * v
        Mx = magnus_acc * plx
        My = magnus_acc * ply

        ax = -drag_acc * vhx + Lx + Mx
        ay = -drag_acc * vhy + Ly + My
        az = -drag_acc * vhz + Lz - GRAV

        vx += ax * dt; vy += ay * dt; vz += az * dt
        x  += vx * dt; y  += vy * dt; z  += vz * dt

        # Pitching moment -> pitch evolution (instructions: dtheta/dt = M/Iyy)
        Cm = CM_ALPHA_PER_DEG * (alpha_deg - ALPHA_TRIM_DEG)
        M_pitch = q * DISC_AREA * DISC_CHORD * Cm
        theta += (M_pitch / IYY) * dt
        # Gyroscopic precession couples pitch moment into bank evolution;
        # this is what produces the late-flight lateral fade naturally.
        # Gyroscopic precession rate scales as 1/spin (higher spin -> straighter).
        # Sign comes from spin direction; magnitude divides by |spin|.
        spin_mag = max(abs(spin), SPIN_EPS)
        phi += math.copysign(1.0, spin) * GYRO_GAIN * (alpha_deg - ALPHA_TRIM_DEG) / spin_mag * dt

        t += dt
        travelled = (x - handler_x) * hx + (y - handler_y) * hy
        samples.append((x, y, z))

        if z <= 0.0:
            break

    return x, y, z, t, samples


def release_speed_for(throw: ThrowType, distance: float) -> float:
    """Release speed for a pass of `distance`, capped at the throw's maximum."""
    return min(
        float(THROW_PARAMS[throw]["release_speed"]),
        MIN_THROW_SPEED + THROW_SPEED_PER_M * distance,
    )


def throw_to_point(
    handler_x: float,
    handler_y: float,
    aim_x: float,
    aim_y: float,
    throw: ThrowType,
    wind: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    speed: Optional[float] = None,
    aoa_range: Tuple[float, float] = None,
    dt: float = 0.02,
    steps: int = 10,
) -> Tuple[float, float, float, float, List[Tuple[float, float, float]]]:
    """Fly a throw at the speed and release angle that bring the disc to the aim
    point near CATCH_HEIGHT. If no angle works (too far, too much wind), the
    closest attempt is returned and may land short or arrive too high.
    `speed` overrides the usual power for this distance (used for floaty
    hucks). Same return value as integrate_flight_3d."""
    if speed is None:
        speed = release_speed_for(throw, math.hypot(aim_x - handler_x, aim_y - handler_y))
    lo, hi = aoa_range or AOA_SEARCH_DEG
    # Arrival height rises with release angle, so bisect on the angle.
    for _ in range(steps):
        mid = 0.5 * (lo + hi)
        flight = integrate_flight_3d(handler_x, handler_y, aim_x, aim_y, throw, dt=dt,
                                     wind=wind, speed=speed, aoa_deg=mid)
        # A throw that sinks to the grass mid-flight and lifts back up isn't a
        # real throw (and anyone nearby could pick it off): treat it as too low.
        too_low = flight[2] < CATCH_HEIGHT or _skims_grass(flight[4])
        if not too_low and flight[2] - CATCH_HEIGHT < 0.05:
            break
        if too_low:
            lo = mid
        else:
            hi = mid
    return flight


MIN_MIDFLIGHT_HEIGHT = 1.0  # m: a real throw stays at least this high until it comes down


def _skims_grass(samples: List[Tuple[float, float, float]]) -> bool:
    """True if the disc drops below MIN_MIDFLIGHT_HEIGHT before the last fifth
    of its flight (where it is coming down to the catcher)."""
    cut = int(len(samples) * 0.8)
    return any(z < MIN_MIDFLIGHT_HEIGHT for _, _, z in samples[:cut])


# Back-compat wrappers — both names route to the 3D integrator so that
# existing call sites (find_catch_point, evaluate_throw) work unchanged.
def integrate_flight(handler_x, handler_y, aim_x, aim_y, throw, dt=0.02, max_t=8.0, wind=(0.0, 0.0, 0.0)):
    return integrate_flight_3d(handler_x, handler_y, aim_x, aim_y, throw, dt, max_t, wind)


def integrate_with_lateral_velocity(handler_x, handler_y, aim_x, aim_y, throw, dt=0.02, max_t=8.0, wind=(0.0, 0.0, 0.0)):
    return integrate_flight_3d(handler_x, handler_y, aim_x, aim_y, throw, dt, max_t, wind)


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------
class Player(BaseModel):
    id: str
    team: Literal["offense", "defense"]
    x: float
    y: float
    # Direction in radians (math convention); None for defense (AI controls them)
    direction: Optional[float] = None
    is_handler: bool = False
    # Vertical reach height in meters: standing reach + max jump (3D contest).
    # World-class ultimate players ~2.4 m; user-adjustable per player.
    reach_height: float = Field(default=DEFAULT_REACH_HEIGHT, ge=1.5, le=3.5)
    # Sprint acceleration (m/s^2) to top speed — used for accel-then-top-speed
    # receiver kinematics; world-class default ~5 m/s^2.
    accel: float = Field(default=DEFAULT_ACCEL, ge=1.0, le=12.0)
    # Seconds this player has already been sprinting in `direction` (set by
    # the simulator when the thrower waits; the app never sends it).
    head_start: float = Field(default=0.0, ge=0.0)


class WindVec(BaseModel):
    vx: float = 0.0
    vy: float = 0.0
    vz: float = 0.0


class SimulateRequest(BaseModel):
    players: List[Player]
    mode: Literal["user", "ai"] = "ai"
    target_id: Optional[str] = None  # required when mode == "user"
    disc_speed: float = Field(default=DISC_SPEED, ge=5.0, le=40.0)
    player_speed: float = Field(default=PLAYER_SPEED, ge=2.0, le=12.0)
    scheme: Literal["man", "zone", "cup"] = "man"
    # Ambient wind vector in m/s. vx along field length (positive = tailwind
    # toward attacking endzone), vy across field width, vz vertical.
    wind: WindVec = Field(default_factory=WindVec)
    # Marker force: which side the mark is taking away. 'flick' forces a flick,
    # and 'backhand' forces a backhand.
    force: Literal["flick", "backhand", "none"] = "none"
    # Stall count carried across simulations. Advances by ~stall_advance each
    # play; resets to 0 on a completion in the response.
    stall_count: float = Field(default=0.0, ge=0.0, le=10.0)


class ThrowOption(BaseModel):
    receiver_id: str
    catch_x: float
    catch_y: float
    flight_time: float
    receiver_arrival: float
    defender_arrival: float
    defender_id: Optional[str]
    catch_probability: float
    yards_gained: float
    expected_value: float
    throw_type: Literal[
        "backhand", "flick", "hammer", "scoober",
        "backhand_io", "backhand_oi", "flick_io", "flick_oi",
    ] = "backhand"
    outcome: Literal[
        "catch", "block", "incomplete", "out_of_bounds", "interception", "callahan"
    ] = "catch"
    flight_path: List[List[float]] = []
    # Seconds the thrower held the disc while the cuts developed.
    release_delay: float = 0.0
    # The cutter started ahead of their defender along the cut (see BEAT_MIN_P).
    defender_beat: bool = False
    # A floaty throw led into space ahead of the cutter, not the fastest throw.
    into_space: bool = False


class SimulateResponse(BaseModel):
    handler_id: str
    chosen: Optional[ThrowOption]
    outcome: Literal[
        "catch",
        "block",
        "incomplete",
        "no_throw",
        "out_of_bounds",
        "interception",
        "callahan",
    ]
    outcome_detail: str
    options: List[ThrowOption]
    receiver_predicted_positions: dict  # id -> (x, y) at chosen flight time
    defender_predicted_positions: dict
    # Where everyone stands when the disc is released: cutters part-way through
    # their cuts, man defenders shadowing them, zone defenders on their spots.
    release_positions: dict = {}
    scheme: Literal["man", "zone", "cup"] = "man"
    stall_count: float = 0.0
    force: Literal["flick", "backhand", "none"] = "none"


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------
def dist(ax: float, ay: float, bx: float, by: float) -> float:
    return math.hypot(ax - bx, ay - by)


def clamp_to_field(x: float, y: float) -> Tuple[float, float]:
    return max(0.0, min(FIELD_LENGTH, x)), max(0.0, min(FIELD_WIDTH, y))


def assign_defenders(
    players: List[Player], scheme: str = "man", handler: Optional[Player] = None
) -> dict:
    """Defensive assignment by scheme.

    - "man":  greedy nearest-defender-to-offense pairing (returns off_id -> def_id).
    - "zone": partition the field into 4 regions; the closest defender to each
              region's centroid is anchored there. Remaining defenders fall back
              on nearest-offense pairing. Returns off_id -> def_id where the
              receiver's covering defender is the one whose anchor (zone
              centroid OR matched receiver) is closest to that receiver.
    - "cup":  3 defenders form a cup around the thrower at fixed offsets, the
              rest form a downfield wall; receivers are then matched to the
              nearest remaining defender (anchor positions used as virtual
              defenders for distance computation when answering "who guards
              receiver X").

    The returned mapping is consumed by evaluate_throw / predicted-position
    code; for zone/cup we additionally stash the defender anchor points on a
    module-level dict so the integrator can use them instead of the raw
    player coordinates (defenders move from their assigned anchor).
    """
    offense = [p for p in players if p.team == "offense"]
    defense = [p for p in players if p.team == "defense"]
    if not defense:
        return {}

    if scheme == "man" or handler is None:
        pairs = []
        for d in defense:
            for o in offense:
                pairs.append((dist(d.x, d.y, o.x, o.y), d.id, o.id))
        pairs.sort()
        assigned_def, assigned_off, mapping = set(), set(), {}
        for _, d_id, o_id in pairs:
            if d_id in assigned_def or o_id in assigned_off:
                continue
            assigned_def.add(d_id)
            assigned_off.add(o_id)
            mapping[o_id] = d_id
        return mapping

    if scheme == "zone":
        # 4 quadrant-ish regions of the downfield half: shallow-left,
        # shallow-right, deep-left, deep-right (relative to thrower).
        zones = [
            ((handler.x + OFF_ENDZONE_X) * 0.5, FIELD_WIDTH * 0.25),  # shallow L
            ((handler.x + OFF_ENDZONE_X) * 0.5, FIELD_WIDTH * 0.75),  # shallow R
            ((OFF_ENDZONE_X + FIELD_LENGTH) * 0.5, FIELD_WIDTH * 0.25),  # deep L
            ((OFF_ENDZONE_X + FIELD_LENGTH) * 0.5, FIELD_WIDTH * 0.75),  # deep R
        ]
        anchors: dict = {}  # def_id -> (x, y)
        pairs = sorted(
            ((dist(d.x, d.y, zx, zy), d.id, (zx, zy)) for d in defense for zx, zy in zones)
        )
        used_def = set()
        used_zone = set()
        for _, d_id, (zx, zy) in pairs:
            if d_id in used_def or (zx, zy) in used_zone:
                continue
            used_def.add(d_id)
            used_zone.add((zx, zy))
            anchors[d_id] = (zx, zy)
        # remaining defenders sit on their own positions
        for d in defense:
            if d.id not in anchors:
                anchors[d.id] = (d.x, d.y)
        # match each offensive receiver to the defender whose anchor is closest
        mapping = {}
        for o in offense:
            best_d = min(
                anchors.items(), key=lambda kv: dist(o.x, o.y, kv[1][0], kv[1][1])
            )[0]
            mapping[o.id] = best_d
        _ANCHORS[scheme] = anchors
        return mapping

    if scheme == "cup":
        # Zone defense: the 3 defenders nearest the thrower form a cup and stay
        # on the handler. The other 4 each own an area (left wing, right wing,
        # middle-middle, deep) and guard whoever is in it, handing cutters off
        # as they cross from one area to the next.
        offsets = [(2.5, 0.0), (1.5, 2.5), (1.5, -2.5)]
        anchors: dict = {}
        sorted_def = sorted(defense, key=lambda d: dist(d.x, d.y, handler.x, handler.y))
        cup = sorted_def[:3]
        for d, (ox, oy) in zip(cup, offsets):
            anchors[d.id] = clamp_to_field(handler.x + ox, handler.y + oy)

        layout = zone_layout(handler)
        pairs = sorted(
            (dist(d.x, d.y, *home), d.id, name)
            for d in sorted_def[3:] for name, (_, home) in layout.items()
        )
        areas: dict = {}  # def_id -> (x0, x1, y0, y1)
        used_def, used_area = set(), set()
        for _, d_id, name in pairs:
            if d_id in used_def or name in used_area:
                continue
            used_def.add(d_id)
            used_area.add(name)
            areas[d_id] = layout[name][0]
            anchors[d_id] = layout[name][1]
        for d in sorted_def[3:]:  # more than 4 left over: they just hold
            anchors.setdefault(d.id, (d.x, d.y))

        _ANCHORS[scheme] = anchors
        _ZONE.clear()
        _ZONE.update({"cup": [d.id for d in cup], "areas": areas, "homes": anchors})
        return {o.id: zone_owner(o.x, o.y) for o in offense}

    return {}


# anchor cache keyed by scheme; populated by assign_defenders
_ANCHORS: dict = {"man": {}, "zone": {}, "cup": {}}
# Zone ("cup" scheme) layout for the current simulation: cup ids, each zone
# defender's area, and everyone's home spot. Populated by assign_defenders.
_ZONE: dict = {"cup": [], "areas": {}, "homes": {}}

ZONE_SHALLOW = 20.0  # metres downfield of the thrower covered by wings and middle


def zone_layout(handler: Player) -> dict:
    """The four zone areas as name -> ((x0, x1, y0, y1), home spot)."""
    near = min(handler.x + 3.0, FIELD_LENGTH - 2.0)          # just past the cup
    mid = min(handler.x + ZONE_SHALLOW, FIELD_LENGTH - 1.0)  # shallow/deep line
    w1, w2 = FIELD_WIDTH * 0.3, FIELD_WIDTH * 0.7
    home_x = (near + mid) / 2
    deep_x = min(mid + 15.0, FIELD_LENGTH - 3.0)
    return {
        "deep": ((mid, FIELD_LENGTH, 0.0, FIELD_WIDTH), (deep_x, FIELD_WIDTH / 2)),
        "middle": ((near, mid, w1, w2), (home_x, FIELD_WIDTH / 2)),
        "left wing": ((near, mid, 0.0, w1), (home_x, FIELD_WIDTH * 0.15)),
        "right wing": ((near, mid, w2, FIELD_WIDTH), (home_x, FIELD_WIDTH * 0.85)),
    }


def _inside(rect, x: float, y: float) -> bool:
    x0, x1, y0, y1 = rect
    return x0 <= x <= x1 and y0 <= y <= y1


def zone_owner(x: float, y: float) -> str:
    """Which zone defender is responsible for the spot (x, y): whoever owns
    the area it is in; elsewhere (around the thrower, or an empty area) the
    defender whose home spot is nearest."""
    for d_id, rect in _ZONE["areas"].items():
        if _inside(rect, x, y):
            return d_id
    return min(_ZONE["homes"].items(), key=lambda kv: dist(x, y, *kv[1]))[0]


def zone_target(d_id: str, cutters: List[Tuple[float, float]]) -> Tuple[float, float]:
    """Where a zone defender wants to be: on the cutter in their area nearest
    their home spot (but never outside the area), or back home if it's empty."""
    home = _ZONE["homes"][d_id]
    rect = _ZONE["areas"].get(d_id)
    if rect is None:
        return home
    mine = [c for c in cutters if _inside(rect, *c)]
    if not mine:
        return home
    cx, cy = min(mine, key=lambda c: dist(c[0], c[1], *home))
    x0, x1, y0, y1 = rect
    return min(max(cx, x0), x1), min(max(cy, y0), y1)


def best_throw_type(handler: Player, target_x: float, target_y: float) -> ThrowType:
    """Heuristic AI choice of throw type, including IO / OI release rolls.

    Long downfield = backhand/flick (IO for hyzer-flip when target is on the
    same side as natural fade so the curve straightens; OI when the target is
    on the break side so the curve doubles down). Short cross-field break =
    hammer/scoober.
    """
    dx = target_x - handler.x
    dy = target_y - handler.y
    d = math.hypot(dx, dy)
    if d > 30.0:
        # Long: pick handedness, then IO/OI depending on cross-field component.
        # RHBH (backhand, spin+1) naturally fades toward +y (left), flick (-1)
        # fades toward -y (right). IO ~ release-roll opposite spin's fade, OI
        # ~ release-roll with spin's fade.
        if dy < 0:  # break-side flick OR backhand-OI territory
            # strong cross to -y: flick straight, or OI for a curling backhand
            if abs(dy) > 12.0:
                return ThrowType.backhand_oi
            return ThrowType.flick
        else:
            if abs(dy) > 12.0:
                return ThrowType.flick_oi
            # gentle open-side: a hyzer-flip IO backhand carries flatter
            return ThrowType.backhand_io if d > 45.0 else ThrowType.backhand
    if abs(dy) > 8.0 and d < 25.0:
        return ThrowType.hammer if dy > 0 else ThrowType.scoober
    return ThrowType.backhand


def find_catch_point(
    handler: Player,
    receiver: Player,
    player_speed: float,
    throw: ThrowType,
    wind: Tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Tuple[float, float, float, float, List[Tuple[float, float, float]]]:
    """Cached front for _find_catch_point: the same throw comes up many times
    in one simulate (a receiver standing still looks the same at every hold)."""
    return _find_catch_point_cached(
        handler.x, handler.y, receiver.x, receiver.y, receiver.direction,
        receiver.head_start, getattr(receiver, "accel", DEFAULT_ACCEL),
        player_speed, throw, tuple(wind),
    )


@functools.lru_cache(maxsize=4096)
def _find_catch_point_cached(hx, hy, rx0, ry0, direction, head_start, accel,
                             player_speed, throw, wind):
    handler = Player(id="_h", team="offense", x=hx, y=hy)
    receiver = Player(id="_r", team="offense", x=rx0, y=ry0, direction=direction,
                      head_start=head_start, accel=accel)
    return _find_catch_point(handler, receiver, player_speed, throw, wind)


def _find_catch_point(
    handler: Player,
    receiver: Player,
    player_speed: float,
    throw: ThrowType,
    wind: Tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Tuple[float, float, float, float, List[Tuple[float, float, float]]]:
    """Iteratively solve the lead-pass equation with the time-stepped
    integrator. We pick an aim point, integrate the flight, then the catch
    point is the integrator's endpoint (which includes lateral curvature).
    The aim is shifted to cancel the predicted curvature so that the disc
    actually arrives at the lead point.
    Returns (catch_x, catch_y, catch_z, flight_time, samples_3d)."""
    if receiver.direction is None:
        dirx, diry = 0.0, 0.0
    else:
        dirx = math.cos(receiver.direction)
        diry = math.sin(receiver.direction)
    accel = getattr(receiver, "accel", DEFAULT_ACCEL)

    rx, ry = receiver.x, receiver.y

    # initial guess: aim at receiver, no lead
    aim_x, aim_y = rx, ry
    end_x, end_y, end_z, t, samples = throw_to_point(
        handler.x, handler.y, aim_x, aim_y, throw, wind=wind
    )
    for _ in range(8):
        lead_x, lead_y = receiver_position_at(
            rx, ry, dirx, diry, t, player_speed, accel, receiver.head_start
        )
        lead_x, lead_y = clamp_to_field(lead_x, lead_y)
        # correct aim by the curvature offset (lead - end)
        aim_x += lead_x - end_x
        aim_y += lead_y - end_y
        end_x, end_y, end_z, t, samples = throw_to_point(
            handler.x, handler.y, aim_x, aim_y, throw, wind=wind
        )
        if abs(end_x - lead_x) < 0.1 and abs(end_y - lead_y) < 0.1:
            break
    return end_x, end_y, end_z, t, samples


# Throwing into space: instead of the fastest throw to where the cutter will be,
# the thrower can float a slower, higher throw further ahead so the cutter runs
# onto it (a huck to someone taking off from the back of the stack).
LEAD_EXTRA_S = (1.0, 2.2)       # extra hang time tried on top of the fast throw
MAX_FLIGHT_S = 5.5
LEAD_AOA_DEG = (-10.0, 16.0)    # a floaty throw may go up at a steeper angle
LEAD_MISS_M = 1.5               # how close to the spot a lead throw must arrive


def _aimed_flight(handler: Player, px: float, py: float, throw: ThrowType,
                  wind, speed: float, dt: float, steps: int, aim=None):
    """A throw at `speed` that lands at (px, py), correcting the aim for the
    curve. Returns (flight or None if it can't get there catchable, aim used).
    Passing the aim from a similar throw saves most of the correcting."""
    aim_x, aim_y = aim or (px, py)
    for _ in range(3):
        fl = throw_to_point(handler.x, handler.y, aim_x, aim_y, throw, wind=wind,
                            speed=speed, aoa_range=LEAD_AOA_DEG, dt=dt, steps=steps)
        ex, ey = fl[0], fl[1]
        if math.hypot(ex - px, ey - py) < LEAD_MISS_M * 0.5:
            break
        aim_x += px - ex
        aim_y += py - ey
    ex, ey, ez = fl[0], fl[1], fl[2]
    if math.hypot(ex - px, ey - py) > LEAD_MISS_M or not (0.3 < ez <= DEFAULT_REACH_HEIGHT):
        return None, (aim_x, aim_y)
    return fl, (aim_x, aim_y)


def lead_throw(handler: Player, px: float, py: float, t_target: float, throw: ThrowType,
               wind=(0.0, 0.0, 0.0)):
    """The slowest-needed throw that reaches (px, py) at catch height in about
    `t_target` seconds, or None if no throw of this type can do it."""
    lo = MIN_THROW_SPEED
    hi = float(THROW_PARAMS[throw]["release_speed"])
    best_speed, best_aim, aim = None, None, None
    # Flight time goes down as speed goes up, so bisect on the speed. A coarse
    # time step keeps the search quick; the final flight is flown at full detail.
    for _ in range(4):
        mid = 0.5 * (lo + hi)
        fl, aim = _aimed_flight(handler, px, py, throw, wind, mid, dt=0.05, steps=6, aim=aim)
        if fl is None or fl[3] > t_target:
            lo = mid  # can't reach it, or gets there late: throw harder
        else:
            hi, best_speed, best_aim = mid, mid, aim
    if best_speed is None:
        return None
    return _aimed_flight(handler, px, py, throw, wind, best_speed, dt=0.02, steps=10,
                         aim=best_aim)[0]


def catch_probability(
    receiver_arrival: float,
    defender_arrival: float,
    receiver_reach_time: float,
) -> float:
    """Smooth logistic of the time-margin between defender and receiver
    arriving at the catch point. Positive margin => defender late => high P."""
    margin = defender_arrival - receiver_arrival
    # also penalize if receiver itself can't make it before disc lands
    if receiver_reach_time > receiver_arrival + 0.4:
        return 0.05
    # logistic centered at 0.0s margin, scale 0.35s
    return 1.0 / (1.0 + math.exp(-margin / 0.35))


def _defender_intercept(
    defender: Player,
    samples: List[Tuple[float, float, float]],
    dt: float,
    player_speed: float,
    reaction: float = REACTION_DELAY,
    ahead_of=None,
) -> Optional[Tuple[int, float, Tuple[float, float, float]]]:
    """Walk the disc path and check whether the defender can physically reach
    any point on the path BEFORE the disc passes that point, AND the disc is
    within the defender's vertical reach. Returns (sample_index, time, point).
    `reaction` is how long they take to start moving after the release.
    `ahead_of` = (x, y, ux, uy): a cutter who has this defender beat. Path
    points ahead of that cutter along their cut are out of the defender's reach.
    """
    reach = getattr(defender, "reach_height", DEFAULT_REACH_HEIGHT)
    accel = getattr(defender, "accel", DEFAULT_ACCEL)
    for i, (px, py, pz) in enumerate(samples):
        t_disc = i * dt
        if ahead_of is not None:
            ax, ay, ux, uy = ahead_of
            if (px - ax) * ux + (py - ay) * uy > 0.0:
                continue
        d_dist = dist(defender.x, defender.y, px, py)
        # Same rule as everyone else: react late, then sprint from standing.
        # They only need to get within arm's reach of the disc, not onto it.
        run = max(0.0, d_dist - DEFENDER_REACH)
        # Already within arm's reach (a hand block on the release, or standing
        # in the lane): no need to read the throw, the disc comes to them.
        if run <= 0.0:
            t_def = 0.0
        else:
            t_def = (
                receiver_run_time(run, player_speed, accel, head_start=momentum(defender, px, py))
                + (REACTION_DELAY if run <= LUNGE_M else reaction)
            )
        # vertical contestability: disc must be within reach + small tolerance
        if pz > reach + VERTICAL_TOLERANCE:
            continue
        if t_def <= t_disc and t_disc > 0.05:
            return (i, t_disc, (px, py, pz))
    return None


def evaluate_throw(
    handler: Player,
    receiver: Player,
    defender: Optional[Player],
    all_defenders: List[Player],
    player_speed: float,
    throw: ThrowType,
    wind: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    flight=None,
    beaten: bool = False,
) -> ThrowOption:
    """Score one throw. `flight` is a ready-made throw (a floaty lead pass);
    without it the fastest throw to the cutter is used. `beaten` means the
    cutter started ahead of `defender` along their cut."""
    if flight is None:
        flight = find_catch_point(handler, receiver, player_speed, throw, wind=wind)
    cx, cy, cz, flight_time, samples = flight
    dt_sample = 0.02

    receiver_run_dist = dist(receiver.x, receiver.y, cx, cy)
    # Direction-change penalty: angle between current cut and vector to catch.
    dir_change = 0.0
    if receiver.direction is not None and receiver_run_dist > 1e-3:
        cur = receiver.direction
        new = math.atan2(cy - receiver.y, cx - receiver.x)
        diff = (new - cur + math.pi) % (2 * math.pi) - math.pi
        dir_change = abs(diff)
    rx_accel = getattr(receiver, "accel", DEFAULT_ACCEL)
    receiver_reach_time = receiver_run_time(
        receiver_run_dist, player_speed, rx_accel, dir_change,
        head_start=momentum(receiver, cx, cy),
    )
    receiver_arrival = max(flight_time, receiver_reach_time)

    # 3D contest: if disc is above receiver's reach (even laying out), they
    # can't make the play in time.
    rec_reach = getattr(receiver, "reach_height", DEFAULT_REACH_HEIGHT)
    receiver_can_reach_height = cz <= rec_reach + VERTICAL_TOLERANCE
    # The receiver needs the disc off the ground, within reach, and in time
    # (same 0.4 s allowance as catch_probability).
    receiver_can_play = (
        cz > 0.0
        and receiver_can_reach_height
        and receiver_reach_time <= flight_time + 0.4
    )

    if defender is not None:
        d_dist = dist(defender.x, defender.y, cx, cy)
        d_accel = getattr(defender, "accel", DEFAULT_ACCEL)
        defender_arrival = (
            receiver_run_time(d_dist, player_speed, d_accel, head_start=momentum(defender, cx, cy))
            + REACTION_DELAY
        )
        def_reach = getattr(defender, "reach_height", DEFAULT_REACH_HEIGHT)
        defender_can_reach_height = cz <= def_reach + VERTICAL_TOLERANCE
    else:
        defender_arrival = float("inf")
        defender_can_reach_height = False

    p = catch_probability(receiver_arrival, defender_arrival, receiver_reach_time)
    # Beat: the cutter started ahead of their defender and the throw leads them
    # further ahead. The defender is chasing from behind and can't get there.
    led_ahead = False
    if receiver.direction is not None:
        led_ahead = (
            (cx - receiver.x) * math.cos(receiver.direction)
            + (cy - receiver.y) * math.sin(receiver.direction)
        ) > 0.0
    has_beat = beaten and defender is not None and led_ahead
    if has_beat and receiver_can_play:
        p = max(p, BEAT_MIN_P)
    if not receiver_can_play:
        # disc sails over the receiver, lands first, or can't be run down
        p = min(p, 0.05)
    if not defender_can_reach_height:
        # defender can't contest at this height: treat margin as effectively
        # huge in receiver's favor (no time pressure from this defender)
        p = max(p, 0.85) if receiver_can_play else p

    # --- Outcome classification --------------------------------------------
    outcome: str = "catch"

    # 1) Out of bounds: in ultimate the disc may fly over a line and curve back
    #    in. Only where it is caught (or lands) decides whether it is out.
    if not (0.0 <= cx <= FIELD_LENGTH and 0.0 <= cy <= FIELD_WIDTH):
        outcome = "out_of_bounds"
        cx, cy = clamp_to_field(cx, cy)
        p = min(p, 0.05)

    # 2) Interception: any defender (not just the matched one) can reach a
    #    point on the path before the disc does, AND that point is within
    #    DEFENDER_REACH of the path point AND the defender can reach the
    #    disc height (3D contest).
    if outcome == "catch":
        best_intercept = None
        for d in all_defenders:
            guarding = defender is not None and d.id == defender.id
            # Beaten: they can still block the lane behind the cutter, but
            # can't win the race to anything ahead of them.
            ahead_of = None
            if guarding and has_beat:
                ahead_of = (receiver.x, receiver.y,
                            math.cos(receiver.direction), math.sin(receiver.direction))
            ic = _defender_intercept(
                d, samples, dt_sample, player_speed,
                reaction=REACTION_DELAY if guarding else READ_DELAY, ahead_of=ahead_of,
            )
            if ic is not None:
                if best_intercept is None or ic[1] < best_intercept[1]:
                    best_intercept = ic + (d,)
        if best_intercept is not None:
            _, t_ic, (ix, iy, iz), d_who = best_intercept
            # Also require the intercept is meaningful: defender beats receiver
            r_to_ic = dist(receiver.x, receiver.y, ix, iy) / player_speed
            if t_ic < r_to_ic:
                cx, cy = ix, iy
                cz = iz
                flight_time = t_ic
                outcome = "interception"
                # Callahan: interception in the offense's own end zone
                # (x <= 18), where the defense scores.
                if cx <= DEF_ENDZONE_X:
                    outcome = "callahan"
                p = 0.05

    # 3) Otherwise standard contested / block / catch by margin & P
    if outcome == "catch":
        if not receiver_can_play:
            outcome = "incomplete"  # nobody needed to defend it
        elif p < 0.35:
            outcome = "block"
        elif p < CATCH_P:
            outcome = "incomplete"

    yards_gained = cx - handler.x
    field_value_pre = handler.x / FIELD_LENGTH
    field_value_post_complete = min(cx, FIELD_LENGTH) / FIELD_LENGTH
    field_value_turnover = -(FIELD_LENGTH - cx) / FIELD_LENGTH
    # Callahan is the worst possible turnover (opponent score); OOB is just a
    # normal turnover at the OOB spot.
    turnover_bonus = 0.0
    if outcome == "callahan":
        turnover_bonus = -1.0
    ev = (
        p * (field_value_post_complete - field_value_pre)
        + (1 - p) * (field_value_turnover - field_value_pre)
        + turnover_bonus
    )

    return ThrowOption(
        receiver_id=receiver.id,
        catch_x=cx,
        catch_y=cy,
        flight_time=flight_time,
        receiver_arrival=receiver_arrival,
        defender_arrival=defender_arrival if defender is not None else 0.0,
        defender_id=defender.id if defender is not None else None,
        catch_probability=p,
        yards_gained=yards_gained,
        expected_value=ev,
        throw_type=throw.value,
        outcome=outcome,  # type: ignore[arg-type]
        flight_path=[[s[0], s[1]] for s in samples[::3]],  # decimate, ground projection
        defender_beat=has_beat,
    )


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(title="Ultimate Frisbee Simulator", version="0.1.0")

# Which websites may call this API from the browser (CORS). Online, set
# ALLOWED_ORIGINS to the frontend's address (comma-separated for several);
# locally it allows the Vite dev and preview servers.
LOCAL_ORIGINS = "http://localhost:5173,http://localhost:5174,http://localhost:4173"
ALLOWED_ORIGINS = [
    o.strip().rstrip("/")
    for o in os.environ.get("ALLOWED_ORIGINS", LOCAL_ORIGINS).split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/field")
def field():
    return {
        "length": FIELD_LENGTH,
        "width": FIELD_WIDTH,
        "off_endzone_x": OFF_ENDZONE_X,
        "def_endzone_x": DEF_ENDZONE_X,
    }


def stall_weighted_score(option: ThrowOption, stall_count: float) -> float:
    """Blend expected value with catch probability

    w = stall_count / 10 (clamped to 0..1). At stall 0 this is just expected value, 
    near stall 10 it is mostly catch_probability, so the safe throws win.
    """
    w = min(max(stall_count / 10.0, 0.0), 1.0)
    return (1 - w) * option.expected_value + w * option.catch_probability

# A throw with at least this catch chance is completed (the sim has no dice:
# the outcome follows from the chance). 35% up to this is incomplete, below is a D.
CATCH_P = 0.5

# How "AI picks" chooses: the throw that gains the most ground among the safe
# ones (at least AI_SAFE_P to be caught). If none is that safe, the one most
# likely to be caught. From AI_URGENT_STALL on, the thrower just wants it
# caught: highest chance first.
AI_SAFE_P = 0.75
AI_URGENT_STALL = 8.0


def throw_preference(option: ThrowOption, stall_count: float) -> Tuple[float, float, float]:
    """Sort key for throws: a bigger key is a better throw (see AI_SAFE_P)."""
    p, gain = option.catch_probability, option.yards_gained
    if stall_count >= AI_URGENT_STALL:
        return (0.0, p, gain)
    if p >= AI_SAFE_P:
        return (1.0, gain, p)  # safe: more ground is better
    return (0.0, p, gain)      # not safe: more likely to be caught is better


# How long the thrower may hold the disc while the cuts develop (seconds).
# Only waits that keep the stall count under 10 are tried.
WAIT_OPTIONS = (0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0)
# A cut lasts this long; then the cutter pulls up and their defender closes
# the gap, so holding the disc longer stops helping.
CUT_DURATION = 2.0


def players_at_release(
    off_lookup: Dict[str, Player],
    def_lookup: Dict[str, Player],
    matchups: Dict[str, str],
    scheme: str,
    wait: float,
    player_speed: float,
) -> Tuple[Dict[str, Player], Dict[str, Player]]:
    """Where everyone is after the thrower holds the disc for `wait` seconds.
    Cutters run their cuts from standing. Man defenders shadow their cutter a
    reaction time behind. Zone defenders hold their spots; the mark stays on
    the thrower. Anyone still running keeps their speed as `head_start`."""
    off_rel: Dict[str, Player] = {}
    for o in off_lookup.values():
        if wait <= 0.0 or o.is_handler or o.direction is None:
            off_rel[o.id] = o
            continue
        run = min(wait, CUT_DURATION)
        nx, ny = receiver_position_at(
            o.x, o.y, math.cos(o.direction), math.sin(o.direction), run, player_speed, o.accel
        )
        cx, cy = clamp_to_field(nx, ny)
        # Still sprinting if the cut isn't over and they haven't hit a line.
        stopped = wait >= CUT_DURATION or (cx, cy) != (nx, ny)
        off_rel[o.id] = o.model_copy(update={"x": cx, "y": cy, "head_start": 0.0 if stopped else wait})

    anchors = _ANCHORS.get(scheme, {}) if scheme != "man" else {}
    guarding = {d_id: o_id for o_id, d_id in matchups.items()}  # defender -> cutter
    lag = wait - REACTION_DELAY
    def_rel: Dict[str, Player] = {}
    cutter_spots = [(o.x, o.y) for o in off_rel.values() if not o.is_handler]
    for d in def_lookup.values():
        if scheme == "cup":
            # Zone: the cup stays on the handler; area defenders move toward
            # the cutter in their area (or home), as far as they get in time.
            tx, ty = zone_target(d.id, cutter_spots)
            reach = distance_covered(lag, player_speed, d.accel)
            gap = dist(d.x, d.y, tx, ty)
            if gap > reach > 0.0:
                tx, ty = d.x + (tx - d.x) / gap * reach, d.y + (ty - d.y) / gap * reach
            elif reach <= 0.0:
                tx, ty = d.x, d.y
            def_rel[d.id] = d.model_copy(update={"x": tx, "y": ty})
            continue
        cutter = off_lookup.get(guarding.get(d.id, ""))
        holds_spot = d.id in anchors or cutter is None or cutter.direction is None or cutter.is_handler
        if holds_spot or lag <= 0.0:
            def_rel[d.id] = d
            continue
        step = distance_covered(min(lag, CUT_DURATION), player_speed, d.accel)
        nx = d.x + math.cos(cutter.direction) * step
        ny = d.y + math.sin(cutter.direction) * step
        cx, cy = clamp_to_field(nx, ny)
        stopped = lag >= CUT_DURATION or (cx, cy) != (nx, ny)
        def_rel[d.id] = d.model_copy(update={
            "x": cx, "y": cy, "direction": cutter.direction, "head_start": 0.0 if stopped else lag,
        })
    return off_rel, def_rel


def throw_name(throw_type: str) -> str:
    """A throw as people say it: "backhand_io" -> "inside-out backhand"."""
    for suffix, words in (("_io", "inside-out"), ("_oi", "outside-in")):
        if throw_type.endswith(suffix):
            return f"{words} {throw_type[: -len(suffix)]}"
    return throw_type


def a_throw(throw_type: str) -> str:
    """The throw with "a" or "an": "an inside-out backhand", "a flick"."""
    name = throw_name(throw_type)
    return ("an " if name[0] in "aeiou" else "a ") + name


@app.post("/api/simulate", response_model=SimulateResponse)
def simulate(req: SimulateRequest) -> SimulateResponse:
    players = req.players
    handlers = [p for p in players if p.is_handler and p.team == "offense"]
    if not handlers:
        return SimulateResponse(
            handler_id="",
            chosen=None,
            outcome="no_throw",
            outcome_detail="No handler marked on offense.",
            options=[],
            receiver_predicted_positions={},
            defender_predicted_positions={},
        )
    handler = handlers[0]

    matchups = assign_defenders(players, req.scheme, handler)  # offense_id -> defender_id
    def_lookup = {p.id: p for p in players if p.team == "defense"}
    # Zone and cup: defenders have already set up at their spots, so they
    # start the race from there, not from where they were placed.
    if req.scheme != "man":
        for d_id, (sx, sy) in _ANCHORS[req.scheme].items():
            if d_id in def_lookup:
                def_lookup[d_id] = def_lookup[d_id].model_copy(update={"x": sx, "y": sy})
    all_defenders = list(def_lookup.values())
    off_lookup = {p.id: p for p in players if p.team == "offense"}

    wind_t = (req.wind.vx, req.wind.vy, req.wind.vz)

    # Marker force: bias throw selection away from forced side. A 'flick' force
    # means the mark takes away the backhand, so backhand-family throws switch
    # to their flick equivalents. Mirror for 'backhand'.
    flick_family = {ThrowType.flick, ThrowType.flick_io, ThrowType.flick_oi, ThrowType.scoober}
    bh_family = {ThrowType.backhand, ThrowType.backhand_io, ThrowType.backhand_oi, ThrowType.hammer}

    def apply_force(t: ThrowType) -> ThrowType:
        if req.force == "backhand" and t in flick_family:
            # Swap to closest backhand-family equivalent
            return {
                ThrowType.flick: ThrowType.backhand,
                ThrowType.flick_io: ThrowType.backhand_io,
                ThrowType.flick_oi: ThrowType.backhand_oi,
                ThrowType.scoober: ThrowType.hammer,
            }[t]
        if req.force == "flick" and t in bh_family:
            return {
                ThrowType.backhand: ThrowType.flick,
                ThrowType.backhand_io: ThrowType.flick_io,
                ThrowType.backhand_oi: ThrowType.flick_oi,
                ThrowType.hammer: ThrowType.scoober,
            }[t]
        return t

    # If a throw curves into a defender, a thrower would use the other release
    # (curving the other way): the other hand, or the other edge if forced.
    mirror = {
        ThrowType.backhand: ThrowType.flick, ThrowType.flick: ThrowType.backhand,
        ThrowType.backhand_io: ThrowType.flick_io, ThrowType.flick_io: ThrowType.backhand_io,
        ThrowType.backhand_oi: ThrowType.flick_oi, ThrowType.flick_oi: ThrowType.backhand_oi,
        ThrowType.hammer: ThrowType.scoober, ThrowType.scoober: ThrowType.hammer,
    }
    other_edge = {
        ThrowType.backhand_io: ThrowType.backhand_oi, ThrowType.backhand_oi: ThrowType.backhand_io,
        ThrowType.flick_io: ThrowType.flick_oi, ThrowType.flick_oi: ThrowType.flick_io,
        ThrowType.backhand: ThrowType.backhand_oi, ThrowType.flick: ThrowType.flick_oi,
    }

    def other_throws(t: ThrowType) -> List[ThrowType]:
        out = []
        for alt in (mirror.get(t), other_edge.get(t)):
            if alt is not None:
                alt = apply_force(alt)
                if alt != t and alt not in out:
                    out.append(alt)
        return out

    # The thrower may hold the disc while the cuts develop, as long as the
    # stall count stays under 10. Work out where everyone is for each wait.
    waits = [w for w in WAIT_OPTIONS if w == 0.0 or req.stall_count + w < 10.0]
    at_release = {
        w: players_at_release(off_lookup, def_lookup, matchups, req.scheme, w, req.player_speed)
        for w in waits
    }

    # Judge every option at today's stall count, so holding longer is never
    # rewarded for itself. Compare with throw_preference: bigger is better.
    def score(opt: ThrowOption) -> Tuple[float, float, float]:
        return throw_preference(opt, req.stall_count)

    # Beat: a cutter who starts ahead of a defender along their cut (in the
    # setup, before anyone moves) has that defender beat.
    def is_beaten(o_id: str, d_id: Optional[str]) -> bool:
        o, d = off_lookup.get(o_id), def_lookup.get(d_id or "")
        if o is None or d is None or o.direction is None:
            return False
        return (o.x - d.x) * math.cos(o.direction) + (o.y - d.y) * math.sin(o.direction) > 0.0

    def score_throw(w: float, o_id: str, aim: Tuple[float, float], flight=None,
                    throw: Optional[ThrowType] = None) -> ThrowOption:
        """Evaluate a throw to `o_id` after holding `w` seconds. `aim` picks the
        throw type unless `throw` is given; `flight` is a ready-made lead pass
        (None = fastest throw)."""
        off_rel, def_rel = at_release[w]
        receiver = off_rel[o_id]
        if req.scheme == "cup":
            # Zone: guarded by whoever owns the area the receiver is in.
            defender = def_rel.get(zone_owner(receiver.x, receiver.y))
        else:
            defender = def_rel.get(matchups.get(o_id, ""), None)
        if throw is None:
            throw = apply_force(best_throw_type(handler, *aim))
        defenders = list(def_rel.values())

        def run(d: Optional[Player]) -> ThrowOption:
            return evaluate_throw(
                handler, receiver, d, defenders, req.player_speed, throw, wind=wind_t,
                flight=flight, beaten=is_beaten(o_id, d.id if d else None),
            )

        opt = run(defender)
        if req.scheme == "cup":
            # If the disc arrives in a different area, the cutter has been
            # handed off: the contest is against that area's defender.
            owner = def_rel.get(zone_owner(opt.catch_x, opt.catch_y))
            if owner is not None and (defender is None or owner.id != defender.id):
                opt = run(owner)
        opt.release_delay = w
        opt.into_space = flight is not None
        return opt

    def picked_off(opt: ThrowOption) -> bool:
        return opt.outcome in ("interception", "callahan")

    def fast_throw(w: float, o_id: str, try_others: bool = False) -> ThrowOption:
        """The fastest throw to `o_id` after holding `w` seconds. With
        `try_others`, switch to the other release if the usual one is picked off."""
        receiver = at_release[w][0][o_id]
        aim = (receiver.x, receiver.y)
        opt = score_throw(w, o_id, aim)
        if try_others and picked_off(opt):
            for alt in other_throws(ThrowType(opt.throw_type)):
                alt_opt = score_throw(w, o_id, aim, throw=alt)
                if score(alt_opt) > score(opt):
                    opt = alt_opt
        return opt

    def lead_options(w: float, fast: ThrowOption) -> List[ThrowOption]:
        """Floaty throws into space further along the cut, for a cutter running
        away from the thrower."""
        receiver = at_release[w][0][fast.receiver_id]
        if receiver.direction is None:
            return []
        ux, uy = math.cos(receiver.direction), math.sin(receiver.direction)
        if (receiver.x - handler.x) * ux + (receiver.y - handler.y) * uy <= 0.0:
            return []  # running back toward the thrower: no room to lead
        out = []
        for extra in LEAD_EXTRA_S:
            t_target = fast.flight_time + extra
            if t_target > MAX_FLIGHT_S:
                break
            px, py = receiver_position_at(
                receiver.x, receiver.y, ux, uy, t_target, req.player_speed,
                receiver.accel, receiver.head_start,
            )
            if clamp_to_field(px, py) != (px, py):
                break  # they'd run out of field before getting there
            first = apply_force(best_throw_type(handler, px, py))
            for throw in [first, *other_throws(first)[:1]]:
                fl = lead_throw(handler, px, py, t_target, throw, wind_t)
                if fl is None:
                    continue
                opt = score_throw(w, fast.receiver_id, (px, py), flight=fl, throw=throw)
                out.append(opt)
                if not picked_off(opt):
                    break  # only try the other releases if this one is picked off
        return out

    # For each receiver, try every wait and keep the one that scores best.
    # On a tie the shorter hold (tried first) wins.

    options: List[ThrowOption] = []
    for o in players:
        if o.team != "offense" or o.id == handler.id:
            continue
        fast_by_wait = {}
        for w in waits:
            fast_by_wait[w] = fast_throw(w, o.id)
        best = max(fast_by_wait.values(), key=score)  # max keeps the first on ties
        # At the holds that matter (throwing as the cut starts, or the best
        # hold above), also try the other release and leading into space.
        for w in sorted({0.0, best.release_delay}):
            other = fast_throw(w, o.id, try_others=True)
            if score(other) > score(best):
                best = other
            for lead in lead_options(w, fast_by_wait[w]):
                if score(lead) > score(best):
                    best = lead
        options.append(best)

    if not options:
        return SimulateResponse(
            handler_id=handler.id,
            chosen=None,
            outcome="no_throw",
            outcome_detail="No eligible receivers.",
            options=[],
            receiver_predicted_positions={},
            defender_predicted_positions={},
        )

    if req.mode == "user":
        chosen = next((o for o in options if o.receiver_id == req.target_id), None)
        if chosen is None:
            return SimulateResponse(
                handler_id=handler.id,
                chosen=None,
                outcome="no_throw",
                outcome_detail="Selected target is not a valid receiver.",
                options=options,
                receiver_predicted_positions={},
                defender_predicted_positions={},
            )
    else:
        chosen = max(options, key=score)

    # Decide outcome: defer to the per-option outcome computed in evaluate_throw.
    margin = chosen.defender_arrival - chosen.receiver_arrival
    outcome = chosen.outcome
    if outcome == "catch" and chosen.defender_beat:
        detail = (
            f"{chosen.receiver_id} has {chosen.defender_id} beat and catches at "
            f"({chosen.catch_x:.1f}, {chosen.catch_y:.1f}) m on {a_throw(chosen.throw_type)}."
        )
        if chosen.catch_x >= OFF_ENDZONE_X:
            detail += " GOAL."
    elif outcome == "catch":
        detail = (
            f"{chosen.receiver_id} catches at ({chosen.catch_x:.1f}, "
            f"{chosen.catch_y:.1f}) m on {a_throw(chosen.throw_type)}. "
            f"Margin over defender: {margin:+.2f}s."
        )
        if chosen.catch_x >= OFF_ENDZONE_X:
            detail += " GOAL."
    elif outcome == "incomplete" and chosen.catch_probability < 0.35:
        detail = (
            f"{throw_name(chosen.throw_type).capitalize()} falls incomplete near "
            f"({chosen.catch_x:.1f}, {chosen.catch_y:.1f}) m - "
            f"{chosen.receiver_id} can't reach it."
        )
    elif outcome == "incomplete":
        detail = (
            f"Contested {throw_name(chosen.throw_type)} at ({chosen.catch_x:.1f}, "
            f"{chosen.catch_y:.1f}) m. Margin {margin:+.2f}s — likely 50-50."
        )
    elif outcome == "block":
        defender_label = chosen.defender_id or "defense"
        detail = (
            f"{defender_label} gets the D on the {throw_name(chosen.throw_type)} at "
            f"({chosen.catch_x:.1f}, {chosen.catch_y:.1f}) m "
            f"(arrives {-margin:.2f}s ahead)."
        )
    elif outcome == "out_of_bounds":
        detail = (
            f"{throw_name(chosen.throw_type).capitalize()} sails out of bounds at "
            f"({chosen.catch_x:.1f}, {chosen.catch_y:.1f}) m — turnover."
        )
    elif outcome == "interception":
        defender_label = chosen.defender_id or "defense"
        detail = (
            f"Interception by the defense on the {throw_name(chosen.throw_type)} at "
            f"({chosen.catch_x:.1f}, {chosen.catch_y:.1f}) m "
            f"(disc reaches there in {chosen.flight_time:.2f}s)."
        )
    elif outcome == "callahan":
        detail = (
            f"CALLAHAN! Defender catches the {throw_name(chosen.throw_type)} in the "
            f"offense's own end zone at ({chosen.catch_x:.1f}, {chosen.catch_y:.1f}) m."
        )
    else:
        detail = ""
    if chosen.into_space:
        detail = "Thrown into space for the cutter to run onto. " + detail
    if chosen.release_delay > 0:
        detail = f"Held {chosen.release_delay:.2f} s for the cut. " + detail

    # From here on, everyone starts where they are at the release.
    off_lookup, def_lookup = at_release[chosen.release_delay]

    # Predicted positions at flight_time. Everyone moves by the same rule the
    # catch physics uses: start from standing, accelerate to top speed.
    # Defenders also react REACTION_DELAY late, as in the contest above.
    t = chosen.flight_time
    rec_pos = {}
    for o in off_lookup.values():
        if o.direction is None or o.is_handler:
            rec_pos[o.id] = [o.x, o.y]
        else:
            # A cut lasts CUT_DURATION from its start, then the cutter pulls up.
            # The receiver keeps running onto the disc; everyone else only runs
            # what is left of their cut (nothing if it ended before the throw).
            run = t
            if o.id != chosen.receiver_id:
                still_cutting = o.head_start > 0.0 or chosen.release_delay <= 0.0
                run = min(t, max(0.0, CUT_DURATION - chosen.release_delay)) if still_cutting else 0.0
            nx, ny = receiver_position_at(
                o.x, o.y, math.cos(o.direction), math.sin(o.direction),
                run, req.player_speed, getattr(o, "accel", DEFAULT_ACCEL), o.head_start,
            )
            nx, ny = clamp_to_field(nx, ny)
            rec_pos[o.id] = [nx, ny]

    def_pos = {}
    # invert mapping
    inv = {v: k for k, v in matchups.items()}
    anchors = _ANCHORS.get(req.scheme, {}) if req.scheme != "man" else {}
    catch_owner = zone_owner(chosen.catch_x, chosen.catch_y) if req.scheme == "cup" else None
    cutter_ends = [tuple(xy) for o_id, xy in rec_pos.items() if not off_lookup[o_id].is_handler]
    for d in def_lookup.values():
        if req.scheme == "cup":
            if d.id in _ZONE["cup"]:
                tx, ty = d.x, d.y  # the cup stays on the handler
            elif d.id == catch_owner:
                tx, ty = chosen.catch_x, chosen.catch_y  # goes for the disc in their area
            else:
                tx, ty = zone_target(d.id, cutter_ends)
        elif req.scheme != "man" and d.id in anchors:
            tx, ty = anchors[d.id]
        else:
            target_off_id = inv.get(d.id)
            if target_off_id and target_off_id in rec_pos:
                tx, ty = rec_pos[target_off_id]
            else:
                tx, ty = d.x, d.y
        # run toward predicted target, but only as far as they can get in t
        dx, dy = tx - d.x, ty - d.y
        dd = math.hypot(dx, dy)
        max_d = distance_covered(
            t - REACTION_DELAY, req.player_speed, getattr(d, "accel", DEFAULT_ACCEL),
            momentum(d, tx, ty),
        )
        if dd > max_d and dd > 0:
            tx = d.x + dx / dd * max_d
            ty = d.y + dy / dd * max_d
        def_pos[d.id] = [tx, ty]

    return SimulateResponse(
        handler_id=handler.id,
        chosen=chosen,
        outcome=outcome,  # type: ignore[arg-type]
        outcome_detail=detail,
        options=options,
        receiver_predicted_positions=rec_pos,
        defender_predicted_positions=def_pos,
        release_positions={p.id: [p.x, p.y] for p in [*off_lookup.values(), *def_lookup.values()]},
        scheme=req.scheme,
        # Holding the disc uses up the count; a completion resets it.
        stall_count=(
            0.0 if outcome == "catch"
            else min(10.0, req.stall_count + chosen.release_delay + 1.0)
        ),
        force=req.force,
    )


# ---------------------------------------------------------------------------
# Saved plays: save a setup, load it again by id, list the newest

class PlayIn(BaseModel):
    """What the browser sends to save a play."""
    # Trim spaces before checking the length, so "   " counts as empty.
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    data: Dict[str, Any]  # the whole setup; the frontend decides what goes in


class PlaySummary(BaseModel):
    """One line in the saved-plays list (no setup, so the list stays small)."""
    # Let Pydantic read a SQLAlchemy Play object's attributes (play.id, ...).
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    created_at: datetime


class PlayOut(PlaySummary):
    """A full saved play: the summary plus the setup."""
    data: Dict[str, Any]


# Ids go in share links, so leave out characters that look alike (0/o, 1/l).
ID_CHARS = "abcdefghijkmnpqrstuvwxyz23456789"
ID_LENGTH = 6  # 32^6, about a billion ids
RECENT_PLAYS = 20


def new_play_id() -> str:
    # secrets, not random: ids can't be guessed, and an id is all it takes
    # to open a play.
    return "".join(secrets.choice(ID_CHARS) for _ in range(ID_LENGTH))


@app.post("/api/plays", response_model=PlayOut, status_code=201)
def save_play(play_in: PlayIn) -> PlayOut:
    with Session(engine) as session:
        play_id = new_play_id()
        while session.get(Play, play_id) is not None:  # taken: very rare
            play_id = new_play_id()
        play = Play(id=play_id, name=play_in.name, data=play_in.data)
        session.add(play)
        session.commit()
        return PlayOut.model_validate(play)


@app.get("/api/plays/{play_id}", response_model=PlayOut)
def load_play(play_id: str) -> PlayOut:
    with Session(engine) as session:
        play = session.get(Play, play_id)
        if play is None:
            raise HTTPException(status_code=404, detail="Play not found")
        return PlayOut.model_validate(play)


@app.get("/api/plays", response_model=List[PlaySummary])
def list_plays() -> List[PlaySummary]:
    with Session(engine) as session:
        newest = select(Play).order_by(Play.created_at.desc()).limit(RECENT_PLAYS)
        return [PlaySummary.model_validate(p) for p in session.scalars(newest)]


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
