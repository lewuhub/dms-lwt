"""Kết nối CSDL và ràng buộc tenant.

Mỗi giao dịch đặt biến `app.tenant_id`; chính sách RLS của PostgreSQL dựa vào biến này
để chỉ cho thấy dữ liệu của đúng tenant, kể cả khi một câu truy vấn quên lọc tenant_id.
"""

import uuid

from flask import Flask, current_app, g
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

_SET_TENANT = text("SELECT set_config('app.tenant_id', :tenant_id, true)")


class TenantSession(Session):
    pass


@event.listens_for(TenantSession, "after_begin")
def _apply_tenant(session, transaction, connection):
    tenant_id = session.info.get("tenant_id")
    if tenant_id:
        connection.execute(_SET_TENANT, {"tenant_id": str(tenant_id)})


def bind_tenant(session: Session, tenant_id: uuid.UUID) -> None:
    session.info["tenant_id"] = tenant_id
    session.execute(_SET_TENANT, {"tenant_id": str(tenant_id)})


def make_session_factory(url: str, pool_size: int = 4) -> sessionmaker:
    engine = create_engine(
        url, pool_size=pool_size, max_overflow=0, pool_pre_ping=True, pool_recycle=1800
    )
    return sessionmaker(engine, class_=TenantSession, expire_on_commit=False)


def init_app(app: Flask) -> None:
    app.extensions["db"] = make_session_factory(
        app.config["DATABASE_URL"], app.config["DB_POOL_SIZE"]
    )

    @app.teardown_appcontext
    def close_session(_exc):
        session = g.pop("db_session", None)
        if session is not None:
            session.close()


def get_session() -> Session:
    if "db_session" not in g:
        g.db_session = current_app.extensions["db"]()
    return g.db_session
