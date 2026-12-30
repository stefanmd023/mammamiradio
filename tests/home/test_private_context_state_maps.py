"""Operator-defined states survive only with exact mappings and human meanings."""

import json
import unittest
from dataclasses import replace

from mammamiradio.core.config import RadioEventRule
from mammamiradio.home.authorization import HomeAuthorization
from mammamiradio.home.context_director import DirectorObservation, HomeContextDirector
from mammamiradio.home.ha_context import (
    HomeRegistrySnapshot,
    _HomeContextProjectionInput,
    _project_home_context,
)
from mammamiradio.home.private_context import parse_private_bindings


def row(entity_id, state_map, label="Example"):
    return {"entity_id": entity_id, "label": label, "state_map": state_map}


def bindings(*rows):
    return parse_private_bindings({"version": 1, "entities": list(rows)})


def meaning(en, it, casual=True):
    return {"label_en": en, "label_it": it, "casual": casual}


APPLIANCE = "input_select.example_appliance"
CONNECTION = "sensor.example_connection"
OCCUPANCY = "binary_sensor.example_occupancy"
MAP = {
    "Waiting": meaning("Items waiting", "Oggetti in attesa"),
    "Running": meaning("Cycle active", "Ciclo in corso"),
    "off": meaning("Inactive", "Inattivo", False),
}


class StateMapTests(unittest.TestCase):
    def test_strict_map_and_identity(self):
        original = bindings(row(APPLIANCE, MAP))
        self.assertEqual(original.identity, bindings(row(APPLIANCE, dict(reversed(list(MAP.items()))))).identity)
        self.assertNotEqual(original.identity, bindings(row(APPLIANCE, MAP | {"Running": "Changed"})).identity)
        self.assertNotEqual(original.identity, bindings(row(APPLIANCE, MAP | {"Running": meaning("Cycle active", "Ciclo in corso", False)})).identity)
        for invalid in (
            APPLIANCE,
            row(APPLIANCE, {}),
            row(APPLIANCE, {"unknown": "Unavailable"}),
            row(APPLIANCE, {"UNKNOWN": "Unavailable"}),
            row(APPLIANCE, {"A": "One", "a": "Two"}),
            row(APPLIANCE, {"<bad>": "No"}),
            row(APPLIANCE, {"on": {"label": "Active", "casual": "false"}}),
            row(APPLIANCE, {"on": "<bad>"}),
            row("camera.example", {"on": "Active"}),
            row("weather.example_conditions", {"sunny": "Sunny"}),
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    bindings(invalid)

    def test_projection_only_exact_approved_values(self):
        auth = HomeAuthorization.private(bindings(
            row(APPLIANCE, MAP),
            row(CONNECTION, {"GREEN": "Both lines working", "YELLOW": "Backup available"}),
        ))
        for state, expected in (("Waiting", True), ("waiting", False), ("unknown", False), ("on", False)):
            self.assertEqual(APPLIANCE in auth.project({APPLIANCE: {"state": state}}).states, expected)
        for state, expected in (("GREEN", True), ("YELLOW", True), ("UNKNOWN", False), ("12", False), ("on", False)):
            self.assertEqual(CONNECTION in auth.project({CONNECTION: {"state": state}}).states, expected)

    def test_director_meaning_and_casual_flag(self):
        b = bindings(row(APPLIANCE, MAP, "Household appliance"))
        for raw, expected in (("Waiting", "Oggetti in attesa"), ("Running", "Ciclo in corso"), ("off", None), ("unmapped", None)):
            director = HomeContextDirector(bindings=b, private_appliances=True)
            obs = DirectorObservation.from_home_assistant_state(APPLIANCE, {"state": raw}, score=3)
            director.observe([obs], policy_revision=0)
            fact = director.select()
            if expected:
                self.assertIn(expected, fact.prompt)
                self.assertNotIn(raw, fact.prompt)
            else:
                self.assertIsNone(fact)
        b = bindings(row(OCCUPANCY, {"on": "Room occupied"}))
        director = HomeContextDirector(bindings=b, private_appliances=True)
        obs = DirectorObservation(OCCUPANCY, "binary_sensor", "on", score=3, device_class="occupancy", area="Room")
        director.observe([obs], policy_revision=0)
        self.assertIsNone(director.select())

    def test_worker_summaries_and_events_use_meaning(self):
        b = bindings(row(APPLIANCE, MAP, "Household appliance"), row(CONNECTION, {
            "GREEN": meaning("Both lines working", "Entrambe le linee attive"),
            "YELLOW": meaning("Backup available", "Linea di riserva disponibile"),
        }, "Internet"))
        def payload(appliance, connection):
            return json.dumps([
                {"entity_id": APPLIANCE, "state": appliance, "attributes": {}},
                {"entity_id": CONNECTION, "state": connection, "attributes": {}},
            ]).encode()
        first = _HomeContextProjectionInput(
            response_bytes=payload("Waiting", "GREEN"), registry_snapshot=HomeRegistrySnapshot(),
            weather_arc="", weather_arc_en="", authorization_mode="private", muted_ids=frozenset(),
            effective_cache=None,
            radio_event_rules=(RadioEventRule(id="example", entity_glob=APPLIANCE, from_state="Waiting", to_state="Running"),),
            radio_event_state_baseline={}, ritual_recipe_state_baseline={},
            radio_event_cooldowns={}, ritual_recipe_cooldowns={}, cache_dir=None, timestamp=1000.0, bindings=b,
        )
        initial = _project_home_context(first)
        self.assertIn("Oggetti in attesa", initial.context.summary)
        self.assertNotIn("Waiting", initial.context.summary)
        second = replace(first, response_bytes=payload("Running", "YELLOW"), effective_cache=initial.context,
                         timestamp=1060.0, radio_event_state_baseline=initial.radio_event_state_baseline)
        result = _project_home_context(second)
        self.assertIn("Ciclo in corso", result.context.summary)
        self.assertIn("Linea di riserva disponibile", result.context.summary)
        self.assertIn("Ciclo in corso", result.context.events_summary)
        self.assertIn("Cycle active", result.context.events_summary_en)
        self.assertIn("Backup available", result.context.events_summary_en)
        self.assertNotIn("Running", result.context.events_summary_en)
        self.assertNotIn("YELLOW", result.context.events_summary_en)
        self.assertEqual(result.context.radio_events[0].event.new_state, "Ciclo in corso")
        third = replace(second, response_bytes=payload("Running", "UNKNOWN"), effective_cache=result.context,
                        muted_ids=frozenset({APPLIANCE}), timestamp=1120.0)
        filtered = _project_home_context(third)
        self.assertEqual(filtered.context.raw_states, {})
        self.assertNotIn("Ciclo in corso", filtered.context.summary)


if __name__ == "__main__":
    unittest.main()
