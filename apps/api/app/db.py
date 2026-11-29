from sqlalchemy import Engine, inspect, text

from app.models import Base

# Columns added after the first release. `create_all` only creates missing tables, so a database
# made by an earlier version (the Neon demo) gets these with ALTER TABLE at startup. Rows that
# predate them have no owner and stay unreachable, which is the point: nobody owns them any more.
_ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "conversations": {
        "public_id": "VARCHAR(36)",
        "owner": "VARCHAR(64)",
    },
    "documents": {
        "shared": "BOOLEAN NOT NULL DEFAULT FALSE",
        "owner": "VARCHAR(64)",
    },
}

_INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_conversations_public_id ON conversations (public_id)",
    "CREATE INDEX IF NOT EXISTS ix_conversations_owner ON conversations (owner)",
    "CREATE INDEX IF NOT EXISTS ix_documents_owner ON documents (owner)",
)


def init_db(engine: Engine) -> None:
    """Create missing tables, then add columns and indexes newer versions expect."""
    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table, columns in _ADDED_COLUMNS.items():
            existing = {column["name"] for column in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
        for statement in _INDEXES:
            connection.execute(text(statement))
