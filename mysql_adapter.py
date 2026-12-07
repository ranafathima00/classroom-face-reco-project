"""Optional MySQL backend adapter.

The app is written against the small SQLite API surface it needs:
``execute``, ``executemany``, ``executescript``, ``commit``, ``rollback``,
``close`` and dict-like rows. This module wraps PyMySQL (or
mysql-connector-python as a fallback) so the rest of the code does not change
when ``DB_BACKEND=mysql`` is set.

Only used when the environment variable ``DB_BACKEND`` is ``mysql``.
See MYSQL_MIGRATION.md.
"""

import re

from config import MYSQL_CONFIG


_SQLITE_NOW = re.compile(r"datetime\('now',\s*'localtime'\)", re.IGNORECASE)


def translate_sql(sql: str) -> str:
    """Convert the few SQLite-specific bits used by this project to MySQL."""
    sql = sql.replace("INSERT OR IGNORE", "INSERT IGNORE")
    sql = _SQLITE_NOW.sub("NOW()", sql)
    return sql.replace("?", "%s")


class _Cursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __iter__(self):
        return iter(self.fetchall())

    @property
    def lastrowid(self):
        return self._cursor.lastrowid

    @property
    def rowcount(self):
        return self._cursor.rowcount


class MySQLConnection:
    """Thin wrapper with the same methods the project uses on sqlite3.Connection."""

    def __init__(self):
        self._driver = "pymysql"
        self._dict_cursor = None
        try:
            import pymysql
            from pymysql.cursors import DictCursor

            self._conn = pymysql.connect(
                **MYSQL_CONFIG, autocommit=False, charset="utf8mb4"
            )
            self._dict_cursor = DictCursor
        except ImportError:
            import mysql.connector

            self._driver = "mysql.connector"
            self._conn = mysql.connector.connect(**MYSQL_CONFIG, autocommit=False)

    def execute(self, sql, params=()):
        if self._dict_cursor is not None:
            cursor = self._conn.cursor(self._dict_cursor)
        else:
            cursor = self._conn.cursor(dictionary=True)
        cursor.execute(translate_sql(sql), tuple(params) if params else None)
        return _Cursor(cursor)

    def executemany(self, sql, seq_of_params):
        cursor = self._conn.cursor()
        cursor.executemany(translate_sql(sql), list(seq_of_params))
        return _Cursor(cursor)

    def executescript(self, script: str) -> None:
        for statement in script.split(";"):
            statement = statement.strip()
            if not statement or statement.startswith("--"):
                continue
            self.execute(statement)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


def connect_mysql() -> MySQLConnection:
    return MySQLConnection()
