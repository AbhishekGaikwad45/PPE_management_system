import os
import threading
import psycopg2
import psycopg2.extras
from psycopg2 import pool as pg_pool
from dotenv import load_dotenv

load_dotenv()

DB_CONFIG = {
    'host':     os.environ.get('PG_HOST'),
    'port':     os.environ.get('PG_PORT'),
    'database': os.environ.get('PG_DATABASE'),
    'user':     os.environ.get('PG_USER'),
    'password': os.environ.get('PG_PASSWORD'),
}

_pool_lock = threading.Lock()
_connection_pool = None


def _get_pool():
    global _connection_pool
    if _connection_pool is None:
        with _pool_lock:
            if _connection_pool is None:
                _connection_pool = pg_pool.ThreadedConnectionPool(
                    minconn=2,
                    maxconn=20,
                    **DB_CONFIG,
                )
    return _connection_pool


class _PooledConnection:
    """Thin wrapper around a psycopg2 connection that returns it to the pool on close()."""

    def __init__(self, pool_obj, conn):
        object.__setattr__(self, '_pool', pool_obj)
        object.__setattr__(self, '_conn', conn)
        object.__setattr__(self, '_closed', False)

    def close(self):
        if object.__getattribute__(self, '_closed'):
            return
        object.__setattr__(self, '_closed', True)
        conn = object.__getattribute__(self, '_conn')
        pool_obj = object.__getattribute__(self, '_pool')
        try:
            if not conn.closed:
                conn.rollback()
        except Exception:
            pass
        pool_obj.putconn(conn, close=bool(conn.closed))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, '_conn'), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, '_conn'), name, value)


def get_database_url():
    from urllib.parse import quote_plus

    user = quote_plus(DB_CONFIG['user'])
    password = quote_plus(DB_CONFIG['password'])
    host = DB_CONFIG['host']
    port = DB_CONFIG['port']
    database = DB_CONFIG['database']
    return f'postgresql+psycopg2://{user}:{password}@{host}:{port}/{database}'


def get_db():
    pool_obj = _get_pool()
    conn = pool_obj.getconn()
    if conn.closed:
        pool_obj.putconn(conn, close=True)
        conn = pool_obj.getconn()
    conn.autocommit = False
    return _PooledConnection(pool_obj, conn)


def fetchall(cursor):
    cols = [desc[0] for desc in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


def fetchone(cursor):
    if cursor.description is None:
        return None
    cols = [desc[0] for desc in cursor.description]
    row = cursor.fetchone()
    return dict(zip(cols, row)) if row else None
