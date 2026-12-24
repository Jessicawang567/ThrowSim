"""Throw tests. Run from this folder with: python -m unittest"""

import unittest

import main as sim

MID_Y = sim.FIELD_WIDTH / 2


def offense(pid, x, y=MID_Y, direction=0.0, handler=False):
    return sim.Player(id=pid, team="offense", x=x, y=y, direction=direction, is_handler=handler)


def defender(pid, x, y=MID_Y):
    return sim.Player(id=pid, team="defense", x=x, y=y)


def throw_to(receiver, defenders=(), handler_x=10.0, **kwargs):
    players = [offense("H", handler_x, handler=True), receiver, *defenders]
    return sim.simulate(
        sim.SimulateRequest(players=players, mode="user", target_id=receiver.id, **kwargs)
    )


def throw_now(receiver, defenders=(), handler_x=10.0, **kwargs):
    """Like throw_to, but at stall 10: no time left, so the disc goes the
    moment the cuts start. For tests about what happens to a given throw."""
    return throw_to(receiver, defenders, handler_x, stall_count=10.0, **kwargs)


class OpenReceivers(unittest.TestCase):
    def test_running_receiver_is_catchable_at_normal_range(self):
        for distance in (5, 10, 12, 15, 20, 30, 40):
            with self.subTest(distance=distance):
                result = throw_to(offense("R", 10 + distance))
                self.assertEqual(result.outcome, "catch")
                self.assertGreater(result.chosen.catch_probability, 0.8)

    def test_flick_is_catchable_too(self):
        for distance in (10, 20, 30, 40):
            with self.subTest(distance=distance):
                result = throw_to(offense("R", 10 + distance), force="flick")
                self.assertTrue(result.chosen.throw_type.startswith("flick"))
                self.assertEqual(result.outcome, "catch")

    def test_catchable_in_moderate_wind(self):
        for vx, vy in ((-5, 0), (5, 0), (0, 5), (0, -5)):
            with self.subTest(vx=vx, vy=vy):
                result = throw_to(offense("R", 30), wind=sim.WindVec(vx=vx, vy=vy))
                self.assertEqual(result.outcome, "catch")


class ThrowsThatShouldFail(unittest.TestCase):
    def test_very_long_throw_to_runner_fails(self):
        result = throw_to(offense("R", 80))
        self.assertEqual(result.outcome, "incomplete")
        self.assertIn("can't reach it", result.outcome_detail)

    def test_defender_in_the_lane_stops_the_throw(self):
        result = throw_to(offense("R", 40), [defender("D", 30)])
        self.assertIn(result.outcome, ("interception", "block"))


class ReleaseSpeed(unittest.TestCase):
    def test_speed_grows_with_distance_up_to_the_maximum(self):
        for throw in sim.ThrowType:
            with self.subTest(throw=throw.value):
                maximum = sim.THROW_PARAMS[throw]["release_speed"]
                self.assertLess(sim.release_speed_for(throw, 5), sim.release_speed_for(throw, 15))
                self.assertEqual(sim.release_speed_for(throw, 100), maximum)


class StallCount(unittest.TestCase):
    def test_weighted_score_favors_value_then_catch_probability(self):
        deep = sim.ThrowOption(
            receiver_id="deep",
            catch_x=0.0,
            catch_y=0.0,
            flight_time=0.0,
            receiver_arrival=0.0,
            defender_arrival=0.0,
            defender_id=None,
            catch_probability=0.6,
            yards_gained=0.0,
            expected_value=0.5,
        )
        dump = sim.ThrowOption(
            receiver_id="dump",
            catch_x=0.0,
            catch_y=0.0,
            flight_time=0.0,
            receiver_arrival=0.0,
            defender_arrival=0.0,
            defender_id=None,
            catch_probability=0.98,
            yards_gained=0.0,
            expected_value=0.1,
        )

        self.assertGreater(
            sim.stall_weighted_score(deep, 0),
            sim.stall_weighted_score(dump, 0),
        )
        self.assertGreater(
            sim.stall_weighted_score(dump, 9),
            sim.stall_weighted_score(deep, 9),
        )


class Callahan(unittest.TestCase):
    def test_interception_in_own_end_zone_is_a_callahan(self):
        result = throw_now(offense("R", 25), [defender("D", 12)], handler_x=5)
        self.assertEqual(result.outcome, "callahan")

    def test_interception_in_attacking_end_zone_is_not(self):
        result = throw_now(offense("R", 95), [defender("D", 88)], handler_x=75)
        self.assertEqual(result.outcome, "interception")


class ZoneDefense(unittest.TestCase):
    def test_zone_defender_plays_from_their_spot(self):
        # Placed far away at (20, 2), but their zone spot (46, 9.25) is in the receiver's path.
        result = throw_now(offense("R", 40, y=9.25), [defender("D", 20, y=2)], scheme="zone")
        self.assertNotEqual(result.outcome, "catch")


 
class CurvingOutAndBackIn(unittest.TestCase):
    def test_disc_may_fly_over_the_sideline_if_caught_in_bounds(self):
        # An outside-in flick to a receiver on the sideline bends past y = 37
        # mid-flight, then comes back in to be caught.
        result = throw_now(offense("R", 60, y=36), handler_x=20)
        left_the_field = any(y > sim.FIELD_WIDTH for _, y in result.chosen.flight_path)
        self.assertTrue(left_the_field)
        self.assertNotEqual(result.outcome, "out_of_bounds")


