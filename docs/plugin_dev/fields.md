# Typed Field Schemas

Pulsarity plugins declare configurable settings, startup parameters, and custom
options using {py:mod}`pulsarity.api.fields`. Every schema decorated with
{py:func}`~pulsarity.api.fields.field_schema` becomes a frozen, slotted,
keyword-only dataclass whose constraints are enforced both at type-check time
and at runtime—and projected automatically into Pulsarity's UI controls.

## Specifiers & Constraints

Subclass the subsystem's schema base (such as
{py:class}`~pulsarity.api.ruleset.RulesetCustomFields`,
{py:class}`~pulsarity.api.timing.TimerConfig`,
{py:class}`~pulsarity.api.timing.TimerSettings`, or
{py:class}`~pulsarity.api.timing.NodeSettings`) and declare fields with typed
specifiers:

| Specifier | Python Type | Constraints & UI Hints |
| :--- | :--- | :--- |
| {py:func}`~pulsarity.api.fields.bool_field` | `bool` | `display_name_key`, `description_key` |
| {py:func}`~pulsarity.api.fields.int_field` | `int` | `min`, `max`, `step`, `use_slider` (requires `min` & `max`) |
| {py:func}`~pulsarity.api.fields.float_field` | `float` | `min`, `max`, `step`, `use_slider` (finite only; requires `min` & `max`) |
| {py:func}`~pulsarity.api.fields.str_field` | `str` | `max_length`, `text_format` ({py:class}`~pulsarity.api.fields.TextFormat`) |
| {py:func}`~pulsarity.api.fields.date_field` | `datetime.date` | Rejects `datetime.datetime` |
| {py:func}`~pulsarity.api.fields.time_field` | `datetime.time` | Exact `datetime.time` |
| {py:func}`~pulsarity.api.fields.datetime_field` | `datetime.datetime` | Exact `datetime.datetime` |
| {py:func}`~pulsarity.api.fields.enum_field` | `Enum` subclass | Options derived from enum members |
| {py:func}`~pulsarity.api.fields.choice_field` | `str \| int \| float` | Static `Sequence[FieldChoice[T]]` or sync/async `ChoiceProvider[T]`, `allow_custom` |

All specifiers strictly require `display_name_key`
({py:class}`~pulsarity.api.localization.LocalizationKey`) and accept optional
`description_key` and `nullable=True` (with a `T | None` type annotation) to
allow `None` values.

## Example

```python
from enum import Enum

from pulsarity.api.fields import (
    FieldChoice,
    TextFormat,
    bool_field,
    choice_field,
    enum_field,
    field_schema,
    int_field,
    str_field,
)
from pulsarity.api.localization import LocalizationNamespace
from pulsarity.api.timing import TimerConfig

l10n = LocalizationNamespace("example_plugin")


class Band(Enum):
    RACEBAND = "R"
    FATSHARK = "F"


async def list_ports() -> tuple[FieldChoice[str], ...]:
    return (FieldChoice("USB 0", "/dev/ttyUSB0"),)


@field_schema
class ExampleConfig(TimerConfig):
    port: str = choice_field(
        display_name_key=l10n.key("serial_port"),
        choices=list_ports,
        allow_custom=True,
    )
    band: Band = enum_field(
        default=Band.RACEBAND,
        display_name_key=l10n.key("video_band"),
    )
    gain: int = int_field(
        default=50,
        display_name_key=l10n.key("receiver_gain"),
        min=0,
        max=100,
        step=5,
        use_slider=True,
    )
    endpoint: str = str_field(
        default="https://example.local",
        display_name_key=l10n.key("webhook_url"),
        text_format=TextFormat.URL,
    )
    enabled: bool = bool_field(
        default=True,
        display_name_key=l10n.key("enabled"),
    )
```
