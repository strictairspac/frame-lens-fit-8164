from dataclasses import dataclass
from hmac import compare_digest
import os

from app.errors import Forbidden, Unauthenticated

ROLE_PERMISSIONS = {
    "viewer": frozenset({"search", "feedback", "workflow"}),
    "editor": frozenset({"search", "feedback", "edit", "preview", "workflow"}),
    "publisher": frozenset({"search", "feedback", "edit", "preview", "workflow", "publish", "audit"}),
}


@dataclass(frozen=True)
class Actor:
    name: str
    role: str

    def require(self, permission):
        if permission not in ROLE_PERMISSIONS.get(self.role, ()):
            raise Forbidden(f"Permission required: {permission}")


def from_environment():
    roles = {}
    for role in ROLE_PERMISSIONS:
        token = os.environ.get(f"CATALOG_{role.upper()}_TOKEN", "")
        if token:
            if len(token) < 24 or len(token) > 256 or not token.isascii() or any(ch.isspace() for ch in token):
                raise ValueError(f"Invalid access token for {role}")
            if any(compare_digest(token, existing) for existing in roles):
                raise ValueError("Access tokens must be distinct")
            roles[token] = cli_actor(os.environ.get(f"CATALOG_{role.upper()}_ACTOR", f"http-{role}"), role)
    if len(roles) != len(ROLE_PERMISSIONS):
        raise ValueError("Set designated viewer, editor and publisher tokens before serving")
    return roles


def authenticate(header, tokens):
    scheme, _, candidate = (header or "").partition(" ")
    if scheme.lower() != "bearer" or not candidate.isascii() or len(candidate) > 256:
        raise Unauthenticated("Valid bearer token required")
    for token, actor in tokens.items():
        if compare_digest(candidate, token):
            return actor
    raise Unauthenticated("Valid bearer token required")


def cli_actor(name, role):
    if not name or len(name) > 80 or any(ord(ch) < 32 for ch in name):
        raise ValueError("Invalid terminal actor")
    if role not in ROLE_PERMISSIONS:
        raise ValueError("Invalid terminal role")
    return Actor(name, role)
