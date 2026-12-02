import os

from alembic import context
from sqlalchemy import create_engine

from research import comparison_models, document_models, evidence_models, opportunity_models, search_models, workspace_models  # Register tables with Base.metadata.
from research.models import Base


if context.is_offline_mode():
    context.configure(url=os.environ["DATABASE_URL"], target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
