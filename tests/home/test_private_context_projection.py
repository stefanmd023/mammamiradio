"""Exercise the actual HA worker with a detached synthetic states response."""

from __future__ import annotations

import json
import unittest

from mammamiradio.core.config import RadioEventRule
from mammamiradio.home.authorization import HomeAuthorization
from mammamiradio.home.ha_context import (
    HomeRegistrySnapshot,
    _HomeContextProjectionInput,
    _project_home_context,
)
from mammamiradio.home.private_context import parse_private_bindings


class PrivateContextProjectionTests(unittest.TestCase):
    def test_worker_filters_unapproved_diagnostic_and_muted_entities(self):
        bindings = parse_private_bindings({
            "version": 1,
            "entities": [
                {"entity_id": "switch.example_oven", "label": "Oven", "priority": "gold"},
                "switch.example_muted",
                "sensor.example_diagnostic",
            ],
        })
        authorization = HomeAuthorization.private(bindings)
        payload = [
            {"entity_id": "switch.example_oven", "state": "on", "attributes": {"token": "not for hosts"}},
            {"entity_id": "switch.example_muted", "state": "on", "attributes": {}},
            {"entity_id": "sensor.example_diagnostic", "state": "45",
             "attributes": {"entity_category": "diagnostic"}},
            {"entity_id": "switch.example_unselected", "state": "on", "attributes": {}},
            {"entity_id": "person.example_resident", "state": "home", "attributes": {}},
            {"entity_id": "sun.sun", "state": "above_horizon", "attributes": {}},
        ]
        result = _project_home_context(_HomeContextProjectionInput(
            response_bytes=json.dumps(payload).encode(),
            registry_snapshot=HomeRegistrySnapshot(),
            weather_arc="",
            weather_arc_en="",
            authorization_mode=authorization.mode.value,
            muted_ids=frozenset({"switch.example_muted"}),
            effective_cache=None,
            radio_event_rules=(RadioEventRule(id="appliance_on", entity_glob="switch.*", from_state="off", to_state="on"),),
            radio_event_state_baseline={
                entity["entity_id"]: {"state": "off", "attributes": {}}
                for entity in payload if entity["entity_id"].startswith("switch.")
            },
            ritual_recipe_state_baseline={},
            radio_event_cooldowns={},
            ritual_recipe_cooldowns={},
            cache_dir=None,
            timestamp=1000.0,
            bindings=bindings,
        ))
        self.assertEqual(set(result.context.raw_states), {"switch.example_oven", "sun.ambient"})
        self.assertIn("Oven", result.context.summary)
        self.assertNotIn("not for hosts", repr(result.context.raw_states))
        self.assertNotIn("example_unselected", result.context.events_summary)
        self.assertEqual(result.context.authorization_mode, "private")
        self.assertEqual([match.event.entity_id for match in result.context.radio_events], ["switch.example_oven"])
        self.assertEqual(set(result.radio_event_state_baseline), {"switch.example_oven"})


if __name__ == "__main__":
    unittest.main()
