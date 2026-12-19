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
from mammamiradio.home.bindings import HomeBindings, HomeEntity

logger = logging.getLogger(__name__)

PRIVATE_CONTEXT_ENV = "MAMMAMIRADIO_HA_PRIVATE_FULL_CONTEXT"
PRIVATE_CONTEXT_FILENAME = "private_home_context.json"
_MAX_BYTES = 128 * 1024
_MAX_ENTITIES = 250
_ENTITY_ID = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
_ROLE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_PRIORITIES = frozenset({"gold", "silver", "bronze"})
_ROW_KEYS = frozenset({"entity_id", "role", "priority", "label", "label_en", "label_it"})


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
        ids.add(entity_id)
        roles.add(role)
    ordered = tuple(sorted(entities, key=lambda row: row.entity_id))
    # Binding identity changes whenever selected states, roles or labels change.
    canonical = json.dumps([asdict(row) for row in ordered], sort_keys=True, ensure_ascii=False)
    identity = "operator-" + hashlib.sha256(canonical.encode()).hexdigest()
    coffee = tuple(row.entity_id for row in ordered if row.role in {"coffee_switch", "coffee_power", "coffee_joke"})
    return HomeBindings(identity=identity, entities=ordered, coffee_entities=coffee)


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
