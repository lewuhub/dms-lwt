from decimal import Decimal

from flask import Blueprint, g, jsonify, request
from sqlalchemy import or_, select

from .. import inputs
from ..db import get_session
from ..errors import ApiError
from ..models import Product, ProductPrice, ProductUnit
from ..security import can, ensure_org_visible, require, visible_org_units

bp = Blueprint("products", __name__)


def _product(p: Product, units: list[ProductUnit]) -> dict:
    return {
        "id": p.id,
        "code": p.code,
        "name": p.name,
        "base_unit": p.base_unit,
        "tax_rate": p.tax_rate,
        "is_active": p.is_active,
        "units": [{"unit": u.unit, "factor": u.factor} for u in units],
    }


def _price(p: ProductPrice) -> dict:
    return {
        "id": p.id,
        "price_type": p.price_type,
        "org_unit_id": p.org_unit_id,
        "unit": p.unit,
        "price": p.price,
        "valid_from": p.valid_from.isoformat(),
    }


def _get(product_id) -> Product:
    product = get_session().get(Product, product_id)
    if not product:
        raise ApiError(404, "not_found", "Không tìm thấy sản phẩm")
    return product


def _factors(product: Product) -> dict:
    return {product.base_unit: 1} | {u.unit: u.factor for u in product.units}


@bp.get("/products")
@require("product.view")
def list_products():
    query = select(Product).order_by(Product.code)
    return jsonify(inputs.paginate(query, lambda p: _product(p, p.units)))


@bp.post("/products")
@require("product.manage")
def create_product():
    data = inputs.body()
    product = Product(
        tenant_id=g.tenant.id,
        code=inputs.text(data, "code", 50),
        name=inputs.text(data, "name"),
        base_unit=inputs.text(data, "base_unit", 30),
        tax_rate=inputs.number(data, "tax_rate", 0, 100, required=False) or 0,
    )
    raw_units = data.get("units", [])
    if not isinstance(raw_units, list) or not all(isinstance(u, dict) for u in raw_units):
        raise inputs.invalid("units", "phải là danh sách {unit, factor}")
    session = get_session()
    session.add(product)
    session.flush()
    units = [
        ProductUnit(
            tenant_id=g.tenant.id,
            product_id=product.id,
            unit=inputs.text(u, "unit", 30),
            factor=inputs.number(u, "factor", Decimal("0.000001"), 1_000_000),
        )
        for u in raw_units
    ]
    if product.base_unit in {u.unit for u in units}:
        raise inputs.invalid("units", "không khai báo lại đơn vị gốc")
    session.add_all(units)
    session.commit()
    return jsonify(_product(product, units)), 201


@bp.get("/products/<uuid:product_id>/convert")
@require("product.view")
def convert(product_id):
    factors = _factors(_get(product_id))
    qty = inputs.number(request.args, "qty", 0)
    src = inputs.choice(request.args, "from", list(factors))
    dst = inputs.choice(request.args, "to", list(factors))
    return jsonify(qty=round(qty * factors[src] / factors[dst], 6), unit=dst)


@bp.get("/products/<uuid:product_id>/prices")
@require("price.view")
def list_prices(product_id):
    _get(product_id)
    query = select(ProductPrice).where(
        ProductPrice.product_id == product_id,
        or_(
            ProductPrice.org_unit_id.is_(None),
            ProductPrice.org_unit_id.in_(visible_org_units()),
        ),
    )
    if not can("price.sell_out.view"):
        query = query.where(ProductPrice.price_type != "sell_out")
    query = query.order_by(ProductPrice.valid_from.desc(), ProductPrice.id)
    return jsonify(inputs.paginate(query, _price))


@bp.post("/products/<uuid:product_id>/prices")
@require("price.manage")
def create_price(product_id):
    product = _get(product_id)
    data = inputs.body()
    price_type = inputs.choice(data, "price_type", ["sell_in", "sell_out"])
    if price_type == "sell_out" and not can("price.sell_out.view"):
        raise ApiError(403, "forbidden", "Bạn không có quyền với giá sell-out")
    org_unit_id = inputs.uid(data, "org_unit_id", required=False)
    if org_unit_id:
        ensure_org_visible(org_unit_id)
    elif g.user.org_unit.parent_id is not None:
        raise inputs.invalid("org_unit_id", "bắt buộc: chỉ cấp công ty được đặt giá chung")
    price = ProductPrice(
        tenant_id=g.tenant.id,
        product_id=product.id,
        org_unit_id=org_unit_id,
        price_type=price_type,
        unit=inputs.choice(data, "unit", list(_factors(product))),
        price=inputs.number(data, "price", 0, 10**15),
        valid_from=inputs.day(data, "valid_from"),
    )
    session = get_session()
    session.add(price)
    session.commit()
    return jsonify(_price(price)), 201
