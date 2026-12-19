# Private Home context (personal fork)

This temporary extension is for an operator's own **standalone Docker** installation.
It is not the official Home Profile feature and does not claim legacy compatibility.
Nothing changes by default. Keep the station and its audio stream private to
listeners who may hear the approved household information.

## Setup

1. Back up the current persistent data directory before changing the image.
2. On the Docker host, create `cache/state/private_home_context.json` inside the
   directory mounted as `/data` (assuming the default cache directory).
   The file must be owned by the container's runtime user and have mode `0600`.
   Inspect the existing container's effective UID/GID with `docker exec mammamiradio id`.
3. Supply the selected entity IDs from your own Home Assistant installation. This
   example uses fictional IDs; replace them. The file stays local, not in GitHub.

```json
{
  "version": 1,
  "entities": [
    {
      "entity_id": "input_boolean.example_oven",
      "label_en": "Oven cooking",
      "label_it": "Forno in uso",
      "priority": "gold"
    },
    {
      "entity_id": "sensor.example_washing_machine_power",
      "role": "laundry_power",
      "label": "Washing machine",
      "priority": "silver"
    },
    {
      "entity_id": "switch.example_coffee_machine",
      "role": "coffee_switch",
      "label": "Coffee machine"
    },
    "light.example_living_room"
  ]
}
```

All mapped entities are explicitly approved for the station to use as Home context.
A string ID is shorthand for a row with an ID-derived label, a unique default role
and bronze priority. Object rows accept optional `label`, `label_en`, `label_it`,
`role` and `priority` (gold, silver, bronze). Roles must be unique.
The file accepts 1–250 entities, no glob patterns. Unknown fields, duplicate IDs
or roles, disallowed domains, malformed files, insecure permissions and symlinks
fall back to the original authorization.

4. In Portainer, keep your current HA connection and provider settings. Add:

```yaml
environment:
  MAMMAMIRADIO_HA_PRIVATE_FULL_CONTEXT: "true"
  MAMMAMIRADIO_HA_CONTEXT_ENABLED: "true"
```

The master Home-context flag and any existing on/off consent receipt still apply.
If consent is ungranted, use the First Listen audio and fresh Home preview flow.
An already-enabled installation can adopt the new mapping on restart because the
operator has explicitly supplied this flag and selected entities. If you prefer
to review before any background prompt use, start with the master flag explicitly set to
false, review the Home preview, then enable it. Environment settings take precedence
on restart, so remove or set the master flag false to keep it disabled durably.

## What changes

- The private mode uses its own content-derived binding identity, not legacy
  provenance or a capability grant written into SQLite.
- The ordinary ambient weather/daylight projection remains. Selected household
  states are passed to the existing filter, scoring, budget, state diff, mood,
  radio event, ritual and running-gag pipelines. Ordinary filters, hard mutes,
  generation fences and context revocation remain in place.
- Selected switches, lights, fans, humidifiers, boolean helpers, timers and media
  players can supply controlled, one-fact casual banter cues. They use the existing
  director rotation and cooldown, not an unrestricted raw prompt.
- Meaningful roles can drive existing heuristic scene names. Examples include
  `vacuum_one`, `vacuum_two`, `coffee_switch`, `coffee_power`, `laundry_power`,
  `kitchen_fan`, `television`, `living_climate`, `living_lights`, and `weather`.
  Roles are optional; an unknown role has no special behavior.
- Existing `[[home.radio_event]]` and `[[homeassistant.timer_interrupt]]` rules
  remain separate configuration. Private mode requires the source entity to be
  selected as well. Numeric and supported attribute transitions work only on the
  deliberately retained state/attribute vocabulary, not arbitrary event text.
- The anonymous Casa status card is suppressed in private mode. The admin
  preview and Home diagnostics remain available. Historical admin diagnostics,
  previously generated audio and derived memory may remain in persistent data.

## Deliberate limits

No cameras, device trackers, people, alarms, locks, scripts, automations,
free-text helpers or other unapproved domains are admitted. The first version
accepts switches, lights, fans, humidifiers, input booleans, timers, media players,
vacuum/climate/weather/sun entities and selected binary/numeric sensors.
Textual sensor readings outside a small appliance-state vocabulary and media
titles/artists are withheld. Location, credentials and arbitrary attributes are
not forwarded through the private projection. Presence sensors remain subject to
the existing personal-moment controls for casual director facts; only explicitly
approved entities should be placed in the file at all.

The full HA REST state/registry response is still fetched locally by the existing
provider. The configured AI provider can receive selected derived context and the
TTS provider can receive generated scripts. The audio itself is audible to whoever
can access the station. A private profile is not a guarantee of local-only inference.

## Rollback

Remove or set `MAMMAMIRADIO_HA_PRIVATE_FULL_CONTEXT=false` and restart using the
regular image (or leave the fork image with the flag disabled). The original
authorization, including the permanent ambient-only consent cap, remains intact.
The local mapping can be removed separately. Existing stored audio, logs and
memory are not erased by changing the image or flag; review or delete them
separately if needed.

The branch is independent of main. The official Home Profile feature may have
a different mapping format; migration will require reviewing its documentation.
