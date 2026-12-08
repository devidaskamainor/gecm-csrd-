import mysql.connector
from mysql.connector import pooling
from contextlib import contextmanager
from config import Config

_pool = None


def get_pool():
    global _pool
    if _pool is None:
        _pool = pooling.MySQLConnectionPool(
            pool_name="student_records_pool",
            pool_size=10,
            pool_reset_session=True,
            host=Config.MYSQL_HOST,
            port=Config.MYSQL_PORT,
            user=Config.MYSQL_USER,
            password=Config.MYSQL_PASSWORD,
            database=Config.MYSQL_DATABASE,
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
        )
    return _pool


def reset_pool():
    global _pool
    _pool = None


@contextmanager
def get_db_connection(commit=False):
    conn = get_pool().get_connection()
    try:
        yield conn
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query_all(sql, params=None):
    with get_db_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(sql, params or ())
            return cursor.fetchall()
        finally:
            cursor.close()


def query_one(sql, params=None):
    with get_db_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(sql, params or ())
            return cursor.fetchone()
        finally:
            cursor.close()


def execute_write(sql, params=None):
    with get_db_connection(commit=True) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(sql, params or ())
            return cursor.lastrowid
        finally:
            cursor.close()
