import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import request
from sqlalchemy import Select, func, select

from .db import get_session
from .errors import ApiError


def invalid(field: str, message: str) -> ApiError:
    return ApiError(422, "invalid_input", f"{field}: {message}")


def body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "bad_json", "Nội dung gửi lên phải là JSON object")
    return data


def _missing(data, field, required):
    if data.get(field) in (None, ""):
        if required:
            raise invalid(field, "bắt buộc")
        return True
    return False


def text(data, field, max_len=200, required=True) -> str | None:
    if _missing(data, field, required):
        return None
    value = data[field]
    if not isinstance(value, str) or not value.strip():
        raise invalid(field, "phải là chuỗi không rỗng")
    if len(value.strip()) > max_len:
        raise invalid(field, f"tối đa {max_len} ký tự")
    return value.strip()


def choice(data, field, options) -> str:
    value = text(data, field)
    if value not in options:
        raise invalid(field, f"phải là một trong: {', '.join(options)}")
    return value


def uid(data, field, required=True) -> uuid.UUID | None:
    if _missing(data, field, required):
        return None
    try:
        return uuid.UUID(str(data[field]))
    except ValueError as e:
        raise invalid(field, "không phải UUID") from e


def number(data, field, low=None, high=None, required=True) -> Decimal | None:
    if _missing(data, field, required):
        return None
    try:
        value = Decimal(str(data[field]))
    except InvalidOperation as e:
        raise invalid(field, "phải là số") from e
    if (
        not value.is_finite()
        or (low is not None and value < low)
        or (high is not None and value > high)
    ):
        raise invalid(field, "nằm ngoài khoảng cho phép")
    return value


def day(data, field) -> date:
    try:
        return date.fromisoformat(text(data, field))
    except ValueError as e:
        raise invalid(field, "phải theo dạng YYYY-MM-DD") from e


def paginate(query: Select, serialize) -> dict:
    limit = min(max(request.args.get("limit", 50, int), 1), 200)
    offset = max(request.args.get("offset", 0, int), 0)
    session = get_session()
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = session.scalars(query.limit(limit).offset(offset))
    return {"items": [serialize(r) for r in rows], "total": total, "limit": limit, "offset": offset}
