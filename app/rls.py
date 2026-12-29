"""Dùng trong migration: MỌI bảng mới có tenant_id phải gọi enable_tenant_rls()."""

APP_ROLE = "dms_app"


def enable_tenant_rls(op, table: str) -> None:
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    # Chưa đặt app.tenant_id thì biểu thức là NULL: không thấy và không ghi được dòng nào.
    rule = "tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid"
    op.execute(
        f'CREATE POLICY tenant_isolation ON "{table}" USING ({rule}) WITH CHECK ({rule})'
    )
    op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON "{table}" TO {APP_ROLE}')
