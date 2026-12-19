from alembic import context
from sqlalchemy import create_engine

from jobpilot import models  # noqa: F401
from jobpilot.config import settings
from jobpilot.db import Base

target_metadata = Base.metadata
if context.is_offline_mode():
    context.configure(url=settings().database_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif context.config.attributes.get("member"):
    connection = context.config.attributes["connection"]
    context.configure(connection=connection, target_metadata=target_metadata,
                      version_table_schema=context.config.attributes["member"])
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(settings().database_url_unpooled or settings().database_url)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
