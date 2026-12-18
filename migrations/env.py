import os

from alembic import context
from sqlalchemy import create_engine

from service.schema import Base


def migrate(connection):
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_object=lambda obj, name, kind, reflected, compare: (
            not (kind == "table" and name == "harness_tasks")
        ),
    )
    with context.begin_transaction():
        context.run_migrations()


provided = context.config.attributes.get("connection")
if provided is not None:
    migrate(provided)
else:
    engine = create_engine(
        os.getenv("DATABASE_URL", "sqlite:///harness.db"), hide_parameters=True
    )
    with engine.begin() as connection:
        migrate(connection)
    engine.dispose()
