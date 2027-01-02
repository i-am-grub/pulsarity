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
    ``pulsarity.api.ruleset``: ``RaceRuleset``, ``SoloRuleset``, and metrics.
    ``pulsarity.api.testing``: Isolated test context, fakes, and contracts.
    ``pulsarity.api.timing``: ``TimerInterface``, ``TimerEmitter``, and actions.
    ``pulsarity.api.ui``: Pages, sections, controls, and ``SettingsBinding``.
    ``pulsarity.api.utils``: Compute-pool offloading and thread marshaling.

Offline Agent & Developer Documentation:
    Run ``pulsarity docs`` to list bundled Markdown plugin guides,
    ``pulsarity docs <topic>`` to read a guide, or ``pulsarity docs --all``
    to print every guide. Run ``pulsarity skill show`` / ``pulsarity skill
    path`` / ``pulsarity skill install`` / ``pulsarity skill check`` for the
    version-matched Agent Skill.
"""
