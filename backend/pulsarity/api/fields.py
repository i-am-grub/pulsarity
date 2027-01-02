"""Typed field schema building blocks for Pulsarity plugins.

Declare typed configuration, settings, and entity schemas using
``@field_schema`` and typed ``*_field()`` specifiers.

Invariants:
    - Subclass the subsystem's base class (``RulesetCustomFields``,
      ``TimerConfig``, ``TimerSettings``, ``NodeSettings``,
      ``EntityFieldSchema``, or ``SystemSettingsSchema``) and decorate with
      ``@field_schema``.
    - Resulting classes are frozen, slotted, keyword-only dataclasses.
    - Every ``*_field()`` specifier requires ``display_name_key``
      (a ``LocalizationKey``); ``nullable=True`` must pair with ``T | None``.
    - Use ``ChoiceProvider`` with ``choice_field()`` for dynamic options.

Example:
    ```python
    from pulsarity.api.fields import field_schema, int_field, str_field
    from pulsarity.api.localization import LocalizationNamespace
    from pulsarity.api.timing import TimerConfig

    l10n = LocalizationNamespace("my_timer")


    @field_schema
    class MyTimerConfig(TimerConfig):
        port: str = str_field(
            default="/dev/ttyUSB0",
            display_name_key=l10n.key("port"),
        )
        baud_rate: int = int_field(
            default=115200,
            min_value=9600,
            display_name_key=l10n.key("baud_rate"),
        )
    ```

Documentation:
    Run ``pulsarity docs fields`` for the full guide.
"""

from pulsarity._core.fields import (
    ChoiceProvider,
    FieldChoice,
    TextFormat,
    bool_field,
    choice_field,
    date_field,
    datetime_field,
    enum_field,
    field_schema,
    float_field,
    int_field,
    str_field,
    time_field,
)

__all__ = (
    "ChoiceProvider",
    "FieldChoice",
    "TextFormat",
    "bool_field",
    "choice_field",
    "date_field",
    "datetime_field",
    "enum_field",
    "field_schema",
    "float_field",
    "int_field",
    "str_field",
    "time_field",
)
