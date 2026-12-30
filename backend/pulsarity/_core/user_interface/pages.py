"""User Interface Pages."""

import re
from dataclasses import InitVar, dataclass, field
from typing import TYPE_CHECKING

from pulsarity._core import ctx

if TYPE_CHECKING:
    from pulsarity._core.database.permission import SystemDefaultPerms


@dataclass(eq=False, slots=True)
class UIPage:
    """Plugin-defined user interface page / route registration."""

    uid: int = field(init=False)

    name: str

    parent: InitVar[UIPage | str] = "admin"
    parent_name: str = field(default="admin", init=False)

    permission: SystemDefaultPerms | str | None = field(default=None, kw_only=True)
    auto_register: InitVar[bool] = field(default=False, kw_only=True)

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

        if not bool(re.fullmatch(r"[A-Za-z0-9\-._~]+", self.name)):
            msg = (
                "Invalid UI page name (must only contain letters, digits, "
                f"hyphens, periods, underscores, or tildes: {self.name}"
            )
            raise ValueError(msg)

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
