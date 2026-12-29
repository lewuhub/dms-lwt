from flask import Blueprint, g, jsonify, request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from .. import inputs
from ..db import get_session
from ..errors import ApiError
from ..models import Customer
from ..security import ensure_org_visible, require, visible_org_units

bp = Blueprint("customers", __name__)

STATUSES = ["pending", "approved", "rejected"]


def _customer(c: Customer) -> dict:
    return {
        "id": c.id,
        "code": c.code,
        "name": c.name,
        "phone": c.phone,
        "address": c.address,
        "latitude": c.latitude,
        "longitude": c.longitude,
        "org_unit_id": c.org_unit_id,
        "status": c.status,
        "client_ref": c.client_ref,
        "created_at": c.created_at.isoformat(),
    }


def _visible():
    return select(Customer).where(Customer.org_unit_id.in_(visible_org_units()))


def _by_client_ref(client_ref):
    return get_session().scalar(_visible().where(Customer.client_ref == client_ref))


@bp.get("/customers")
@require("customer.view")
def list_customers():
    query = _visible().order_by(Customer.code)
    if status := request.args.get("status"):
        query = query.where(Customer.status == status)
    if q := request.args.get("q", "").strip():
        query = query.where(
            or_(
                Customer.name.icontains(q, autoescape=True),
                Customer.code.icontains(q, autoescape=True),
                Customer.phone.contains(q, autoescape=True),
            )
        )
    return jsonify(inputs.paginate(query, _customer))


@bp.post("/customers")
@require("customer.create")
def create_customer():
    data = inputs.body()
    client_ref = inputs.uid(data, "client_ref", required=False)
    if client_ref and (existing := _by_client_ref(client_ref)):
        return jsonify(_customer(existing)), 200

    unit = ensure_org_visible(inputs.uid(data, "org_unit_id", required=False) or g.user.org_unit_id)
    customer = Customer(
        tenant_id=g.tenant.id,
        code=inputs.text(data, "code", 50),
        name=inputs.text(data, "name"),
        phone=inputs.text(data, "phone", 30, required=False),
        address=inputs.text(data, "address", 500, required=False),
        latitude=inputs.number(data, "latitude", -90, 90, required=False),
        longitude=inputs.number(data, "longitude", -180, 180, required=False),
        org_unit_id=unit.id,
        client_ref=client_ref,
        created_by=g.user.id,
    )
    session = get_session()
    session.add(customer)
    try:
        session.commit()
    except IntegrityError:
        # Hai lần gửi lại cùng lúc: bản ghi của lần kia đã được lưu trước.
        session.rollback()
        if client_ref and (existing := _by_client_ref(client_ref)):
            return jsonify(_customer(existing)), 200
        raise
    return jsonify(_customer(customer)), 201


@bp.post("/customers/<uuid:customer_id>/review")
@require("customer.approve")
def review_customer(customer_id):
    status = inputs.choice(inputs.body(), "status", ["approved", "rejected"])
    session = get_session()
    customer = session.scalar(_visible().where(Customer.id == customer_id).with_for_update())
    if not customer:
        raise ApiError(404, "not_found", "Không tìm thấy khách hàng")
    if customer.status != "pending":
        raise ApiError(409, "already_reviewed", "Khách hàng này đã được xử lý")
    customer.status, customer.reviewed_by = status, g.user.id
    session.commit()
    return jsonify(_customer(customer))


@bp.get("/reports/duplicate-customers")
@require("customer.report", plan="advance")
def duplicate_customers():
    session = get_session()
    visible = Customer.org_unit_id.in_(visible_org_units())
    phones = (
        select(Customer.phone)
        .where(visible, Customer.phone.is_not(None))
        .group_by(Customer.phone)
        .having(func.count() > 1)
        .order_by(Customer.phone)
        .limit(200)
    )
    groups: dict[str, list] = {}
    rows = _visible().where(Customer.phone.in_(phones)).order_by(Customer.phone, Customer.code)
    for c in session.scalars(rows):
        groups.setdefault(c.phone, []).append(_customer(c))
    return jsonify(items=[{"phone": p, "customers": cs} for p, cs in groups.items()])
