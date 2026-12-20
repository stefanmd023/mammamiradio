"""Install-scoped Home Assistant authorization for the R0 privacy bridge.

R0 has two deliberately coarse modes:

    pre-existing station database -> legacy context (continuity bridge)
    cold-created station database -> narrow ambient context
    explicit local operator mapping (fork) -> private selected context

The later Home Profile release replaces this coarse install gate with durable
per-capability grants.  Until then, the narrow projection is the one choke point
that keeps household facts away from every downstream matcher, prompt, label
task, receipt, and status surface.  Hard mutes are applied by the caller before
this projection and remain the independent subtractive authority.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from mammamiradio.home.bindings import EMPTY_HOME_BINDINGS, HomeBindings
from mammamiradio.home.temperature import normalize_temperature, temperature_unit_of

NARROW_WEATHER_ENTITY_ID = "weather.ambient"
NARROW_DAYLIGHT_ENTITY_ID = "sun.ambient"

_WEATHER_FAMILIES = {
    "clear-night": "clear-night",
    "sunny": "sunny",
    "cloudy": "cloudy",
    "partlycloudy": "cloudy",
    "fog": "cloudy",
    "rainy": "rainy",
    "pouring": "rainy",
    "snowy-rainy": "rainy",
    "snowy": "snowy",
    "lightning": "lightning",
    "lightning-rainy": "lightning",
    "hail": "lightning",
    "exceptional": "lightning",
    "windy": "windy",
    "windy-variant": "windy",
}
_DAYLIGHT_STATES = frozenset({"above_horizon", "below_horizon"})

# The fork's explicit operator profile grants named household appliances, not
# identity, tracking, security or free-text domains. Unknown domains fail closed.
PRIVATE_ENTITY_DOMAINS = frozenset({
    "binary_sensor", "climate", "fan", "humidifier", "input_boolean", "light",
    "media_player", "sensor", "sun", "switch", "timer", "vacuum", "weather", "input_select",
})
_PRIVATE_STATES = frozenset({
    "on", "off", "active", "idle", "paused", "playing", "standby", "buffering",
    "cleaning", "docked", "returning", "error", "running", "finished", "complete",
    "occupied", "vacant", "auto", "heat", "cool", "heat_cool", "dry", "fan_only",
})
_PRIVATE_ATTRIBUTES = frozenset({
    "entity_category", "device_class", "unit_of_measurement", "temperature_unit",
    "temperature", "current_temperature", "brightness", "area", "area_name", "area_id",
})


def _private_state(entity_id: str, data: object, bindings: HomeBindings) -> dict | None:
    """Select bounded state/attributes before any event or prompt consumer."""
    if not isinstance(data, dict):
        return None
    domain = entity_id.split(".", 1)[0]
    state = data.get("state")
    if not isinstance(state, str) or not state or len(state) > 80:
        return None
    attrs = data.get("attributes")
    if attrs is not None and not isinstance(attrs, dict):
        return None
    attrs = attrs or {}
    if bindings.has_state_map(entity_id):
        if bindings.state_meaning(entity_id, state) is None:
            return None
    elif domain == "input_select":
        return None
    elif domain == "weather":
        if state not in _WEATHER_FAMILIES:
            return None
    elif domain == "sun":
        if state not in _DAYLIGHT_STATES:
            return None
    elif state not in _PRIVATE_STATES:
        if domain != "sensor":
            return None
        try:
            if not math.isfinite(float(state)):
                return None
        except ValueError:
            return None
    return {
        "entity_id": entity_id,
        "state": state,
        "attributes": {
            key: value for key, value in attrs.items()
            if key in _PRIVATE_ATTRIBUTES and isinstance(value, (str, int, float, bool))
        },
        **{key: data[key] for key in ("last_changed", "last_updated") if isinstance(data.get(key), str)},
    }



class HomeAuthorizationMode(StrEnum):
    """Runtime scopes: upstream legacy/narrow and the fork-only private opt-in."""

    LEGACY = "legacy"
    NARROW = "narrow"
    PRIVATE = "private"


@dataclass(frozen=True)
class AuthorizedHomeProjection:
    """Prompt-safe state projection plus private source-to-synthetic mapping."""

    states: dict[str, dict]
    # Synthetic id -> real source id.  This never reaches prompts or status; it
    # exists only so a hard mute applied while a cached snapshot is live can
    # invalidate the matching ambient basic immediately.
    ambient_sources: dict[str, str] = field(repr=False)


def expand_muted_with_ambient_sources(muted_ids: set[str], ambient_sources: Mapping[str, str]) -> set[str]:
    """Expand real-source hard mutes to their synthetic ambient projection ids.

    In narrow mode a downstream break is tagged with the synthetic ambient id
    (``weather.ambient`` / ``sun.ambient``) whose real HA source (e.g.
    ``weather.example_source``) an operator may mute directly.  The fetch layer
    already honors a real-source mute via ``ambient_sources``; this lets every
    other consumer of the muted set (director observation, queue purge, segment
    admission) do the same without holding the projection itself.  Returns a new
    set; never mutates the input.
    """
    expanded = set(muted_ids)
    if not muted_ids or not ambient_sources:
        return expanded
    for synthetic_id, source_id in ambient_sources.items():
        if source_id in muted_ids:
            expanded.add(synthetic_id)
    return expanded


@dataclass(frozen=True)
class HomeAuthorization:
    """Home scope bound to verified legacy evidence or explicit local selection."""

    mode: HomeAuthorizationMode
    bindings: HomeBindings = field(default=EMPTY_HOME_BINDINGS, repr=False)

    @classmethod
    def legacy(cls, bindings: HomeBindings) -> HomeAuthorization:
        if not bindings.identity or not bindings.entities:
            raise ValueError("legacy authorization requires verified private bindings")
        return cls(HomeAuthorizationMode.LEGACY, bindings)

    @classmethod
    def private(cls, bindings: HomeBindings) -> HomeAuthorization:
        if not bindings.identity or not bindings.entities:
            raise ValueError("private authorization requires an explicit operator mapping")
        return cls(HomeAuthorizationMode.PRIVATE, bindings)

    def permits_household_entity(self, entity_id: str) -> bool:
        if self.mode is HomeAuthorizationMode.LEGACY:
            return bool(self.bindings.identity)
        if self.mode is HomeAuthorizationMode.PRIVATE and self.bindings.identity:
            domain, _, object_id = entity_id.partition(".")
            return (
                domain in PRIVATE_ENTITY_DOMAINS
                and not object_id.startswith("mammamiradio")
                and any(row.entity_id == entity_id for row in self.bindings.entities)
            )
        return False

    @property
    def identity(self) -> str:
        return f"{self.mode.value}:{self.bindings.identity}"

    @classmethod
    def narrow(cls) -> HomeAuthorization:
        return cls(HomeAuthorizationMode.NARROW)

    @property
    def allows_household_moments(self) -> bool:
        return self.mode in {HomeAuthorizationMode.LEGACY, HomeAuthorizationMode.PRIVATE} and bool(
            self.bindings.identity
        )

    @property
    def allows_derived_mood(self) -> bool:
        return self.allows_household_moments

    @property
    def allows_label_generation(self) -> bool:
        return self.mode is HomeAuthorizationMode.LEGACY and bool(self.bindings.identity)

    def project(self, states: Mapping[str, dict]) -> AuthorizedHomeProjection:
        """Return the only state map downstream home consumers may inspect."""
        if self.mode is HomeAuthorizationMode.LEGACY and bool(self.bindings.identity):
            return AuthorizedHomeProjection(states=dict(states), ambient_sources={})

        projected: dict[str, dict] = {}
        sources: dict[str, str] = {}

        daylight = states.get("sun.sun")
        normalized_daylight = _normalize_daylight(daylight)
        if normalized_daylight is not None:
            projected[NARROW_DAYLIGHT_ENTITY_ID] = normalized_daylight
            sources[NARROW_DAYLIGHT_ENTITY_ID] = "sun.sun"

        weather_sources = [
            (entity_id, state_data) for entity_id, state_data in states.items() if entity_id.startswith("weather.")
        ]
        # Authorization is not permission to guess: an ambiguous source set
        # yields no ambient weather until a later explicit profile selection.
        # Count source entities before validation: one usable source plus one
        # unavailable/unsupported source is still an ambiguous home.
        if len(weather_sources) == 1:
            source_id, state_data = weather_sources[0]
            normalized = _normalize_weather(state_data)
            if normalized is not None:
                projected[NARROW_WEATHER_ENTITY_ID] = normalized
                sources[NARROW_WEATHER_ENTITY_ID] = source_id

        if self.mode is HomeAuthorizationMode.PRIVATE:
            for entity_id, state_data in states.items():
                if not self.permits_household_entity(entity_id):
                    continue
                selected = _private_state(entity_id, state_data, self.bindings)
                if selected is None:
                    continue
                # Avoid showing the same explicitly mapped sun/weather twice.
                for synthetic_id, source_id in list(sources.items()):
                    if source_id == entity_id:
                        projected.pop(synthetic_id, None)
                        sources.pop(synthetic_id, None)
                projected[entity_id] = selected

        return AuthorizedHomeProjection(states=projected, ambient_sources=sources)


def _normalize_daylight(state_data: object) -> dict | None:
    if not isinstance(state_data, dict):
        return None
    state = str(state_data.get("state") or "").strip().lower()
    if state not in _DAYLIGHT_STATES:
        return None
    return {
        "entity_id": NARROW_DAYLIGHT_ENTITY_ID,
        "state": state,
        "attributes": {},
    }


def _normalize_weather(state_data: object) -> dict | None:
    if not isinstance(state_data, dict):
        return None
    raw_state = str(state_data.get("state") or "").strip().lower()
    state = _WEATHER_FAMILIES.get(raw_state)
    if state is None:
        return None
    attrs = state_data.get("attributes")
    attrs = attrs if isinstance(attrs, dict) else {}
    temperature_c = _temperature_c(attrs.get("temperature"), temperature_unit_of(attrs))
    if temperature_c is None:
        return None
    return {
        "entity_id": NARROW_WEATHER_ENTITY_ID,
        "state": state,
        "attributes": {"temperature": temperature_c, "temperature_unit": "°C"},
    }


def _temperature_c(value: object, unit: object) -> int | None:
    temperature = normalize_temperature(value, unit, require_unit=True)
    if temperature is None:
        return None
    if temperature < -80.0 or temperature > 60.0:
        return None
    # Coarse five-degree buckets preserve weather usefulness without retaining
    # a household's precise sensor reading.
    return int(round(temperature / 5.0) * 5)
