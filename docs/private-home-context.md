# Private Home context (personal fork)

This temporary extension is for an operator's own **standalone Docker** installation.
It is not the official Home Profile feature and does not claim legacy compatibility.
Nothing changes by default. This is not a Home Assistant add-on option.
Keep the station and its audio stream private to listeners who may hear the
approved household information.

## Setup

1. Back up the current persistent data directory before changing the image.
2. Prepare the operator mapping on the Docker host before deploying the new
   container, not by modifying a running container's runtime files. With the
   default cache directory, its configuration path relative to the persistent
   data mount is `cache/state/private_home_context.json` (container data mount:
   `/data`). The file must be owned by the container's runtime user and have
   mode `0600`. Inspect the existing container's effective UID/GID with
   `docker exec mammamiradio id`.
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
`role`, `priority` (gold, silver, bronze) and `state_map`. Roles must be unique.
The file accepts 1–250 entities and up to 128 KiB, with no glob patterns.
Explicit roles start with a lowercase letter, use lowercase letters, digits
and underscores, and have a maximum of 64 characters. Labels must be 1–64
characters using letters, numbers and simple punctuation. Unknown fields,
duplicate IDs or roles, disallowed domains, malformed files, insecure
permissions and symlinks reject the entire mapping and fall back to the
original authorization. Station-owned entities and synthetic ambient IDs
cannot be selected.

### Explicit categorical state meanings

Use `state_map` when an entity has installation-specific categorical values.
For example (fictional entity):

```json
{
  "entity_id": "input_select.example_appliance",
  "label_en": "Appliance",
  "label_it": "Elettrodomestico",
  "state_map": {
    "Waiting": {
      "label_en": "Items are waiting",
      "label_it": "Oggetti in attesa"
    },
    "Running": {
      "label_en": "Cycle in progress",
      "label_it": "Ciclo in corso"
    },
    "off": {
      "label_en": "Inactive",
      "label_it": "Inattivo",
      "casual": false
    }
  }
}
```

All `input_select` entities require a map. Maps are also supported for
`sensor`, `binary_sensor`, `input_boolean` and `switch`. Each may define up
to 32 exact, case-sensitive simple state tokens (letters, digits, underscore
or hyphen; case-insensitive duplicates are rejected). Unknown, unavailable
and none cannot be mapped. Unmapped states never enter the private projection,
even if they were otherwise supported. Use either a string label (both
languages) or an object with bilingual labels and optional boolean `casual`.
Keep meanings short, factual and free from personal identifiers.

The mapped meaning is used in the ordinary context summary, recent state changes,
English event preview, configured state-transition radio events, and casual
director cues. `casual: false` disables the director cue for that state only;
it does not mute the entity or hide it from the summary, events or other
explicit rules. Classified presence sensors still require the existing separate
personal-moment opt-in for casual presence cues. A changed mapping changes the
binding identity; restart after editing to adopt it cleanly. Existing version 1
rows without mappings keep their prior behavior.

4. In Portainer, keep your current HA connection and provider settings. Add:

```yaml
environment:
  MAMMAMIRADIO_HA_PRIVATE_FULL_CONTEXT: "true"
  MAMMAMIRADIO_HA_CONTEXT_ENABLED: "true"
```

The master Home-context flag and any existing on/off consent receipt still apply.
The fork mapping replaces only a resolved narrow authorization. A verified
legacy profile remains legacy, and unreadable compatibility evidence remains
unresolved. If consent is ungranted, use the First Listen audio and fresh Home
preview flow. The private scope does not create or alter legacy evidence or
consent receipts.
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
- AI-generated entity labels are not requested in private mode; the mapping
  supplies its own labels.
- The anonymous Casa status card is suppressed in private mode. The admin
  setup notice identifies the private scope; preview and Home diagnostics
  remain available. Historical admin diagnostics,
  previously generated audio and derived memory may remain in persistent data.

## Deliberate limits

No cameras, device trackers, people, alarms, locks, scripts, automations,
free-text helpers or other unapproved domains are admitted. The first version
accepts switches, lights, fans, humidifiers, input booleans, timers, media players,
vacuum/climate/weather/sun entities, selected binary/numeric sensors, and
explicitly mapped input selects and categorical sensors. Textual sensor readings
outside the fixed appliance-state vocabulary or an exact operator-specified
state map, and media titles/artists, are withheld. GPS coordinates, credentials
and arbitrary attributes are excluded from the private projection. A bounded
scalar attribute allowlist retains device and unit metadata, temperature,
brightness and area metadata. Use non-identifying labels and review the preview
before sharing. Presence sensors remain subject to
the existing personal-moment controls for casual director facts; only explicitly
approved entities should be placed in the file at all.

The full HA REST state/registry response is still fetched locally by the existing
provider. The configured AI provider can receive selected derived context and the
TTS provider can receive generated scripts. The audio itself is audible to whoever
can access the station. A private profile is not a guarantee of local-only inference.

## Image publication and updates

The personal fork workflow builds an AMD64 standalone image when
`private-home-context` is pushed or its workflow is dispatched on that branch.
It checks bundled-media rights, Python dependencies and the private-context
and provider-probe tests in an offline candidate container before publishing.
Successful builds update both the moving `fullcontext` tag and a
commit-specific `fullcontext-<first 12 SHA characters>` tag under the fork's
GHCR image. Pulling the new image and recreating the container is a separate
operator action; retain the existing persistent data mount. Use the
commit-specific tag to pin a tested build. The workflow does not build the
official Home Assistant add-on or change a running station.

The personal combined deployment branch `private-fullcontext-tts` merges
the private Home feature and OpenAI-compatible speech feature. Its separate
AMD64 workflow publishes `fullcontext-tts` and
`fullcontext-tts-<first 12 SHA characters>` after offline Home and speech
tests. The original `fullcontext` tags are not updated by this workflow.
When switching images, keep the same persistent `/data` mount, including
the private Home mapping in `cache/state/` and any `tts_settings.json` or
`tts_secrets.json` files at the data root. No conversion is needed. To roll
back, recreate the container using your previous image tag and the same
data mount. Back up the data mount before changing images.


## Rollback

Remove or set `MAMMAMIRADIO_HA_PRIVATE_FULL_CONTEXT=false` and restart using the
regular image (or leave the fork image with the flag disabled). The original
authorization, including the permanent ambient-only consent cap, remains intact.
The local mapping can be removed separately. Existing stored audio, logs and
memory are not erased by changing the image or flag; review or delete them
separately if needed.

The branch is maintained separately from main and periodically receives
upstream updates. The official Home Profile feature may have a different
mapping format; migration will require reviewing its documentation.
