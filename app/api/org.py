import uuid

from flask import Blueprint, g, jsonify
from sqlalchemy import select

from .. import inputs
from ..db import get_session
from ..errors import ApiError
from ..models import OrgUnit, Role, User
from ..security import ensure_org_visible, hash_password, require, visible_org_units

bp = Blueprint("org", __name__)


def _unit(u: OrgUnit) -> dict:
    return {"id": u.id, "parent_id": u.parent_id, "code": u.code, "name": u.name, "type": u.type}


def _user(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "role": u.role.code,
        "org_unit_id": u.org_unit_id,
        "is_active": u.is_active,
    }


@bp.get("/org-units")
@require("org.view")
def list_units():
    query = select(OrgUnit).where(OrgUnit.id.in_(visible_org_units())).order_by(OrgUnit.code)
    return jsonify(inputs.paginate(query, _unit))


@bp.post("/org-units")
@require("org.manage")
def create_unit():
    data = inputs.body()
    parent = ensure_org_visible(inputs.uid(data, "parent_id"))
    unit_id = uuid.uuid4()
    unit = OrgUnit(
        id=unit_id,
        tenant_id=g.tenant.id,
        parent_id=parent.id,
        code=inputs.text(data, "code", 50),
        name=inputs.text(data, "name"),
        type=inputs.choice(data, "type", ["region", "distributor"]),
        path=f"{parent.path}{unit_id}/",
    )
    session = get_session()
    session.add(unit)
    session.commit()
    return jsonify(_unit(unit)), 201


@bp.get("/users")
@require("user.manage")
def list_users():
    query = select(User).where(User.org_unit_id.in_(visible_org_units())).order_by(User.username)
    return jsonify(inputs.paginate(query, _user))


@bp.post("/users")
@require("user.manage")
def create_user():
    data = inputs.body()
    unit = ensure_org_visible(inputs.uid(data, "org_unit_id"))
    session = get_session()
    role = session.scalar(select(Role).where(Role.code == inputs.text(data, "role", 50)))
    if not role:
        raise inputs.invalid("role", "không tồn tại")
    if not set(role.permissions) <= set(g.user.role.permissions):
        raise ApiError(403, "forbidden", "Không thể cấp vai trò có quyền cao hơn quyền của bạn")
    password = data.get("password")
    if not isinstance(password, str) or len(password) > 1024:
        raise inputs.invalid("password", "bắt buộc")
    user = User(
        tenant_id=g.tenant.id,
        username=inputs.text(data, "username", 100),
        full_name=inputs.text(data, "full_name"),
        password_hash=hash_password(password),
        role_id=role.id,
        org_unit_id=unit.id,
    )
    session.add(user)
    session.commit()
    return jsonify(_user(user)), 201
