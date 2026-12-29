from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from ..db import get_session

bp = Blueprint("health", __name__)


@bp.get("/healthz")
def healthz():
    return jsonify(status="ok")


@bp.get("/readyz")
def readyz():
    """Sẵn sàng khi kết nối được CSDL VÀ RLS thật sự có hiệu lực với tài khoản đang dùng.

    Nếu ai đó cấu hình nhầm tài khoản chủ sở hữu/superuser, việc cách ly tenant sẽ mất
    tác dụng mà không báo lỗi; kiểm tra này làm lần deploy đó thất bại.
    """
    release = current_app.config["RELEASE"]
    try:
        isolated = get_session().scalar(text("SELECT row_security_active('customers')"))
    except Exception:
        current_app.logger.exception("Kiểm tra CSDL thất bại")
        return jsonify(status="database_unavailable", release=release), 503
    if not isolated:
        return jsonify(status="tenant_isolation_disabled", release=release), 503
    return jsonify(status="ok", release=release)
