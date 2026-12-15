# -*- coding: utf-8 -*-
"""SQLite 数据访问层：建表、示例数据、通用查询。"""
import sqlite3
import hashlib
from datetime import datetime

from .config import DB_PATH, SECRET, DEMO_USER, DEMO_PASSWORD
from .seed_data import build_records

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'researcher',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS companies (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    industry TEXT,
    market TEXT,
    listed_date TEXT,
    shares REAL,
    price REAL
);

CREATE TABLE IF NOT EXISTS filings (
    filing_id TEXT PRIMARY KEY,
    company_code TEXT NOT NULL,
    period TEXT NOT NULL,
    file_name TEXT,
    file_path TEXT,
    pages INTEGER DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    progress INTEGER DEFAULT 0,
    stage TEXT DEFAULT 'upload',
    error TEXT,
    created_at TEXT NOT NULL,
    uploaded_by TEXT
);

CREATE TABLE IF NOT EXISTS financial_items (
    item_id TEXT PRIMARY KEY,
    filing_id TEXT NOT NULL,
    company_code TEXT NOT NULL,
    period TEXT NOT NULL,
    statement TEXT NOT NULL,
    item_code TEXT NOT NULL,
    name TEXT NOT NULL,
    value REAL NOT NULL,
    unit TEXT DEFAULT '元',
    page INTEGER DEFAULT 0,
    confidence REAL DEFAULT 1.0,
    source TEXT DEFAULT 'rule',
    editable INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS insights (
    insight_id TEXT PRIMARY KEY,
    company_code TEXT NOT NULL,
    period TEXT NOT NULL,
    status TEXT NOT NULL,
    model TEXT,
    generated_at TEXT,
    sections TEXT,
    UNIQUE (company_code, period)
);

CREATE TABLE IF NOT EXISTS briefs (
    brief_id TEXT PRIMARY KEY,
    company_code TEXT NOT NULL,
    period TEXT NOT NULL,
    status TEXT NOT NULL,
    progress INTEGER DEFAULT 0,
    file_path TEXT,
    generated_at TEXT
);

CREATE TABLE IF NOT EXISTS theses (
    company_code TEXT NOT NULL,
    period TEXT NOT NULL,
    rating TEXT,
    target REAL,
    upside REAL,
    logic TEXT,
    risks TEXT,
    summary TEXT,
    generated_at TEXT,
    UNIQUE (company_code, period)
);

CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_code TEXT NOT NULL,
    period TEXT NOT NULL,
    page INTEGER,
    text TEXT NOT NULL
);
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

# 单位：亿元。键为 (公司, 报告期)，值为 {科目: 金额}
def now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00")


def conn():
    """共享数据库连接：WAL 模式 + 忙等待，支持多用户并发读写。"""
    c = sqlite3.connect(DB_PATH, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA busy_timeout=8000")
        c.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
    return c


def hash_password(pwd: str) -> str:
    return hashlib.sha256((pwd + SECRET).encode("utf-8")).hexdigest()


def seed_demo(c):
    """写入 10 家公司、2021—2024 年度 + 2023/2024 季度报表与引用语料。"""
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
    """已有数据库补列（SQLite 不支持 IF NOT EXISTS 加列）。"""
    c = conn()
    cols = [r["name"] for r in c.execute("PRAGMA table_info(companies)")]
    if "shares" not in cols:
        c.execute("ALTER TABLE companies ADD COLUMN shares REAL")
    if "price" not in cols:
        c.execute("ALTER TABLE companies ADD COLUMN price REAL")
    fcols = [r["name"] for r in c.execute("PRAGMA table_info(filings)")]
    if "uploaded_by" not in fcols:
        c.execute("ALTER TABLE filings ADD COLUMN uploaded_by TEXT")
    c.commit()
    c.close()


def ensure_indexes():
    c = conn()
    c.executescript("""
    CREATE INDEX IF NOT EXISTS idx_filings_company ON filings(company_code, period);
    CREATE INDEX IF NOT EXISTS idx_filings_uploader ON filings(uploaded_by);
    CREATE INDEX IF NOT EXISTS idx_items_company ON financial_items(company_code, period);
    """)
    c.commit()
    c.close()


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
    migrate()
    c.commit()
    c.close()
    ensure_indexes()
