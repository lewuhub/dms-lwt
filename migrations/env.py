import os

from alembic import context
from sqlalchemy import create_engine

from app.models import Base

engine = create_engine(os.environ["MIGRATION_DATABASE_URL"])
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        # Không để migration chờ khoá vô hạn và làm nghẽn hệ thống đang chạy.
        connection.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
        context.run_migrations()
