"""Identity from upstream headers (an auth proxy in production; the UI's user switcher locally)."""

from fastapi import Header, HTTPException

from yuno.domain.models import Principal, Role

# Seeded local users. In production the proxy sets X-User and X-Roles from the IdP.
LOCAL_USERS = {"ana": {Role.operator}, "ben": {Role.approver}, "admin": {Role.operator, Role.approver}}


def current_principal(x_user: str | None = Header(default=None), x_roles: str | None = Header(default=None)) -> Principal:
    user = (x_user or "ana").strip()
    if x_roles:
        roles = {Role(r.strip()) for r in x_roles.split(",") if r.strip() in Role.__members__}
    else:
        roles = LOCAL_USERS.get(user, {Role.operator})
    return Principal(user=user, roles=roles)


def require(principal: Principal, role: Role) -> None:
    if role not in principal.roles:
        raise HTTPException(403, f"{principal.user} lacks the {role.value} role")
