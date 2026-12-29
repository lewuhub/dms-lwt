import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app import create_app

from .conftest import PASSWORD, Api


def new_code():
    return uuid.uuid4().hex[:10]


def customer(**extra):
    return {"code": new_code(), "name": "Tạp hoá Bình An"} | extra


def test_ready_only_when_rls_is_active(app, urls):
    assert app.test_client().get("/readyz").status_code == 200
    wrong = create_app({"DATABASE_URL": urls.owner, "JWT_SECRET": "x" * 40})
    r = wrong.test_client().get("/readyz")
    assert (r.status_code, r.json["status"]) == (503, "tenant_isolation_disabled")


def test_every_tenant_table_has_rls(urls):
    with create_engine(urls.owner).connect() as c:
        missing = c.execute(
            text("""
            SELECT t.relname FROM pg_class t JOIN pg_attribute a ON a.attrelid = t.oid
            WHERE t.relkind = 'r' AND a.attname = 'tenant_id' AND (NOT t.relrowsecurity
              OR NOT EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = t.oid))
            """)
        ).all()
    assert missing == []


def test_database_blocks_other_tenant_even_without_filter(world, urls):
    world.sales1.post("/customers", customer())
    with create_engine(urls.app).begin() as c:
        assert c.scalar(text("SELECT count(*) FROM customers")) == 0  # chưa đặt tenant
        beta = c.scalar(text("SELECT id FROM tenants WHERE slug = 'beta'"))
        alpha = c.scalar(text("SELECT id FROM tenants WHERE slug = 'alpha'"))
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(beta)})
        seen = c.scalar(text("SELECT count(*) FROM users WHERE tenant_id = :a"), {"a": alpha})
        assert seen == 0
        with pytest.raises(ProgrammingError):  # WITH CHECK chặn ghi sang tenant khác
            c.execute(
                text(
                    "INSERT INTO roles (id, tenant_id, code, name, permissions)"
                    " VALUES (gen_random_uuid(), :a, 'x', 'x', '[]')"
                ),
                {"a": alpha},
            )


def test_foreign_key_cannot_cross_tenant(world, urls):
    product = world.admin.post("/products", {"code": new_code(), "name": "x", "base_unit": "Lít"})
    engine = create_engine(urls.app)
    with pytest.raises(IntegrityError), engine.begin() as c:
        beta = c.scalar(text("SELECT id FROM tenants WHERE slug = 'beta'"))
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(beta)})
        c.execute(
            text(
                "INSERT INTO product_units (id, tenant_id, product_id, unit, factor)"
                " VALUES (gen_random_uuid(), :b, :p, 'Thùng', 1)"
            ),
            {"b": beta, "p": product["id"]},
        )


def test_api_isolates_tenants(world):
    c = world.sales1.post("/customers", customer())
    assert world.beta.get("/customers")["total"] == 0
    world.beta.post(f"/customers/{c['id']}/review", {"status": "approved"}, 404)


def test_distributor_sees_only_its_branch(world):
    c = world.sales1.post("/customers", customer())
    ids = lambda api: {x["id"] for x in api.get("/customers?limit=200")["items"]}  # noqa: E731
    assert c["id"] in ids(world.npp1) and c["id"] in ids(world.ho)
    assert c["id"] not in ids(world.npp2)
    world.sales1.post("/customers", customer(org_unit_id=world.npp["NPP2"]), 404)


def test_customer_approval_flow(world):
    c = world.sales1.post("/customers", customer())
    assert c["status"] == "pending"
    path = f"/customers/{c['id']}/review"
    world.sales1.post(path, {"status": "approved"}, 403)
    assert world.npp1.post(path, {"status": "approved"}, 200)["status"] == "approved"
    world.npp1.post(path, {"status": "rejected"}, 409)


