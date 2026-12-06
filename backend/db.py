"""
Database Connection Helper (TiDB Cloud)
---------------------------------------
Reads database credentials from the .env file and creates ONE shared
SQLAlchemy engine that all backend features reuse.
"""

import os
import ssl
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy import create_engine


# Load credentials from the root .env file
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _build_ssl_context():
    """Enable TLS/SSL encryption required by TiDB Cloud Starter (port 4000)."""
    use_ssl = os.getenv("MYSQL_SSL", "true").strip().lower()
    if use_ssl in ("0", "false", "no", "off"):
        return None

    custom_ca = os.getenv("MYSQL_SSL_CA", "").strip()
    if custom_ca:
        return ssl.create_default_context(cafile=custom_ca)

    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


@lru_cache(maxsize=1)
def get_engine():
    """Create and cache a single database connection pool for the whole app."""
    host = os.getenv("MYSQL_HOST", "gateway01.ap-southeast-1.prod.aws.tidbcloud.com").strip()
    port = os.getenv("MYSQL_PORT", "4000").strip()
    user = quote_plus(os.getenv("MYSQL_USER", "").strip())
    password = quote_plus(os.getenv("MYSQL_PASSWORD", ""))
    database = os.getenv("MYSQL_DATABASE", "wattwise").strip()

    db_url = f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset=utf8mb4"

    connect_args = {}
    ssl_context = _build_ssl_context()
    if ssl_context is not None:
        connect_args["ssl"] = ssl_context

    return create_engine(
        db_url,
        connect_args=connect_args,
        pool_pre_ping=True,   # Automatically test dropped connections before querying
        pool_recycle=280,     # Refresh idle connections every ~4.5 minutes
        future=True,
    )
