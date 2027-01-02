"""Localization pack registration and ``LocalizationKey`` helpers.

Register plugin translation packs via ``register_localizations`` or
``register_localization_dir`` and reference keys with ``LocalizationKey``.

Invariants:
    - ``namespace`` and message keys must be 1-64 characters matching
      ``[a-z0-9_-]``.
    - ``en-us`` is the required default and fallback locale; every key defined
      in any secondary locale must also exist in ``en-us``.
    - Registration returns a ``LocalizationNamespace`` handle whose
      ``.key("...")`` method produces typed ``LocalizationKey`` instances.

Example:
    ```python
    from pulsarity.api.localization import (
        LocalizationPack,
        register_localizations,
    )

    l10n = register_localizations(
        "my_plugin",
        en_us=LocalizationPack(messages={"title": "My Plugin"}),
    )
    TITLE_KEY = l10n.key("title")
    ```

Documentation:
    Run ``pulsarity docs localization`` for the full guide.
"""

from pulsarity._core.localization import (
    LocalizationKey,
    LocalizationNamespace,
    LocalizationPack,
    register_localization_dir,
    register_localizations,
)

__all__ = (
    "LocalizationKey",
    "LocalizationNamespace",
    "LocalizationPack",
    "register_localization_dir",
    "register_localizations",
)
