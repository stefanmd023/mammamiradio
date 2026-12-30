"""Fork-only operator scope: no database witness fabrication or real Home reads."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mammamiradio.home.authorization import HomeAuthorization, HomeAuthorizationMode
from mammamiradio.home.compatibility import read_home_compatibility
from mammamiradio.home.consent import load_ambient_consent, save_ambient_consent
from mammamiradio.home.context_director import DirectorObservation, HomeContextDirector
from mammamiradio.home.private_context import (
    PRIVATE_CONTEXT_ENV,
    PRIVATE_CONTEXT_FILENAME,
    load_private_authorization,
    parse_private_bindings,
)

PROFILE = {
    "version": 1,
    "entities": [
        {"entity_id": "input_boolean.example_oven", "label": "Oven cooking", "priority": "gold"},
        {"entity_id": "sensor.example_laundry", "label": "Laundry", "role": "laundry_power"},
        "light.example_living_room",
    ],
}


def snapshot():
    return {
        "input_boolean.example_oven": {
            "state": "on", "attributes": {"friendly_name": "Oven", "access_token": "private"}
        },
        "sensor.example_laundry": {"state": "100", "attributes": {"device_class": "power"}},
        "light.example_living_room": {"state": "on", "attributes": {"brightness": 200}},
        "switch.example_unselected": {"state": "on"},
        "camera.unselected": {"state": "streaming"},
        "sun.sun": {"state": "above_horizon"},
        "weather.example_conditions": {
            "state": "sunny", "attributes": {"temperature": 21, "temperature_unit": "°C"}
        },
    }


class PrivateContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.file = self.directory / PRIVATE_CONTEXT_FILENAME
        self.db = self.directory / "station.db"
        with sqlite3.connect(self.db) as connection:
            connection.execute("CREATE TABLE example (id INTEGER)")
        self.env = patch.dict(os.environ, {PRIVATE_CONTEXT_ENV: "true"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def write_profile(self, document=PROFILE):
        self.file.write_text(json.dumps(document), encoding="utf-8")
        self.file.chmod(0o600)

    def test_explicit_opt_in_and_identity(self):
        self.write_profile()
        authorization = load_private_authorization(self.directory)
        self.assertIsNotNone(authorization)
        self.assertEqual(authorization.mode, HomeAuthorizationMode.PRIVATE)
        self.assertTrue(authorization.allows_household_moments)
        self.assertTrue(authorization.allows_derived_mood)
        self.assertFalse(authorization.allows_label_generation)
        reversed_profile = {"version": 1, "entities": list(reversed(PROFILE["entities"]))}
        self.assertEqual(authorization.bindings.identity, parse_private_bindings(reversed_profile).identity)
        self.assertNotEqual(
            authorization.bindings.identity,
            parse_private_bindings({"version": 1, "entities": ["switch.example_device"]}).identity,
        )
        with patch.dict(os.environ, {PRIVATE_CONTEXT_ENV: "false"}):
            self.assertIsNone(load_private_authorization(self.directory))

    def test_invalid_profiles_are_not_grants(self):
        invalid = [
            {"version": 2, "entities": ["switch.example_device"]},
            {"version": 1, "entities": []},
            {"version": 1, "entities": ["camera.example"]},
            {"version": 1, "entities": ["person.example_resident"]},
            {"version": 1, "entities": ["lock.example_door"]},
            {"version": 1, "entities": ["switch.example_device", "switch.example_device"]},
            {"version": 1, "entities": ["sensor.mammamiradio_listeners"]},
            {"version": 1, "entities": [{"entity_id": "switch.example_device", "label": "<instruction>"}]},
            {"version": 1, "entities": [{"entity_id": "switch.example_device", "role": "weather"}]},
        ]
        for document in invalid:
            with self.subTest(document=document):
                self.write_profile(document)
                self.assertIsNone(load_private_authorization(self.directory))
        self.write_profile()
        self.file.chmod(0o644)
        self.assertIsNone(load_private_authorization(self.directory))
        self.file.unlink()
        self.assertIsNone(load_private_authorization(self.directory))
        other = self.directory / "other.json"
        other.write_text(json.dumps(PROFILE))
        other.chmod(0o600)
        self.file.symlink_to(other)
        self.assertIsNone(load_private_authorization(self.directory))

    def test_compatibility_preserves_consent_and_rolls_back(self):
        self.write_profile()
        save_ambient_consent(self.db, granted=False)
        result = read_home_compatibility(self.directory, self.db)
        self.assertEqual(result.authorization.mode, HomeAuthorizationMode.PRIVATE)
        self.assertTrue(result.requires_consent)
        self.assertFalse(result.permits_saved_choice)
        save_ambient_consent(self.db, granted=True)
        result = read_home_compatibility(self.directory, self.db)
        self.assertTrue(result.permits_saved_choice)
        self.assertEqual(result.authorization.mode, HomeAuthorizationMode.PRIVATE)
        with patch.dict(os.environ, {PRIVATE_CONTEXT_ENV: "false"}):
            result = read_home_compatibility(self.directory, self.db)
        self.assertEqual(result.authorization.mode, HomeAuthorizationMode.NARROW)
        self.assertTrue(load_ambient_consent(self.db).granted)
        self.assertFalse((self.directory / "home_profile_v1.json").exists())
        self.db.unlink()
        result = read_home_compatibility(self.directory, self.db)
        self.assertFalse(result.resolved)
        self.assertEqual(result.authorization.mode, HomeAuthorizationMode.NARROW)

    def test_projection_is_scoped_and_strips_arbitrary_values(self):
        authorization = HomeAuthorization.private(parse_private_bindings(PROFILE))
        states = snapshot()
        projection = authorization.project(states)
        self.assertEqual(set(projection.states), {
            "input_boolean.example_oven", "sensor.example_laundry", "light.example_living_room",
            "sun.ambient", "weather.ambient",
        })
        self.assertNotIn("access_token", projection.states["input_boolean.example_oven"]["attributes"])
        self.assertFalse(authorization.permits_household_entity("timer.unselected"))
        states["sensor.example_laundry"]["state"] = "arbitrary private text"
        self.assertNotIn("sensor.example_laundry", authorization.project(states).states)
        self.assertEqual(set(HomeAuthorization.narrow().project(states).states), {"sun.ambient", "weather.ambient"})
        self.assertEqual(set(HomeAuthorization.legacy(authorization.bindings).project(states).states), set(states))

    def test_private_appliance_director_obeys_selection_and_mute(self):
        bindings = parse_private_bindings(PROFILE)
        observations = [
            DirectorObservation("input_boolean.example_oven", "input_boolean", "on", score=3),
            DirectorObservation("switch.example_unselected", "switch", "on", score=9),
        ]
        normal = HomeContextDirector(bindings=bindings)
        normal.observe(observations, policy_revision=0)
        self.assertIsNone(normal.select())
        director = HomeContextDirector(bindings=bindings, private_appliances=True)
        director.observe(observations, policy_revision=0)
        fact = director.select()
        self.assertIsNotNone(fact)
        self.assertEqual(fact.entity_id, "input_boolean.example_oven")
        self.assertIn("Oven cooking", fact.prompt)
        self.assertNotIn("input_boolean.example_oven", fact.prompt)
        director.observe(observations, policy_revision=1, muted_entity_ids={"input_boolean.example_oven"})
        self.assertIsNone(director.select())


if __name__ == "__main__":
    unittest.main()
