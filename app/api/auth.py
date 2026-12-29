from flask import Blueprint, g, jsonify
from sqlalchemy import select

from .. import inputs
from ..db import bind_tenant, get_session
from ..errors import ApiError
from ..models import Tenant, User
from ..security import authenticate, hash_password, issue_token, require, verify_password

bp = Blueprint("auth", __name__)


def _tokens(user: User):
    return jsonify(
        access_token=issue_token(user, "access"), refresh_token=issue_token(user, "refresh")
    )


@bp.get("/tenants/<slug>/branding")
def branding(slug):
    """Công khai: trang đăng nhập cần logo và màu trước khi có phiên."""
    tenant = get_session().scalar(select(Tenant).where(Tenant.slug == slug, Tenant.is_active))
    if not tenant:
        raise ApiError(404, "not_found", "Không tìm thấy công ty")
    return jsonify(name=tenant.name, branding=tenant.branding)


@bp.post("/auth/login")
def login():
    data = inputs.body()
    slug = inputs.text(data, "tenant", 50)
    username = inputs.text(data, "username", 100)
    password = data.get("password")
    if not isinstance(password, str) or not 0 < len(password) <= 1024:
        raise inputs.invalid("password", "bắt buộc")

    session = get_session()
    user = None
    tenant = session.scalar(select(Tenant).where(Tenant.slug == slug, Tenant.is_active))
    if tenant:
        bind_tenant(session, tenant.id)
        user = session.scalar(select(User).where(User.username == username, User.is_active))
    if not verify_password(user.password_hash if user else None, password):
        raise ApiError(401, "bad_credentials", "Sai công ty, tài khoản hoặc mật khẩu")
    return _tokens(user)


@bp.post("/auth/refresh")
def refresh():
    return _tokens(authenticate(inputs.text(inputs.body(), "refresh_token", 2000), "refresh"))


@bp.post("/auth/change-password")
@require()
def change_password():
    data = inputs.body()
    old, new = data.get("old_password"), data.get("new_password")
    if not isinstance(old, str) or not isinstance(new, str) or len(new) > 1024:
        raise inputs.invalid("new_password", "không hợp lệ")
    if not verify_password(g.user.password_hash, old):
        raise ApiError(400, "bad_credentials", "Mật khẩu cũ không đúng")
    g.user.password_hash = hash_password(new)
    g.user.token_version += 1
    get_session().commit()
    return _tokens(g.user)


@bp.get("/auth/me")
@require()
def me():
    return jsonify(
        id=g.user.id,
        username=g.user.username,
        full_name=g.user.full_name,
        role=g.user.role.code,
        permissions=sorted(g.user.role.permissions),
        org_unit={"id": g.user.org_unit.id, "name": g.user.org_unit.name},
        tenant={"slug": g.tenant.slug, "name": g.tenant.name, "plan": g.tenant.plan},
        branding=g.tenant.branding,
    )
