"""Fork-only, installation-local operator mapping. Never writes legacy evidence."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
from dataclasses import asdict
from pathlib import Path

from mammamiradio.home.authorization import PRIVATE_ENTITY_DOMAINS, HomeAuthorization
from mammamiradio.home.bindings import HomeBindings, HomeEntity, HomeStateMeaning

logger = logging.getLogger(__name__)

PRIVATE_CONTEXT_ENV = "MAMMAMIRADIO_HA_PRIVATE_FULL_CONTEXT"
PRIVATE_CONTEXT_FILENAME = "private_home_context.json"
_MAX_BYTES = 128 * 1024
_MAX_ENTITIES = 250
_ENTITY_ID = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
_ROLE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_PRIORITIES = frozenset({"gold", "silver", "bronze"})
_ROW_KEYS = frozenset({"entity_id", "role", "priority", "label", "label_en", "label_it", "state_map"})
_STATE_MAP_DOMAINS = frozenset({"binary_sensor", "input_boolean", "input_select", "sensor", "switch"})
_STATE_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,64}")
_MAX_STATES = 32


def _state_meanings(entity_id: str, domain: str, row: dict) -> list[HomeStateMeaning]:
    if "state_map" not in row:
        if domain == "input_select":
            raise ValueError("input_select requires an explicit state_map")
        return []
    state_map = row["state_map"]
    if domain not in _STATE_MAP_DOMAINS or not isinstance(state_map, dict) or not 1 <= len(state_map) <= _MAX_STATES:
        raise ValueError("invalid state_map")
    meanings = []
    normalized = set()
    for raw, meaning in state_map.items():
        if (
            not isinstance(raw, str) or not _STATE_TOKEN.fullmatch(raw)
            or raw.lower() in {"unknown", "unavailable", "none"} | normalized
        ):
            raise ValueError("invalid or ambiguous state token")
        normalized.add(raw.lower())
        if isinstance(meaning, str):
            meaning = {"label": meaning}
        if not isinstance(meaning, dict) or set(meaning) - {"label", "label_en", "label_it", "casual"}:
            raise ValueError("invalid state meaning")
        default = meaning.get("label")
        label_en = _label(meaning.get("label_en", default))
        label_it = _label(meaning.get("label_it", default))
        casual = meaning.get("casual", True)
        if type(casual) is not bool:
            raise ValueError("invalid casual flag")
        meanings.append(HomeStateMeaning(entity_id, raw, label_it, label_en, casual))
    return meanings


def _label(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("invalid label")
    label = value.strip()
    if not label or len(label) > 64 or not all(c.isalnum() or c in " -_'().&/" for c in label):
        raise ValueError("invalid label")
    return label


def parse_private_bindings(document: object) -> HomeBindings:
    """Validate a versioned, explicit allowlist; never infer installation provenance."""
    if (
        not isinstance(document, dict)
        or set(document) != {"version", "entities"}
        or type(document["version"]) is not int
        or document["version"] != 1
        or not isinstance(document["entities"], list)
        or not 1 <= len(document["entities"]) <= _MAX_ENTITIES
    ):
        raise ValueError("invalid private mapping document")
    entities: list[HomeEntity] = []
    meanings: list[HomeStateMeaning] = []
    ids: set[str] = set()
    roles: set[str] = set()
    for entry in document["entities"]:
        row = {"entity_id": entry} if isinstance(entry, str) else entry
        if not isinstance(row, dict) or set(row) - _ROW_KEYS:
            raise ValueError("invalid private mapping entity")
        entity_id = row.get("entity_id")
        if not isinstance(entity_id, str) or len(entity_id) > 160 or not _ENTITY_ID.fullmatch(entity_id):
            raise ValueError("invalid entity id")
        domain, object_id = entity_id.split(".", 1)
        if (
            domain not in PRIVATE_ENTITY_DOMAINS
            or object_id.startswith("mammamiradio")
            or entity_id in {"weather.ambient", "sun.ambient"}
            or entity_id in ids
        ):
            raise ValueError("unsupported or duplicated entity")
        # A default role containing a dot cannot clash with an explicit role.
        role = row.get("role", entity_id)
        if not isinstance(role, str) or (role != entity_id and not _ROLE.fullmatch(role)) or role in roles:
            raise ValueError("invalid or duplicated role")
        priority = row.get("priority", "bronze")
        if not isinstance(priority, str) or priority not in _PRIORITIES:
            raise ValueError("invalid priority")
        if role in {"weather", "sun"} and role != domain:
            raise ValueError("weather and sun roles require matching entity domains")
        label = row.get("label", object_id.replace("_", " ").strip().capitalize())
        label_en = _label(row.get("label_en", label))
        label_it = _label(row.get("label_it", label))
        entities.append(HomeEntity(entity_id, role, priority, label_it, label_en))
        meanings.extend(_state_meanings(entity_id, domain, row))
        ids.add(entity_id)
        roles.add(role)
    ordered = tuple(sorted(entities, key=lambda row: row.entity_id))
    # Binding identity changes whenever selected states, roles or labels change.
    ordered_meanings = tuple(sorted(meanings, key=lambda row: (row.entity_id, row.raw_state)))
    canonical_data = [asdict(row) for row in ordered]
    if ordered_meanings:
        canonical_data = {"entities": canonical_data, "state_meanings": [asdict(row) for row in ordered_meanings]}
    canonical = json.dumps(canonical_data, sort_keys=True, ensure_ascii=False)
    identity = "operator-" + hashlib.sha256(canonical.encode()).hexdigest()
    coffee = tuple(row.entity_id for row in ordered if row.role in {"coffee_switch", "coffee_power", "coffee_joke"})
    return HomeBindings(identity=identity, entities=ordered, coffee_entities=coffee, state_meanings=ordered_meanings)


def load_private_authorization(state_dir: Path) -> HomeAuthorization | None:
    """Read only on opt-in; missing, malformed or insecure files stay narrow."""
    if os.environ.get(PRIVATE_CONTEXT_ENV, "").strip().lower() not in {"true", "1", "yes"}:
        return None
    try:
        # Owner-only regular local file, not a symlink, device or FIFO.
        fd = os.open(state_dir / PRIVATE_CONTEXT_FILENAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.geteuid():
                raise ValueError("private context mapping must be owner-only")
            raw = handle.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError("private context mapping is too large")
        return HomeAuthorization.private(parse_private_bindings(json.loads(raw)))
    except (OSError, ValueError, TypeError, RecursionError):
        # Do not log paths, entity identifiers, labels or household values.
        logger.warning("Private Home context mapping is missing or invalid; keeping normal authorization")
        return None
