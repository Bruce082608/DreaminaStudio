"""Role constants and authorization predicates.

The platform has three user roles:
- ``super_admin``: the sole developer account (``DREAMINA_ADMIN_EMAIL``). Has full
  console access, can promote/demote normal users to ``admin``, grant credits to
  themselves, and bind/manage Jimeng CLI accounts.
- ``admin``: delegated administrators promoted by the super admin. They share
  console and unlimited-concurrency privileges, except they cannot change roles,
  grant/approve credits for themselves, or access Jimeng account binding.
- ``user``: regular creator accounts.
"""
from typing import Optional

SUPER_ADMIN_ROLE = "super_admin"
ADMIN_ROLE = "admin"
USER_ROLE = "user"

ADMIN_ROLES = frozenset({ADMIN_ROLE, SUPER_ADMIN_ROLE})
ASSIGNABLE_ROLES = frozenset({USER_ROLE, ADMIN_ROLE})


def normalize_role(role: Optional[str]) -> str:
    return (role or "").strip().lower()


def is_super_admin_role(role: Optional[str]) -> bool:
    return normalize_role(role) == SUPER_ADMIN_ROLE


def is_admin_role(role: Optional[str]) -> bool:
    return normalize_role(role) in ADMIN_ROLES