class EveryoneMovesByTheSameRule(unittest.TestCase):
    def test_no_player_outruns_the_sprint_model(self):
        # Short and long throws, against man and zone. While the thrower holds
        # the disc, nobody gets further than a sprint from standing; in the
        # air, nobody gets further than a sprint with that much head start.
        for distance in (12, 35):
            for scheme in ("man", "cup"):
                with self.subTest(distance=distance, scheme=scheme):
                    receiver = offense("R", 10 + distance)
                    d = defender("D", 12 + distance, MID_Y + 3)
                    result = throw_to(receiver, [d], scheme=scheme)
                    wait, t = result.chosen.release_delay, result.chosen.flight_time
                    run = lambda secs, head=0.0: sim.distance_covered(
                        secs, sim.PLAYER_SPEED, sim.DEFAULT_ACCEL, head) + 0.01
                    far = lambda a, b: ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
                    rel = result.release_positions
                    # Before the throw (zone defenders walk to their spot: skip them).
                    self.assertLessEqual(far((receiver.x, receiver.y), rel["R"]), run(wait))
                    if scheme == "man":
                        self.assertLessEqual(far((d.x, d.y), rel["D"]), run(wait))
                    # During the flight.
                    self.assertLessEqual(far(rel["R"], result.receiver_predicted_positions["R"]),
                                         run(t, wait))
                    self.assertLessEqual(far(rel["D"], result.defender_predicted_positions["D"]),
                                         run(t, wait))


class ThrowerCanWaitForTheCut(unittest.TestCase):
    def test_waiting_for_the_cut_beats_throwing_immediately(self):
        # Thrown the moment the cut starts, the defender gets the block. If
        # the thrower lets the cut develop, it at least becomes a 50-50.
        play = (offense("R", 40), [defender("D", 43, MID_Y + 1.5)])
        now = throw_now(*play, handler_x=20)
        waited = throw_to(*play, handler_x=20)
        self.assertEqual(now.outcome, "block")
        self.assertGreater(waited.chosen.release_delay, 0.0)
        self.assertGreater(waited.chosen.catch_probability, now.chosen.catch_probability)
        self.assertNotEqual(waited.outcome, "block")

    def test_never_holds_past_stall_10(self):
        for stall in (0.0, 5.0, 8.5, 9.9):
            with self.subTest(stall=stall):
                result = throw_to(offense("R", 40), [defender("D", 43, MID_Y + 1.5)],
                                  handler_x=20, stall_count=stall)
                for option in result.options:
                    self.assertTrue(option.release_delay == 0.0
                                    or stall + option.release_delay < 10.0)
                self.assertLessEqual(result.stall_count, 10.0)


class DefendersStartFromStanding(unittest.TestCase):
    def test_defender_4m_off_the_lane_cannot_get_across_in_time(self):
        # The disc passes x = 30 after ~0.9 s. From standing, the defender needs
        # ~1.2 s to get within arm's reach of it (only ~0.7 s at instant top speed).
        result = throw_now(offense("R", 40), [defender("D", 30, MID_Y + 4)])
        self.assertEqual(result.outcome, "catch")


def full_zone(hx):
    """Seven defenders set up for a zone against a thrower at x = hx: a cup of
    three on the thrower, then left wing, right wing, middle and deep."""
    return [
        defender("D1", hx + 2, MID_Y), defender("D2", hx + 1.5, MID_Y + 2.5),
        defender("D3", hx + 1.5, MID_Y - 2.5), defender("D4", hx + 12, 5),
        defender("D5", hx + 12, 32), defender("D6", hx + 12, MID_Y),
        defender("D7", hx + 35, MID_Y),
    ]


class ZoneAreas(unittest.TestCase):
    def setUp(self):
        # A cutter on the left wing, running deep.
        self.hx = 20.0
        self.result = throw_to(offense("R", self.hx + 17, y=5), full_zone(self.hx),
                               handler_x=self.hx, scheme="cup")

    def test_cup_stays_on_the_handler(self):
        for d_id in sim._ZONE["cup"]:
            for spot in (self.result.release_positions[d_id],
                         self.result.defender_predicted_positions[d_id]):
                self.assertLess(((spot[0] - self.hx) ** 2 + (spot[1] - MID_Y) ** 2) ** 0.5, 3.5)

    def test_area_defenders_never_leave_their_area(self):
        for d_id, (x0, x1, y0, y1) in sim._ZONE["areas"].items():
            for x, y in (self.result.release_positions[d_id],
                         self.result.defender_predicted_positions[d_id]):
                with self.subTest(defender=d_id):
                    self.assertTrue(x0 - 0.01 <= x <= x1 + 0.01 and y0 - 0.01 <= y <= y1 + 0.01)

    def test_cutter_is_handed_off_to_the_deep(self):
        # The wing defender guards the cutter at first, but the disc arrives
        # deep, so the contest is against the deep defender.
        deep = next(d for d, rect in sim._ZONE["areas"].items() if rect[1] == sim.FIELD_LENGTH)
        wing = sim.zone_owner(self.hx + 17, 5)
        self.assertNotEqual(wing, deep)
        self.assertGreater(self.result.chosen.catch_x, self.hx + sim.ZONE_SHALLOW)
        self.assertEqual(self.result.chosen.defender_id, deep)


if __name__ == "__main__":
    unittest.main()
