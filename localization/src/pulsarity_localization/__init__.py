"""Pulsarity Localization packs."""

import importlib.metadata
import json
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, cast
from venv import logger

import anyio
from packaging import version as _version

if TYPE_CHECKING:
    from collections.abc import Sequence

__version__ = importlib.metadata.version(__name__)
version = _version.parse(__version__)

_LOCALS_PATH = Path(files("pulsarity_localization")) / "locals"  # ty: ignore[invalid-argument-type]
_LANGUAGES: list[str] = [file.stem for file in _LOCALS_PATH.iterdir()]
_LANGUAGES.sort()


class LocalizationData(TypedDict):
    """Parsed localization data."""

    messages: dict[str, str]
    pluralization: dict[str, str]


def load_language_pack_sync(key: str) -> LocalizationData | None:
    """Loads the language pack synchronously.

    Arguments:
        key: The language pack key

    Returns:
        The language pack data
    """
    if key in _LANGUAGES:
        path = _LOCALS_PATH / f"{key}.json"
        with path.open(encoding="utf-8") as f:
            try:
                return cast("LocalizationData", json.load(f))
            except json.JSONDecodeError:
                msg = "Failed to parse localization data"
                logger.exception(msg)

    return None


async def load_language_pack_async(key: str) -> LocalizationData | None:
    """Loads the language pack asynchronously.

    Arguments:
        key: The language pack key

    Returns:
        The language pack data
    """
    if key in _LANGUAGES:
        path = _LOCALS_PATH / f"{key}.json"
        async with await anyio.open_file(path, encoding="utf-8") as f:
            data = await f.read()
            try:
                return cast("LocalizationData", json.loads(data))
            except json.JSONDecodeError:
                msg = "Failed to parse localization data"
                logger.exception(msg)

    return None


def get_language_packs() -> Sequence[str]:
    """Get the keys of all the avalible language packs the system is able to load.

    Returns:
        The sequence of language packs
    """
    return _LANGUAGES