def test_offline_resend_does_not_duplicate(world):
    payload = customer(client_ref=str(uuid.uuid4()))
    first = world.sales1.post("/customers", payload)
    assert world.sales1.post("/customers", payload, 200)["id"] == first["id"]
    world.sales1.post("/customers", customer(code=payload["code"]), 409)


def test_head_office_cannot_see_or_set_sell_out_price(world):
    pid = world.admin.post("/products", {"code": new_code(), "name": "Dầu", "base_unit": "Lít"})[
        "id"
    ]
    price = {"unit": "Lít", "price": "95000", "valid_from": "2027-01-01"}
    path = f"/products/{pid}/prices"
    world.ho.post(path, price | {"price_type": "sell_in"})
    world.npp1.post(path, price | {"price_type": "sell_out"}, 422)  # NPP không đặt giá chung
    world.npp1.post(path, price | {"price_type": "sell_out", "org_unit_id": world.npp["NPP1"]})
    world.ho.post(path, price | {"price_type": "sell_out"}, 403)

    types = lambda api: sorted(p["price_type"] for p in api.get(path)["items"])  # noqa: E731
    assert types(world.npp1) == ["sell_in", "sell_out"]
    assert types(world.ho) == ["sell_in"] and world.ho.get(path)["total"] == 1
    assert types(world.npp2) == ["sell_in"]


def test_unit_conversion_to_litre(world):
    pid = world.admin.post(
        "/products",
        {
            "code": new_code(), "name": "Dầu nhớt", "base_unit": "Lít",
            "units": [{"unit": "Chai", "factor": "0.8"}, {"unit": "Thùng", "factor": "9.6"}],
        },
    )["id"]  # fmt: skip
    r = world.sales1.get(f"/products/{pid}/convert?qty=3&from=Thùng&to=Lít")
    assert float(r["qty"]) == 28.8
    assert float(world.sales1.get(f"/products/{pid}/convert?qty=1&from=Thùng&to=Chai")["qty"]) == 12


def test_plan_gate_and_duplicate_report(world):
    phone = new_code()
    for _ in range(2):
        world.sales1.post("/customers", customer(phone=phone))
    groups = world.npp1.get("/reports/duplicate-customers")["items"]
    assert [len(g["customers"]) for g in groups if g["phone"] == phone] == [2]
    assert world.beta.get("/reports/duplicate-customers", 403)["error"]["code"] == "plan_required"


def test_login_rejects_bad_credentials(app):
    for tenant, user, pw in [
        ("alpha", "admin", "sai"), ("alpha", "khong-co", PASSWORD), ("khong-co", "admin", PASSWORD),
    ]:  # fmt: skip
        r = app.test_client().post(
            "/api/v1/auth/login", json={"tenant": tenant, "username": user, "password": pw}
        )
        assert (r.status_code, r.json["error"]["code"]) == (401, "bad_credentials")
    assert app.test_client().get("/api/v1/customers").status_code == 401


def test_change_password_revokes_old_tokens(world):
    world.admin.post(
        "/users",
        {
            "username": "doi-mk", "full_name": "x", "role": "nvbh",
            "org_unit_id": world.npp["NPP1"], "password": PASSWORD,
        },
    )  # fmt: skip
    api = Api(world.app, "alpha", "doi-mk")
    refresh = {"refresh_token": api.tokens["refresh_token"]}
    api.post("/auth/refresh", refresh, 200)
    api.post("/auth/refresh", {"refresh_token": api.tokens["access_token"]}, 401)
    new = {"old_password": PASSWORD, "new_password": "mat-khau-moi-456"}
    api.post("/auth/change-password", new, 200)
    api.get("/auth/me", 401)
    api.post("/auth/refresh", refresh, 401)


@pytest.mark.parametrize(
    "bad", [{"latitude": "NaN"}, {"latitude": 91}, {"name": 5}, {"client_ref": "x"}, {"code": ""}]
)
def test_invalid_input_is_422(world, bad):
    world.sales1.post("/customers", customer() | bad, 422)
