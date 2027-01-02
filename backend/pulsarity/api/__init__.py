"""Public plugin API for Pulsarity.

External plugins must import exclusively from ``pulsarity.api.*`` submodules
and never from ``pulsarity._core.*`` or ``pulsarity._native.*``.

Submodules:
    ``pulsarity.api.database``: Entity fields, system settings, and typed stores.
    ``pulsarity.api.events``: Async event callbacks and priority tiers.
    ``pulsarity.api.fields``: ``@field_schema`` and typed field specifiers.
    ``pulsarity.api.localization``: Translation packs and ``LocalizationKey``s.
    ``pulsarity.api.mdns``: Async mDNS service discovery and advertisement.
    ``pulsarity.api.permissions``: Custom RBAC permissions and ``SystemPerms``.
    ``pulsarity.api.plugin``: ``PulsarityPlugin``, ``PluginMeta``, and
        ``PluginContext``.
    ``pulsarity.api.ruleset``: ``RaceRuleset``, ``SoloRuleset``, and metrics.
    ``pulsarity.api.testing``: Isolated test context, fakes, and contracts.
    ``pulsarity.api.timing``: ``TimerInterface``, ``TimerEmitter``, and actions.
    ``pulsarity.api.ui``: Pages, sections, controls, and ``SettingsBinding``.
    ``pulsarity.api.utils``: Compute-pool offloading and thread marshaling.

Plugin Registration & Lifecycle:
    External plugins package a ``PulsarityPlugin`` subclass exposed via the
    ``pulsarity.plugins`` entry-point group. Register plugin components inside
    ``async def setup(self, ctx: PluginContext)`` (or at module import time)
    using ``pulsarity.api.*`` decorators and registration functions
    (``@register_ruleset``, ``@register_timer``, ``@register_entity_fields``,
    ``@register_system_settings``, ``@register_as_callback``,
    ``register_localizations``, ``register_permission``).

Concurrency & Threading:
    Pulsarity targets Python 3.14-3.15, including free-threaded builds
    (``3.14t``/``3.15t``), and runs live race timing on a single ``asyncio``
    event loop. Never assume the GIL protects shared mutable state, and never
    block the event loop: offload CPU-bound work with
    ``pulsarity.api.utils.run_in_compute_pool`` and blocking I/O with
    ``asyncio.to_thread``.

Offline Agent & Developer Documentation:
    Inspect modules interactively with ``help(pulsarity.api.<module>)`` or
    ``pydoc pulsarity.api.<module>``. Run ``pulsarity docs`` to list bundled
    Markdown plugin guides, ``pulsarity docs <topic>`` to read a guide, or
    ``pulsarity docs --all`` to print every guide. Run ``pulsarity skill show``
    / ``pulsarity skill path`` / ``pulsarity skill install`` /
    ``pulsarity skill check`` for the version-matched Agent Skill.
"""
