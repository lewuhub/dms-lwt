import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Tenant(Base):
    __tablename__ = "tenants"
    __table_args__ = (CheckConstraint("plan IN ('basic','advance','premium')", name="plan"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    plan: Mapped[str] = mapped_column(String(20), default="basic")
    is_active: Mapped[bool] = mapped_column(default=True)
    branding: Mapped[dict] = mapped_column(JSONB, default=dict)  # logo, màu: white-label


def tenant_fk(column: str, table: str) -> ForeignKeyConstraint:
    """Khoá ngoại kèm tenant_id.

    PostgreSQL bỏ qua RLS khi kiểm tra khoá ngoại, nên khoá ngoại thường vẫn cho phép
    trỏ sang bản ghi của tenant khác. Khoá ghép chặn việc đó.
    """
    return ForeignKeyConstraint(["tenant_id", column], [f"{table}.tenant_id", f"{table}.id"])


class TenantMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OrgUnit(TenantMixin, Base):
    __tablename__ = "org_units"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
        tenant_fk("parent_id", "org_units"),
        CheckConstraint("type IN ('company','region','distributor')", name="type"),
        Index(None, "tenant_id", "path", postgresql_ops={"path": "text_pattern_ops"}),
    )

    parent_id: Mapped[uuid.UUID | None]
    code: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(20))
    path: Mapped[str] = mapped_column(Text)  # "/<id gốc>/<id con>/": lọc cả cây bằng tiền tố


class Role(TenantMixin, Base):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "code"))

    code: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200))
    permissions: Mapped[list] = mapped_column(JSONB, default=list)


class User(TenantMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "username"),
        tenant_fk("role_id", "roles"),
        tenant_fk("org_unit_id", "org_units"),
    )

    username: Mapped[str] = mapped_column(String(100))
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(Text)
    role_id: Mapped[uuid.UUID]
    org_unit_id: Mapped[uuid.UUID]
    is_active: Mapped[bool] = mapped_column(default=True)
    token_version: Mapped[int] = mapped_column(default=0)  # tăng lên để thu hồi mọi token

    role: Mapped[Role] = relationship(viewonly=True, lazy="joined")
    org_unit: Mapped[OrgUnit] = relationship(viewonly=True, lazy="joined")


class Customer(TenantMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
        UniqueConstraint("tenant_id", "client_ref"),
        tenant_fk("org_unit_id", "org_units"),
        tenant_fk("created_by", "users"),
        tenant_fk("reviewed_by", "users"),
        CheckConstraint("status IN ('pending','approved','rejected')", name="status"),
        Index(None, "tenant_id", "org_unit_id", "status"),
        Index(None, "tenant_id", "phone"),
    )

    code: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    org_unit_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(String(20), default="pending")
    client_ref: Mapped[uuid.UUID | None]  # app offline gửi lại không tạo bản ghi trùng
    created_by: Mapped[uuid.UUID]
    reviewed_by: Mapped[uuid.UUID | None]


class Product(TenantMixin, Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "code"))

    code: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200))
    base_unit: Mapped[str] = mapped_column(String(30))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(0))
    is_active: Mapped[bool] = mapped_column(default=True)

    units: Mapped[list["ProductUnit"]] = relationship(viewonly=True, lazy="selectin")


class ProductUnit(TenantMixin, Base):
    """1 `unit` = `factor` đơn vị gốc (ví dụ gốc là Lít, 1 Thùng = 12)."""

    __tablename__ = "product_units"
    __table_args__ = (
        UniqueConstraint("tenant_id", "product_id", "unit"),
        tenant_fk("product_id", "products"),
        CheckConstraint("factor > 0", name="factor"),
    )

    product_id: Mapped[uuid.UUID]
    unit: Mapped[str] = mapped_column(String(30))
    factor: Mapped[Decimal] = mapped_column(Numeric(18, 6))


class ProductPrice(TenantMixin, Base):
    __tablename__ = "product_prices"
    __table_args__ = (
        tenant_fk("product_id", "products"),
        tenant_fk("org_unit_id", "org_units"),
        CheckConstraint("price_type IN ('sell_in','sell_out')", name="price_type"),
        CheckConstraint("price >= 0", name="price"),
        Index(None, "tenant_id", "product_id", "valid_from"),
    )

    product_id: Mapped[uuid.UUID]
    org_unit_id: Mapped[uuid.UUID | None]  # NULL: áp dụng toàn công ty
    price_type: Mapped[str] = mapped_column(String(20))
    unit: Mapped[str] = mapped_column(String(30))
    price: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    valid_from: Mapped[date] = mapped_column(Date)
