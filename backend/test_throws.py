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
                result = throw_to(offense("R", 10 + distance), force="backhand")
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


if __name__ == "__main__":
    unittest.main()
