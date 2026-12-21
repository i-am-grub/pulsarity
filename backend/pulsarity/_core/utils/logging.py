"""Custom logging configs."""

import logging.handlers
from typing import Any, Literal


class AutoQueueListener(logging.handlers.QueueListener):
    """Auto starting Queue listener."""

    def __init__(self, queue, *handlers, respect_handler_level: bool = True):
        super().__init__(queue, *handlers, respect_handler_level=respect_handler_level)
        self.start()


def generate_default_config(
    level: Literal["INFO", "DEBUG"] = "INFO",
) -> dict[str, Any]:
    """Generates the default logging config for the server.

    Args:
        level: The logging level to use. Defaults to "INFO".

    Returns:
        The default dict config
    """
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "standard": {"format": "%(asctime)s [%(levelname)s]: %(message)s"},
            "detailed": {
                "format": (
                    "%(asctime)s [%(levelname)s|%(module)s|L%(lineno)d]: %(message)s"
                ),
                "datefmt": "%Y-%m%dT%H:%M:%S%z",
            },
        },
        "handlers": {
            "stdout": {
                "level": level,
                "formatter": "standard",
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stdout",
            },
            "file": {
                "level": level,
                "formatter": "detailed",
                "class": "logging.handlers.TimedRotatingFileHandler",
                "filename": "logs/pulsarity.log",
                "when": "midnight",
                "interval": 1,
                "backupCount": 10,
            },
            "queue_handler": {
                "class": "logging.handlers.QueueHandler",
                "listener": "pulsarity._core.utils.logging.AutoQueueListener",
                "handlers": ["stdout", "file"],
                "respect_handler_level": True,
            },
        },
        "root": {
            "handlers": ["queue_handler"],
            "level": "INFO",
        },
        "loggers": {
            "pulsarity": {
                "handlers": ["queue_handler"],
                "level": level,
                "propagate": False,
            },
            "tortoise": {
                "handlers": ["queue_handler"],
                "level": "WARNING",
                "propagate": False,
            },
            "_granian": {
                "handlers": ["queue_handler"],
                "level": "INFO",
                "propagate": False,
            },
        },
    }
