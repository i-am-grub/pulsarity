"""Pulsarity command-line entry point."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pulsarity._core.cli import run_cli

if TYPE_CHECKING:
    from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Pulsarity CLI."""
    return run_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
