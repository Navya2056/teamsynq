from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from .config import DATA_DIR

DATA_DIR.mkdir(parents=True, exist_ok=True)
engine = create_engine("sqlite:///" + str(DATA_DIR / "teamsynq.db"), connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

# Columns added after a table first shipped. create_all() makes new tables but never changes existing ones.
ADDED_COLUMNS = {"share_requests": {"round": "INTEGER DEFAULT 1", "history": "TEXT DEFAULT '[]'"}}


def migrate():
    with engine.begin() as conn:
        for table, cols in ADDED_COLUMNS.items():
            have = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            for name, decl in cols.items():
                if have and name not in have:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
