import uuid
from datetime import UTC, datetime, timedelta
from functools import wraps

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from flask import current_app, g, request
from sqlalchemy import Select, select

from .db import bind_tenant, get_session
from .errors import ApiError
from .models import OrgUnit, Tenant, User

PERMISSIONS = {
    "org.view", "org.manage", "user.manage",
    "customer.view", "customer.create", "customer.approve", "customer.report",
    "product.view", "product.manage",
    "price.view", "price.manage",
    "price.sell_out.view",  # Head Office không được cấp: ẩn giá sell-out của NPP
}  # fmt: skip

DEFAULT_ROLES = {
    "admin": ("Quản trị hệ thống", PERMISSIONS),
    "ho": (
        "Head Office",
        PERMISSIONS - {"price.sell_out.view", "user.manage", "customer.create"},
    ),
    "npp": (
        "Quản lý NPP",
        PERMISSIONS - {"org.manage", "user.manage", "product.manage"},
    ),
    "nvbh": (
        "Nhân viên bán hàng",
        {
            "customer.view", "customer.create",
            "product.view", "price.view", "price.sell_out.view",
        },
    ),
}  # fmt: skip

PLAN_RANK = {"basic": 0, "advance": 1, "premium": 2}

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("khong-dung-de-dang-nhap")


def hash_password(password: str) -> str:
    if len(password) < 10:
        raise ApiError(422, "weak_password", "Mật khẩu phải có ít nhất 10 ký tự")
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    # Luôn băm một lần để thời gian phản hồi không lộ tài khoản có tồn tại hay không.
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def issue_token(user: User, kind: str) -> str:
    cfg = current_app.config
    ttl = (
        timedelta(minutes=cfg["ACCESS_TOKEN_MINUTES"])
        if kind == "access"
        else timedelta(days=cfg["REFRESH_TOKEN_DAYS"])
    )
    claims = {
        "sub": str(user.id),
        "tid": str(user.tenant_id),
        "ver": user.token_version,
        "typ": kind,
        "exp": datetime.now(UTC) + ttl,
    }
    return jwt.encode(claims, cfg["JWT_SECRET"], algorithm="HS256")


def authenticate(token: str, kind: str) -> User:
    denied = ApiError(401, "unauthorized", "Phiên đăng nhập không hợp lệ hoặc đã hết hạn")
    try:
        claims = jwt.decode(
            token,
            current_app.config["JWT_SECRET"],
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        if claims["typ"] != kind:
            raise denied
        tenant_id, user_id = uuid.UUID(claims["tid"]), uuid.UUID(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as e:
        raise denied from e

    session = get_session()
    bind_tenant(session, tenant_id)
    tenant = session.get(Tenant, tenant_id)
    user = session.get(User, user_id)
    if (
        not tenant
        or not tenant.is_active
        or not user
        or not user.is_active
        or user.token_version != claims["ver"]
    ):
        raise denied
    g.tenant, g.user = tenant, user
    return user


def can(permission: str) -> bool:
    return permission in g.user.role.permissions


def require(permission: str | None = None, plan: str = "basic"):
    """Bắt buộc đăng nhập, có quyền và tenant đang dùng gói đủ cao."""

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            scheme, _, token = request.headers.get("Authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not token:
                raise ApiError(401, "unauthorized", "Cần đăng nhập")
            authenticate(token, "access")
            if permission and not can(permission):
                raise ApiError(403, "forbidden", "Bạn không có quyền thực hiện chức năng này")
            if PLAN_RANK[g.tenant.plan] < PLAN_RANK[plan]:
                raise ApiError(403, "plan_required", f"Chức năng này cần gói {plan} trở lên")
            return view(*args, **kwargs)

        return wrapper

    return decorator


def visible_org_units() -> Select:
    """Đơn vị của người dùng và toàn bộ đơn vị cấp dưới."""
    return select(OrgUnit.id).where(OrgUnit.path.startswith(g.user.org_unit.path))


def ensure_org_visible(org_unit_id: uuid.UUID) -> OrgUnit:
    unit = get_session().scalar(
        select(OrgUnit).where(OrgUnit.id == org_unit_id, OrgUnit.id.in_(visible_org_units()))
    )
    if not unit:
        raise ApiError(404, "not_found", "Không tìm thấy đơn vị")
    return unit
