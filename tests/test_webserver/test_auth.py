"""Tests for HTTP authentication and permission enforcement."""

from typing import TYPE_CHECKING

from pulsarity._core._protobuf import http_pb2
from pulsarity._core.database import Permission, Role, SystemDefaultPerms, User
from pulsarity._core.webserver._status_codes import HTTPStatusCodes

if TYPE_CHECKING:
    from httpx2 import AsyncClient


async def test_webserver_unauthorized(client: AsyncClient) -> None:
    """Verify accessing a privileged route without logging in returns 401."""
    response = await client.get("/pilots")
    assert response.status_code == HTTPStatusCodes.UNAUTHORIZED


async def test_webserver_lack_permissions(client: AsyncClient) -> None:
    """Verify authenticated access without the required permission returns 403."""
    permissions = [
        permission
        for permission in await Permission.all()
        if permission.value != SystemDefaultPerms.READ_PILOTS
    ]

    role = await Role.create(name="TEST")
    await role.add_permissions(*permissions)

    user = await User.create(username="foo")
    await user.roles.add(role)
    await User.update_user_password(user.auth_id, "bar")

    message = http_pb2.LoginRequest(username="foo", password="bar")
    response = await client.post(
        "/login",
        content=message.SerializeToString(),
        headers={"Content-Type": "application/x-protobuf"},
    )

    assert response.status_code == HTTPStatusCodes.OK
    assert response.cookies

    response = await client.get("/pilots")
    assert response.status_code == HTTPStatusCodes.FORBIDDEN


async def test_webserver_authorized(authed_client: AsyncClient) -> None:
    """Verify accessing a route with valid credentials and permissions returns 200."""
    response = await authed_client.get("/pilots")
    assert response.status_code == HTTPStatusCodes.OK
