"""Declarative user interface building blocks for Pulsarity plugins.

Compose admin and plugin pages from ``Page``, ``Section``, ``Group``, typed
input controls (``BoolField``, ``IntField``, ``StrField``, etc.), and action
elements (``Button``, ``Markdown``).

Invariants:
    - Compose declaratively in hierarchy order:
      ``Page`` (attached to ``AdminPage.ADMIN`` or a parent ``Page``) ->
      ``Section`` -> ``Group`` / field & action controls.
    - Bind persisted system settings with ``SettingsBinding(store)`` or
      arbitrary schemas with ``SchemaBinding``.
    - Guard pages, sections, or groups with ``permission=SystemPerms.<...>``
      or a registered plugin permission key.

Example:
    ```python
    from pulsarity.api.localization import LocalizationNamespace
    from pulsarity.api.ui import AdminPage, Markdown, Page, Section

    l10n = LocalizationNamespace("my_plugin")

    PAGE = Page(
        "my_plugin",
        title_key=l10n.key("title"),
        parent=AdminPage.ADMIN,
    )
    SECTION = Section(
        l10n.key("section_title"),
        children=(Markdown(l10n.key("overview")),),
    )
    ```

Documentation:
    Run ``pulsarity docs ui`` for the full guide.
"""

from pulsarity._core.user_interface.public import (
    AdminPage,
    BoolField,
    Button,
    ChoiceField,
    DateField,
    DatetimeField,
    EnumField,
    FloatField,
    Group,
    IntField,
    Markdown,
    Page,
    SchemaBinding,
    Section,
    SettingsBinding,
    StrField,
    TimeField,
    ValueField,
)

__all__ = (
    "AdminPage",
    "BoolField",
    "Button",
    "ChoiceField",
    "DateField",
    "DatetimeField",
    "EnumField",
    "FloatField",
    "Group",
    "IntField",
    "Markdown",
    "Page",
    "SchemaBinding",
    "Section",
    "SettingsBinding",
    "StrField",
    "TimeField",
    "ValueField",
)
