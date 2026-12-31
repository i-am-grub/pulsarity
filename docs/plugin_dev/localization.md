# Plugin Localization

Plugins can register custom translation strings and pluralization templates
through {py:mod}`pulsarity.api.localization`. Registered plugin translations are
merged with the core `pulsarity-localization` packs on the server and served to
the frontend via `GET /api/localization-pack/{key}`.

## Core Concepts

-   **Namespaces and keys:** Both `namespace` and local keys must be 1–64
    characters matching `[a-z0-9_-]` (no `.` or `:`). Registered entries are
    scoped to their namespace automatically.
-   **Typed key handles:** Both
    {py:func}`~pulsarity.api.localization.register_localizations` and
    {py:func}`~pulsarity.api.localization.register_localization_dir` return a
    {py:class}`~pulsarity.api.localization.LocalizationNamespace` handle whose
    `.key("...")` method builds validated
    {py:class}`~pulsarity.api.localization.LocalizationKey` instances without
    repeating the namespace or formatting raw strings.
-   **Required `en-us` fallback:** Every key registered for any secondary
    locale must also exist in `en-us` for that namespace and section (`messages`
    or `pluralization`).
-   **Collision safety and atomicity:** Duplicate keys within a `(namespace,
    locale, section)` raise `ValueError`. Validation runs before any state is
    mutated, so failed registrations leave the registry unchanged.
-   **Multiple registrations per namespace:** You may call
    {py:func}`~pulsarity.api.localization.register_localizations` or
    {py:func}`~pulsarity.api.localization.register_localization_dir` multiple
    times for the same `namespace` as long as keys do not collide.

## Programmatic Registration

Use {py:class}`~pulsarity.api.localization.LocalizationPack` and
{py:func}`~pulsarity.api.localization.register_localizations` to register
translations inline in Python. Keyword arguments for secondary locales normalize
underscores to hyphens and lowercase (for example, `es_es` becomes `"es-es"`):

```python
from pulsarity.api.localization import LocalizationPack, register_localizations

l10n = register_localizations(
    "my_plugin",
    en_us=LocalizationPack(
        messages={
            "timer_name": "My Custom Timer",
            "timer_desc": "Connects to custom hardware over USB.",
        },
        pluralization={
            "lap": "no laps | 1 lap | {n} laps",
        },
    ),
    es_es=LocalizationPack(
        messages={
            "timer_name": "Mi Temporizador",
        },
    ),
)
```

## Directory Registration

For larger translation sets, place `<locale>.json` files (with an `en-us.json`
fallback file) in a directory and pass its path to
{py:func}`~pulsarity.api.localization.register_localization_dir`:

```text
my_plugin/
└── locals/
    ├── en-us.json
    └── es-es.json
```

Each JSON file accepts optional `"messages"` and `"pluralization"` objects:

```json
{
    "messages": {
        "timer_name": "My Custom Timer",
        "timer_desc": "Connects to custom hardware over USB."
    },
    "pluralization": {
        "lap": "no laps | 1 lap | {n} laps"
    }
}
```

Register the directory at plugin import or startup:

```python
from pathlib import Path
from pulsarity.api.localization import register_localization_dir

l10n = register_localization_dir("my_plugin", Path(__file__).parent / "locals")
```

## Referencing Keys in Metadata

Rulesets ({py:class}`~pulsarity.api.ruleset.RulesetMeta`) and timers
({py:class}`~pulsarity.api.timing.TimerMeta`) take
{py:class}`~pulsarity.api.localization.LocalizationKey` instances for
`display_name_key` and optional `description_key`:

```python
from pulsarity.api.ruleset import RulesetMeta

__meta__ = RulesetMeta(
    uid="my_ruleset",
    display_name_key=l10n.key("ruleset_name"),
    description_key=l10n.key("ruleset_desc"),
)
```

If a plugin splits registration and class definitions across multiple modules,
construct a {py:class}`~pulsarity.api.localization.LocalizationNamespace` handle
directly:

```python
from pulsarity.api.localization import LocalizationNamespace

l10n = LocalizationNamespace("my_plugin")
```

If a referenced key is missing from `en-us`, Pulsarity logs a startup warning
and the frontend falls back to `uid` for the display name (and hides the
description).
