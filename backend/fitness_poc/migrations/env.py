from alembic import context

from fitness_poc.store import Base

context.configure(connection=context.config.attributes["connection"], target_metadata=Base.metadata,
                  render_as_batch=True)  # SQLite 修改欄位時要整張表重建
with context.begin_transaction():
    context.run_migrations()
