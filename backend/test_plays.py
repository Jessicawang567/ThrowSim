"""Saved-play API tests. Run from this folder with: python -m unittest

Each test talks to the app over HTTP (FastAPI's TestClient) and uses its own
empty in-memory database, so your real throwsim.db is never touched.
"""

import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

import db
import main

SETUP = {
    "players": [{"id": "O1", "team": "offense", "x": 20, "y": 18.5, "is_handler": True}],
    "scheme": "cup",
    "force": "backhand",
    "wind": {"vx": 2, "vy": 0, "vz": 0},
    "stallCount": 4,
}


class SavedPlays(unittest.TestCase):
    def setUp(self):
        # "sqlite://" with no file = a database that lives only in memory.
        # StaticPool: every request reuses one connection, so they all see
        # the same memory database (each new connection would get an empty one).
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        db.Base.metadata.create_all(self.engine)
        # The endpoints use main.engine (main did `from db import engine`),
        # so that's the name to swap. Put the real one back afterwards.
        self.real_engine = main.engine
        main.engine = self.engine
        self.client = TestClient(main.app)

    def tearDown(self):
        main.engine = self.real_engine
        self.engine.dispose()

    def save(self, name="Zone test", data=SETUP):
        return self.client.post("/api/plays", json={"name": name, "data": data})

    def test_save_then_load_gives_the_same_play(self):
        saved = self.save()
        self.assertEqual(saved.status_code, 201)
        play_id = saved.json()["id"]
        self.assertEqual(len(play_id), main.ID_LENGTH)
        self.assertTrue(set(play_id) <= set(main.ID_CHARS))

        loaded = self.client.get(f"/api/plays/{play_id}")
        self.assertEqual(loaded.status_code, 200)
        self.assertEqual(loaded.json()["name"], "Zone test")
        self.assertEqual(loaded.json()["data"], SETUP)

    def test_each_save_gets_its_own_id(self):
        ids = {self.save().json()["id"] for _ in range(5)}
        self.assertEqual(len(ids), 5)

    def test_unknown_id_is_not_found(self):
        response = self.client.get("/api/plays/zzzzzz")
        self.assertEqual(response.status_code, 404)

    def test_blank_name_is_refused_and_nothing_is_saved(self):
        for name in ("", "   "):
            self.assertEqual(self.save(name=name).status_code, 422)
        self.assertEqual(self.client.get("/api/plays").json(), [])

    def test_name_is_trimmed(self):
        self.assertEqual(self.save(name="  Huck  ").json()["name"], "Huck")

    def test_list_is_newest_first_without_setups(self):
        self.save(name="first")
        self.save(name="second")
        plays = self.client.get("/api/plays").json()
        self.assertEqual([p["name"] for p in plays], ["second", "first"])
        self.assertNotIn("data", plays[0])  # the list stays small

    def test_list_is_capped(self):
        for i in range(main.RECENT_PLAYS + 5):
            self.save(name=f"play {i}")
        plays = self.client.get("/api/plays").json()
        self.assertEqual(len(plays), main.RECENT_PLAYS)
        self.assertEqual(plays[0]["name"], f"play {main.RECENT_PLAYS + 4}")


if __name__ == "__main__":
    unittest.main()
