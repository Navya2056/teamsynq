from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from .config import DATA_DIR

DATA_DIR.mkdir(parents=True, exist_ok=True)
engine = create_engine("sqlite:///" + str(DATA_DIR / "teamsynq.db"), connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()
