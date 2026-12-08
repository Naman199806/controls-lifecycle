"""In-memory stand-in for store.personas (same rules, errors and defaults). Shared by route and e2e tests.
The real repository, with RLS, is covered in packages/store/tests/test_personas_db.py."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from store import personas as real
from store.errors import StoreNotFound
from store.tenants import MANAGER_ROLES, TenantForbidden

_UNSET = real._UNSET


class FakePersonas:
    PERSONAS = real.PERSONAS
    LINE_ROLES = real.LINE_ROLES

    def __init__(self, db):
        self.db = db
        self.members: dict[tuple[str, str], str] = {}                 # (tenant, user) -> tenant role
        self.profiles: dict[tuple[str, str], tuple[str, UUID | None, datetime]] = {}
        self.assign: dict[tuple[str, str, str], real.LineAssignment] = {}
        self._tick = 0

    # test setup
    def add_member(self, tenant_id, user_id, role="member"):
        self.members[(str(tenant_id), str(user_id))] = role

    def _now(self):
        self._tick += 1
        return datetime(2026, 12, 8, tzinfo=timezone.utc) + timedelta(seconds=self._tick)

    def _role(self, s, user_id):
        return self.members.get((str(s.tenant_id), str(user_id)))

    def _member(self, s, user_id):
        role = self._role(s, user_id)
        if role is None:
            raise StoreNotFound(f"user {user_id} is not a member of this tenant")
        return role

    def _admin(self, s, action):
        if self._role(s, s.user_id) not in MANAGER_ROLES:
            raise TenantForbidden(f"only an owner or admin can {action}")

    def lines_for(self, s, user_id=None):
        uid = str(user_id or s.user_id)
        got = [a for (t, _, u), a in self.assign.items() if t == str(s.tenant_id) and u == uid]
        return sorted(got, key=lambda a: (a.created_at, str(a.line_id)))

    def get_profile(self, s, user_id=None):
        uid = str(user_id or s.user_id)
        role = self._member(s, uid)
        row = self.profiles.get((str(s.tenant_id), uid))
        lines = self.lines_for(s, uid)
        chosen = row[1] if row else None
        return real.Profile(user_id=UUID(uid), tenant_role=role,
                            persona=row[0] if row else real.default_persona(role),
                            persona_source="chosen" if row else "default", chosen_home_line_id=chosen,
                            home_line_id=real.resolve_home_line(chosen, lines), lines=lines,
                            updated_at=row[2] if row else None)

    def set_profile(self, s, user_id, *, persona=_UNSET, home_line_id=_UNSET):
        if str(user_id) != str(s.user_id):
            self._admin(s, "change another member's persona")
        role = self._member(s, user_id)
        if persona is not _UNSET:
            real.check_persona(persona)
        if home_line_id not in (_UNSET, None):
            self.db.get(s, "line", home_line_id)
        key = (str(s.tenant_id), str(user_id))
        cur = self.profiles.get(key)
        p = persona if persona is not _UNSET else (cur[0] if cur else real.default_persona(role))
        h = home_line_id if home_line_id is not _UNSET else (cur[1] if cur else None)
        self.profiles[key] = (p, UUID(str(h)) if h else None, self._now())
        return self.get_profile(s, user_id)

    def reset_profile(self, s, user_id):
        if str(user_id) != str(s.user_id):
            self._admin(s, "reset another member's persona")
        self._member(s, user_id)
        self.profiles.pop((str(s.tenant_id), str(user_id)), None)
        return self.get_profile(s, user_id)

    def list_profiles(self, s):
        users = sorted(u for (t, u) in self.members if t == str(s.tenant_id))
        return [self.get_profile(s, u) for u in users]

    def list_line_people(self, s, line_id):
        self.db.get(s, "line", line_id)
        got = [a for (t, l, _), a in self.assign.items() if t == str(s.tenant_id) and l == str(line_id)]
        return sorted(got, key=lambda a: (a.role != "owner", a.created_at))

    def assign_line(self, s, line_id, user_id, role="owner"):
        real.check_line_role(role)
        self._admin(s, "assign lines")
        self.db.get(s, "line", line_id)
        self._member(s, user_id)
        key = (str(s.tenant_id), str(line_id), str(user_id))
        old = self.assign.get(key)
        a = real.LineAssignment(line_id=UUID(str(line_id)), user_id=UUID(str(user_id)), role=role,
                                created_at=old.created_at if old else self._now(), confirmed=True)
        self.assign[key] = a
        return a

    def set_my_lines(self, s, line_ids, role="owner"):
        real.check_line_role(role)
        self._member(s, s.user_id)
        wanted = list(dict.fromkeys(str(x) for x in line_ids))
        for lid in wanted:
            self.db.get(s, "line", lid)
        t, u = str(s.tenant_id), str(s.user_id)
        for key in [k for k in self.assign if k[0] == t and k[2] == u and k[1] not in wanted]:
            del self.assign[key]
        for lid in wanted:
            self.assign.setdefault((t, lid, u), real.LineAssignment(line_id=UUID(lid), user_id=UUID(u), role=role,
                                                                     created_at=self._now(), confirmed=False))
        return self.lines_for(s)

    def unassign_line(self, s, line_id, user_id):
        self._admin(s, "assign lines")
        if self.assign.pop((str(s.tenant_id), str(line_id), str(user_id)), None) is None:
            raise StoreNotFound("that member is not on this line")
