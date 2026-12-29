"""User Interface Pages."""

import itertools
import logging
import re
from dataclasses import InitVar, dataclass, field
from functools import partial
from typing import TYPE_CHECKING, ClassVar, Self

from pulsarity._core import ctx
from pulsarity._core._protobuf import ui_pb2

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pulsarity._core.database.permission import SystemDefaultPerms

_default_names = {"admin"}

logger = logging.getLogger(__name__)


@dataclass(eq=False, slots=True)
class UIPage:
    """Plugin-defined user interface page / route registration."""

    _registered_names: ClassVar[set[str]] = _default_names.copy()

    _store: ClassVar[list[Self]] = []

    _counter: ClassVar[Iterator[int]] = itertools.count()
    uid: int = field(default_factory=partial(next, _counter), init=False)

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

        if parent.lower() not in self._registered_names:
            msg = f"UIPage with name {parent} does not exist"
            raise RuntimeError(msg)

        if not bool(re.fullmatch(r"[A-Za-z0-9\-._~]+", self.name)):
            msg = (
                "Invalid UI page name (must only contain letters, digits, "
                f"hyphens, periods, underscores, or tildes: {self.name}"
            )
            raise ValueError(msg)

        self.parent_name = parent

        if auto_register:
            self.register()

    @property
    def registered(self) -> bool:
        """The page's registration status."""
        return self in self._store

    @classmethod
    def is_name_registered(cls, page: UIPage | str) -> bool:
        """Check if a page name is registered (case-insensitive)."""
        if isinstance(page, UIPage):
            page = page.name

        return page.lower() in cls._registered_names

    def register(self) -> None:
        """Register this page to be shown in the user interface."""
        if self in self._store:
            msg = f"Page {self.name} is already registered for use."
            raise RuntimeError(msg)

        lower = self.name.lower()

        if lower in self._registered_names:
            msg = f"A UI page has already been registered with the name: {lower}"
            raise ValueError(msg)

        self._registered_names.add(lower)
        self._store.append(self)

    def unregister(self) -> None:
        """Unregister this page from the user interface."""
        if self not in self._store:
            msg = f"Page {self.name} is not registered for use."
            raise RuntimeError(msg)

        lower = self.name.lower()

        self._registered_names.remove(lower)
        self._store.remove(self)

    @classmethod
    def _clear_registered(cls) -> None:
        """UNIT TESTING ONLY: Clear all registered pages in the class store."""
        cls._store.clear()
        cls._registered_names = _default_names.copy()

    @classmethod
    def store_to_message(cls) -> ui_pb2.UIPages:
        """Convert the store data to a protobuf message."""
        scopes = ctx.user_permissions_ctx.get(frozenset())
        pages = (
            ui_pb2.UIPage(
                element_id=page.uid, parent_name=page.parent_name, name=page.name
            )
            for page in cls._store
            if page.permission is None or page.permission in scopes
        )
        return ui_pb2.UIPages(pages=pages)
