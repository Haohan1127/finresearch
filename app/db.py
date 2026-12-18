# -*- coding: utf-8 -*-
"""MySQL 数据访问层（共享数据库）：建表、示例数据、通用查询。

对外接口与旧版 SQLite 版保持一致（conn() 返回连接对象，SQL 里用 ? 占位），
内部用 PyMySQL 连接 MySQL，并把 SQLite 的写法做轻量翻译。
"""
import hashlib
import re
import threading
from datetime import datetime

import pymysql
from pymysql.cursors import DictCursor

from .config import DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME, SECRET, DEMO_USER, DEMO_PASSWORD
from .seed_data import build_records

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(64) PRIMARY KEY,
    username VARCHAR(64) NOT NULL UNIQUE,
    password_hash VARCHAR(128) NOT NULL,
    role VARCHAR(32) NOT NULL DEFAULT 'researcher',
    created_at VARCHAR(40) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS companies (
    code VARCHAR(16) PRIMARY KEY,
    name VARCHAR(64) NOT NULL,
    industry VARCHAR(32),
    market VARCHAR(8),
    listed_date VARCHAR(20),
    shares DOUBLE,
    price DOUBLE,
    price_date VARCHAR(10),
    prev_close DOUBLE,
    wacc DOUBLE,
    wacc_date VARCHAR(10),
    beta DOUBLE,
    rf DOUBLE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS filings (
    filing_id VARCHAR(96) PRIMARY KEY,
    company_code VARCHAR(16) NOT NULL,
    period VARCHAR(16) NOT NULL,
    file_name VARCHAR(255),
    file_path VARCHAR(512),
    pages INT DEFAULT 0,
    status VARCHAR(16) NOT NULL DEFAULT 'pending',
    progress INT DEFAULT 0,
    stage VARCHAR(32) DEFAULT 'upload',
    error TEXT,
    created_at VARCHAR(40) NOT NULL,
    uploaded_by VARCHAR(64),
    KEY idx_filings_company (company_code, period),
    KEY idx_filings_uploader (uploaded_by)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS financial_items (
    item_id VARCHAR(128) PRIMARY KEY,
    filing_id VARCHAR(96) NOT NULL,
    company_code VARCHAR(16) NOT NULL,
    period VARCHAR(16) NOT NULL,
    statement VARCHAR(16) NOT NULL,
    item_code VARCHAR(32) NOT NULL,
    name VARCHAR(64) NOT NULL,
    value DOUBLE NOT NULL,
    unit VARCHAR(8) DEFAULT '元',
    page INT DEFAULT 0,
    confidence DOUBLE DEFAULT 1.0,
    source VARCHAR(16) DEFAULT 'rule',
    editable TINYINT DEFAULT 1,
    KEY idx_items_company (company_code, period)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS insights (
    insight_id VARCHAR(96) PRIMARY KEY,
    company_code VARCHAR(16) NOT NULL,
    period VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL,
    model VARCHAR(64),
    generated_at VARCHAR(40),
    sections MEDIUMTEXT,
    UNIQUE KEY uk_insight (company_code, period)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS briefs (
    brief_id VARCHAR(96) PRIMARY KEY,
    company_code VARCHAR(16) NOT NULL,
    period VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL,
    progress INT DEFAULT 0,
    file_path VARCHAR(512),
    generated_at VARCHAR(40),
    KEY idx_briefs_company (company_code, period)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS watchlist (
    user_id VARCHAR(64) NOT NULL,
    company_code VARCHAR(16) NOT NULL,
    created_at VARCHAR(40),
    PRIMARY KEY (user_id, company_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS theses (
    company_code VARCHAR(16) NOT NULL,
    period VARCHAR(16) NOT NULL,
    rating VARCHAR(16),
    target DOUBLE,
    upside DOUBLE,
    logic TEXT,
    risks TEXT,
    summary TEXT,
    generated_at VARCHAR(40),
    UNIQUE KEY uk_thesis (company_code, period)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS quotes (
    id INT AUTO_INCREMENT PRIMARY KEY,
    company_code VARCHAR(16) NOT NULL,
    period VARCHAR(16) NOT NULL,
    page INT,
    text TEXT NOT NULL,
    KEY idx_quotes_company (company_code, period)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

ITEM_DEFS = [
    ("revenue", "营业收入", "income"),
    ("cost", "营业成本", "income"),
    ("net_profit", "净利润", "income"),
    ("total_assets", "资产总计", "balance"),
    ("total_liabilities", "负债合计", "balance"),
    ("equity", "所有者权益合计", "balance"),
    ("ocf", "经营活动现金流量净额", "cashflow"),
    ("cash", "货币资金", "balance"),
    ("receivables", "应收账款", "balance"),
    ("inventory", "存货", "balance"),
]

COMPANIES = [
    ("600519", "贵州茅台", "食品饮料", "SH", "2001-08-27"),
    ("000858", "五粮液", "食品饮料", "SZ", "1998-04-27"),
    ("600809", "山西汾酒", "食品饮料", "SH", "1994-01-06"),
    ("000568", "泸州老窖", "食品饮料", "SZ", "1994-05-09"),
    ("600887", "伊利股份", "食品饮料", "SH", "1996-03-12"),
    ("603288", "海天味业", "食品饮料", "SH", "2014-02-11"),
    ("000333", "美的集团", "家用电器", "SZ", "2013-09-18"),
    ("600690", "海尔智家", "家用电器", "SH", "1993-11-19"),
    ("600276", "恒瑞医药", "医药生物", "SH", "2000-10-18"),
    ("300750", "宁德时代", "电力设备", "SZ", "2018-06-11"),
]


def now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00")


def hash_password(pwd: str) -> str:
    return hashlib.sha256((pwd + SECRET).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- 连接封装
def _translate(sql: str) -> str:
    """把 SQLite 习惯写法翻译成 MySQL：? 占位符、INSERT OR IGNORE。"""
    sql = sql.replace("?", "%s")
    sql = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT IGNORE INTO", sql, flags=re.I)
    return sql


class _Cursor:
    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql, params=None):
        sql = _translate(sql)
        if params is None:
            self._cur.execute(sql)
        else:
            self._cur.execute(sql, params)
        return self

    def executemany(self, sql, seq):
        self._cur.executemany(_translate(sql), seq)
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    def __iter__(self):
        return iter(self._cur.fetchall())

    @property
    def rowcount(self):
        return self._cur.rowcount

    @property
    def lastrowid(self):
        return self._cur.lastrowid

    def close(self):
        self._cur.close()


class _Conn:
    def __init__(self, raw):
        self._raw = raw

    def execute(self, sql, params=None):
        cur = _Cursor(self._raw.cursor(DictCursor))
        return cur.execute(sql, params)

    def executemany(self, sql, seq):
        cur = _Cursor(self._raw.cursor(DictCursor))
        return cur.executemany(sql, seq)

    def executescript(self, script):
        for stmt in script.split(";"):
            stmt = stmt.strip()
            if stmt and not stmt.upper().startswith("PRAGMA"):
                self.execute(stmt)

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        if getattr(self, '_closed', False):
            return
        self._closed = True
        raw = self._raw
        try:
            raw.rollback()
            raw.autocommit(False)
        except Exception:
            try:
                raw.close()
            except Exception:
                pass
            return
        with _POOL_LOCK:
            if len(_POOL) < _POOL_MAX:
                _POOL.append(raw)
                return
        try:
            raw.close()
        except Exception:
            pass


_DB_READY = False


def _ensure_database():
    global _DB_READY
    if _DB_READY:
        return
    raw = pymysql.connect(host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASSWORD,
                          charset="utf8mb4", connect_timeout=10)
    try:
        with raw.cursor() as cur:
            cur.execute("CREATE DATABASE IF NOT EXISTS `%s` DEFAULT CHARACTER SET utf8mb4 "
                        "COLLATE utf8mb4_unicode_ci" % DB_NAME)
        raw.commit()
    finally:
        raw.close()
    _DB_READY = True


_POOL_LOCK = threading.Lock()
_POOL = []
_POOL_MAX = 16


def _new_raw():
    return pymysql.connect(host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASSWORD,
                           database=DB_NAME, charset="utf8mb4", cursorclass=DictCursor,
                           autocommit=False, connect_timeout=10)


def conn():
    """共享 MySQL 连接（DictCursor），带小连接池复用（close() 后归还，不再重新握手）。"""
    _ensure_database()
    raw = None
    while True:
        with _POOL_LOCK:
            if not _POOL:
                break
            raw = _POOL.pop()
        try:
            raw.ping(reconnect=True)
            return _Conn(raw)
        except Exception:
            try:
                raw.close()
            except Exception:
                pass
            raw = None
    return _Conn(_new_raw())


# ---------------------------------------------------------------- 示例数据
def seed_demo(c):
    """写入 10 家公司、真实财报数据与引用语料。"""
    for row in COMPANIES:
        c.execute("INSERT OR IGNORE INTO companies(code, name, industry, market, listed_date)"
                  " VALUES (?,?,?,?,?)", row)

    rows, quotes = build_records()
    filings = {}
    for code, period, item_code, name, statement, value_yi in rows:
        key = (code, period)
        if key not in filings:
            filing_id = "seed_%s_%s" % (period, code)
            filings[key] = filing_id
            c.execute(
                "INSERT OR IGNORE INTO filings(filing_id, company_code, period, file_name, file_path, pages,"
                " status, progress, stage, error, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (filing_id, code, period, "示例数据（预置）", "", 0, "success", 100, "done", None, now()))
        c.execute(
            "INSERT OR IGNORE INTO financial_items(item_id, filing_id, company_code, period, statement,"
            " item_code, name, value, unit, page, confidence, source, editable)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("%s_%s_%s" % (code, period, item_code), filings[key], code, period, statement,
             item_code, name, value_yi * 1e8, "元",
             {"income": 42, "balance": 45, "cashflow": 58}.get(statement, 0), 1.0, "seed", 1))

    c.executemany("INSERT INTO quotes(company_code, period, page, text) VALUES (?,?,?,?)", quotes)

    from .seed_data import SHARES
    for code, (sh, price) in SHARES.items():
        c.execute("UPDATE companies SET shares=?, price=? WHERE code=?", (sh, price, code))


def migrate():
    """已有数据库补列：每日行情/估值参数。用 autocommit，避免 DDL 被自己的事务卡住。"""
    c = conn()
    try:
        c._raw.autocommit(True)
    except Exception:
        pass
    cols = {r["COLUMN_NAME"] for r in c.execute(
        "SELECT COLUMN_NAME FROM information_schema.columns"
        " WHERE table_schema = DATABASE() AND table_name = 'companies'")}
    for name, ddl in (
        ("price_date", "VARCHAR(10)"),
        ("prev_close", "DOUBLE"),
        ("wacc", "DOUBLE"),
        ("wacc_date", "VARCHAR(10)"),
        ("beta", "DOUBLE"),
        ("rf", "DOUBLE"),
    ):
        if name not in cols:
            c.execute("ALTER TABLE companies ADD COLUMN %s %s" % (name, ddl))
    c.commit()
    c.close()


def ensure_indexes():
    """索引已写在 CREATE TABLE 里。"""
    return None


def init_db():
    c = conn()
    c.executescript(SCHEMA)
    cur = c.execute("SELECT COUNT(*) AS n FROM users")
    if cur.fetchone()["n"] == 0:
        c.execute("INSERT INTO users(id, username, password_hash, role, created_at) VALUES (?,?,?,?,?)",
                  ("u_001", DEMO_USER, hash_password(DEMO_PASSWORD), "researcher", now()))
    cur = c.execute("SELECT COUNT(*) AS n FROM companies")
    if cur.fetchone()["n"] == 0:
        seed_demo(c)
    c.commit()
    c.close()
    migrate()
