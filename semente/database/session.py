from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from semente.configs.config import config
from semente.logging import log_error, log_info

if config.DATABASE_TYPE == 'sqlite':
    tmp_path = Path.cwd() / Path("tmp")
    tmp_path.mkdir(exist_ok=True)

    db_url = f"sqlite:///{tmp_path}/agno.db"

    log_info(f"database sqlite path={tmp_path / 'agno.db'}")
    try:
        engine = create_engine(db_url, connect_args={"check_same_thread": False})
    except Exception:
        log_error(f"database engine creation failed type=sqlite url={db_url}", exc_info=True)
        raise
else:
    db_url = f"postgresql+psycopg://{config.POSTGRES_USER}:{config.POSTGRES_PASSWORD}@{config.POSTGRES_HOST}:{config.POSTGRES_PORT}/{config.POSTGRES_DBNAME}"

    log_info(
        f"database postgres host={config.POSTGRES_HOST}:{config.POSTGRES_PORT} "
        f"db={config.POSTGRES_DBNAME} pool_pre_ping=on"
    )
    try:
        engine = create_engine(db_url, pool_pre_ping=True)
    except Exception:
        # Never log the URL: it carries the password.
        log_error(
            f"database engine creation failed type=postgres "
            f"host={config.POSTGRES_HOST}:{config.POSTGRES_PORT} db={config.POSTGRES_DBNAME}",
            exc_info=True,
        )
        raise


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()
