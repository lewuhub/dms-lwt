"""Lệnh quản trị, chạy bằng tài khoản chủ sở hữu CSDL (MIGRATION_DATABASE_URL).

python -m app.cli create-tenant --slug demo --name "Công ty Demo" --plan basic --admin admin
"""

import argparse
import getpass
import os
import re
import sys
import uuid

from .db import make_session_factory
from .errors import ApiError
from .models import OrgUnit, Role, Tenant, User
from .security import DEFAULT_ROLES, PLAN_RANK, hash_password


def create_tenant(session, slug: str, name: str, plan: str, admin: str, password: str) -> Tenant:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,49}", slug):
        raise ApiError(422, "invalid_input", "slug chỉ gồm a-z, 0-9 và dấu gạch ngang")
    tenant = Tenant(slug=slug, name=name, plan=plan, branding={"primary_color": "#0B5FFF"})
    session.add(tenant)
    session.flush()
    unit_id = uuid.uuid4()
    session.add(
        OrgUnit(
            id=unit_id, tenant_id=tenant.id, code="HO", name=name, type="company",
            path=f"/{unit_id}/",
        )
    )  # fmt: skip
    roles = {
        code: Role(tenant_id=tenant.id, code=code, name=title, permissions=sorted(perms))
        for code, (title, perms) in DEFAULT_ROLES.items()
    }
    session.add_all(roles.values())
    session.flush()
    session.add(
        User(
            tenant_id=tenant.id, username=admin, full_name="Quản trị viên",
            password_hash=hash_password(password), role_id=roles["admin"].id, org_unit_id=unit_id,
        )
    )  # fmt: skip
    session.commit()
    return tenant


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-tenant")
    p.add_argument("--slug", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--plan", choices=list(PLAN_RANK), default="basic")
    p.add_argument("--admin", default="admin")
    args = parser.parse_args()

    password = getpass.getpass("Mật khẩu quản trị (ít nhất 10 ký tự): ")
    if password != getpass.getpass("Nhập lại: "):
        sys.exit("Hai lần nhập không khớp")
    with make_session_factory(os.environ["MIGRATION_DATABASE_URL"])() as session:
        try:
            create_tenant(session, args.slug, args.name, args.plan, args.admin, password)
        except ApiError as e:
            sys.exit(e.message)
    print(f"Đã tạo tenant '{args.slug}', tài khoản '{args.admin}'")


if __name__ == "__main__":
    main()
