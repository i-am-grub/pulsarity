"""Public localization registration API for Pulsarity plugins."""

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
