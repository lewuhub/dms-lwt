"""Test chạy trên PostgreSQL thật vì cách ly tenant nằm ở RLS.

Cần TEST_ADMIN_URL: tài khoản superuser, ví dụ postgresql+psycopg://postgres:postgres@localhost/postgres
"""

import os
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from app import create_app
from app.cli import create_tenant
from app.db import make_session_factory

ADMIN_URL = make_url(
    os.environ.get("TEST_ADMIN_URL", "postgresql+psycopg://postgres:postgres@localhost/postgres")
)
PASSWORD = "mat-khau-test-123"


@pytest.fixture(scope="session")
def urls():
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        for role in ("dms_owner", "dms_app"):
            c.exec_driver_sql(
                f"DO $$ BEGIN CREATE ROLE {role}; EXCEPTION WHEN duplicate_object THEN END $$"
            )
            c.exec_driver_sql(f"ALTER ROLE {role} LOGIN PASSWORD 'test'")
        c.exec_driver_sql("DROP DATABASE IF EXISTS dms_test WITH (FORCE)")
        c.exec_driver_sql("CREATE DATABASE dms_test OWNER dms_owner")

    def url(user):
        return ADMIN_URL.set(username=user, password="test", database="dms_test").render_as_string(
            hide_password=False
        )

    result = SimpleNamespace(owner=url("dms_owner"), app=url("dms_app"))
    os.environ["MIGRATION_DATABASE_URL"] = result.owner
    command.upgrade(Config("alembic.ini"), "head")
    return result


@pytest.fixture(scope="session")
def app(urls):
    with make_session_factory(urls.owner)() as s:
        create_tenant(s, "alpha", "Alpha", "advance", "admin", PASSWORD)
    with make_session_factory(urls.owner)() as s:
        create_tenant(s, "beta", "Beta", "basic", "admin", PASSWORD)
    return create_app({"DATABASE_URL": urls.app, "JWT_SECRET": "x" * 40, "TESTING": True})


class Api:
    def __init__(self, app, tenant, username="admin", password=PASSWORD):
        self.client = app.test_client()
        r = self.client.post(
            "/api/v1/auth/login",
            json={"tenant": tenant, "username": username, "password": password},
        )
        assert r.status_code == 200, r.text
        self.tokens = r.json
        self.headers = {"Authorization": f"Bearer {r.json['access_token']}"}

    def get(self, path, status=200):
        r = self.client.get(f"/api/v1{path}", headers=self.headers)
        assert r.status_code == status, r.text
        return r.json

    def post(self, path, json, status=201):
        r = self.client.post(f"/api/v1{path}", json=json, headers=self.headers)
        assert r.status_code == status, r.text
        return r.json


@pytest.fixture(scope="session")
def world(app):
    """Alpha có 2 NPP; mỗi vai trò một tài khoản. Beta là tenant khác."""
    admin = Api(app, "alpha")
    ho = admin.get("/auth/me")["org_unit"]["id"]
    npp = {
        c: admin.post(
            "/org-units", {"parent_id": ho, "code": c, "name": c, "type": "distributor"}
        )["id"]
        for c in ("NPP1", "NPP2")
    }

    def user(name, role, unit):
        admin.post(
            "/users",
            {
                "username": name, "full_name": name, "role": role,
                "org_unit_id": unit, "password": PASSWORD,
            },
        )  # fmt: skip
        return Api(app, "alpha", name)

    return SimpleNamespace(
        app=app,
        admin=admin,
        npp=npp,
        ho=user("ho1", "ho", ho),
        npp1=user("npp1", "npp", npp["NPP1"]),
        npp2=user("npp2", "npp", npp["NPP2"]),
        sales1=user("sales1", "nvbh", npp["NPP1"]),
        beta=Api(app, "beta"),
    )
