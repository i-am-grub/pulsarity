"""User Interface Pages."""

import re
from dataclasses import InitVar, dataclass, field
from typing import TYPE_CHECKING, Final, final

from pulsarity._core import ctx
from pulsarity._core.fields import validate_localization_key

if TYPE_CHECKING:
    from pulsarity._core.database.permission import SystemPerms
    from pulsarity._core.localization import LocalizationKey

_PAGE_NAME_RE: Final = re.compile(r"[A-Za-z0-9._~-]+")


@final
@dataclass(eq=False, slots=True)
class UIPage:
    """Plugin-defined user interface page / route registration."""

    uid: int = field(init=False)
    """Unique page identifier assigned by `ctx.ui_registry`."""
    name: str
    """URL-safe route segment identifying this page."""
    parent: InitVar[UIPage | str] = "admin"
    """Parent page or route name under which this page is mounted."""
    parent_name: str = field(default="admin", init=False)
    """Resolved route name of the parent page."""
    title_key: LocalizationKey | None = field(default=None, kw_only=True)
    """Optional localization key for the page display title."""
    permission: SystemPerms | str | None = field(default=None, kw_only=True)
    """Optional permission scope required to access this page."""

    auto_register: InitVar[bool] = field(default=False, kw_only=True)
    """Whether to register the page automatically after initialization."""

    def __post_init__(
        self,
        parent: UIPage | str,
        auto_register: bool,
    ) -> None:
        if isinstance(parent, UIPage):
            parent = parent.name

        if not ctx.ui_registry.is_page_name_registered(parent):
            msg = f"UIPage with name {parent} does not exist"
            raise RuntimeError(msg)

        if _PAGE_NAME_RE.fullmatch(self.name) is None:
            msg = (
                "Invalid UI page name (must only contain letters, digits, "
                f"hyphens, periods, underscores, or tildes: {self.name}"
            )
            raise ValueError(msg)

        if self.title_key is not None:
            validate_localization_key(self.title_key, name="title_key")

        self.parent_name = parent
        self.uid = ctx.ui_registry.next_uid()

        if auto_register:
            self.register()

    @property
    def registered(self) -> bool:
        """The page's registration status."""
        return ctx.ui_registry.is_page_registered(self)

    def register(self) -> None:
        """Register this page to be shown in the user interface."""
        ctx.ui_registry.register_page(self)

    def unregister(self) -> None:
        """Unregister this page from the user interface."""
        ctx.ui_registry.unregister_page(self)
