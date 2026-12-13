# -*- coding: utf-8 -*-
"""SQLite 数据访问层：建表、示例数据、通用查询。"""
import sqlite3
import hashlib
from datetime import datetime

from .config import DB_PATH, SECRET, DEMO_USER, DEMO_PASSWORD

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
    listed_date TEXT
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
    created_at TEXT NOT NULL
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
SEED_VALUES = {
    ("600519", "2022"): dict(revenue=1275.54, cost=100.93, net_profit=627.16, total_assets=2543.65,
                             total_liabilities=367.40, equity=2176.25, ocf=366.99, cash=582.74,
                             receivables=4.50, inventory=388.24),
    ("600519", "2023"): dict(revenue=1476.94, cost=118.72, net_profit=747.34, total_assets=2727.00,
                             total_liabilities=396.00, equity=2331.00, ocf=665.00, cash=690.00,
                             receivables=5.20, inventory=464.00),
    ("600519", "2024"): dict(revenue=1741.44, cost=137.00, net_profit=862.28, total_assets=3000.00,
                             total_liabilities=420.00, equity=2580.00, ocf=900.00, cash=800.00,
                             receivables=6.00, inventory=520.00),
    ("000858", "2022"): dict(revenue=739.69, cost=181.00, net_profit=266.91, total_assets=1450.00,
                             total_liabilities=350.00, equity=1100.00, ocf=244.00, cash=900.00,
                             receivables=3.00, inventory=160.00),
    ("000858", "2023"): dict(revenue=832.72, cost=200.00, net_profit=302.11, total_assets=1600.00,
                             total_liabilities=380.00, equity=1220.00, ocf=300.00, cash=1000.00,
                             receivables=3.50, inventory=175.00),
    ("000858", "2024"): dict(revenue=900.00, cost=215.00, net_profit=330.00, total_assets=1750.00,
                             total_liabilities=400.00, equity=1350.00, ocf=320.00, cash=1100.00,
                             receivables=4.00, inventory=190.00),
    ("600809", "2022"): dict(revenue=262.14, cost=68.00, net_profit=80.96, total_assets=380.00,
                             total_liabilities=130.00, equity=250.00, ocf=90.00, cash=120.00,
                             receivables=2.00, inventory=60.00),
    ("600809", "2023"): dict(revenue=319.28, cost=80.00, net_profit=104.38, total_assets=450.00,
                             total_liabilities=150.00, equity=300.00, ocf=110.00, cash=150.00,
                             receivables=2.50, inventory=70.00),
    ("600809", "2024"): dict(revenue=380.00, cost=92.00, net_profit=125.00, total_assets=520.00,
                             total_liabilities=170.00, equity=350.00, ocf=130.00, cash=180.00,
                             receivables=3.00, inventory=80.00),
}

SEED_QUOTES = [
    ("600519", "2024", 42, "本期营业收入较上年同期增长 15.3%，主要系产品结构优化与直销渠道占比提升。"),
    ("600519", "2024", 44, "归属于母公司股东的净利润为 862.28 亿元，同比增长 15.4%。"),
    ("600519", "2024", 58, "合同负债期末余额较期初下降 12.4%，主要受渠道回款节奏影响。"),
    ("600519", "2024", 45, "直销渠道收入占比提升至 45.9%，i茅台平台实现收入 200.5 亿元。"),
    ("600519", "2023", 40, "本期营业收入 1476.94 亿元，同比增长 15.8%，毛利率保持稳定。"),
    ("600519", "2023", 43, "归属于母公司股东的净利润 747.34 亿元，同比增长 19.1%。"),
    ("000858", "2024", 38, "营业收入同比增长 8.1%，其中五粮液产品收入占比提升。"),
    ("000858", "2024", 41, "归属于母公司股东的净利润 330.00 亿元，同比增长 9.2%。"),
    ("000858", "2024", 55, "合同负债余额同比下降 5.3%，渠道库存处于合理水平。"),
    ("000858", "2023", 36, "营业收入 832.72 亿元，同比增长 12.6%，经销商结构持续优化。"),
    ("600809", "2024", 33, "营业收入同比增长 19.0%，省外市场收入占比持续提升。"),
    ("600809", "2024", 36, "净利润 125.00 亿元，同比增长 19.7%，净利率稳中有升。"),
    ("600809", "2024", 49, "经营活动现金流量净额 130.00 亿元，同比增长 18.2%，回款质量良好。"),
    ("600809", "2023", 31, "营业收入 319.28 亿元，同比增长 21.8%，青花系列放量。"),
]


def now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00")


def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def hash_password(pwd: str) -> str:
    return hashlib.sha256((pwd + SECRET).encode("utf-8")).hexdigest()


def init_db():
    c = conn()
    c.executescript(SCHEMA)
    cur = c.execute("SELECT COUNT(*) AS n FROM users")
    if cur.fetchone()["n"] == 0:
        c.execute("INSERT INTO users(id, username, password_hash, role, created_at) VALUES (?,?,?,?,?)",
                  ("u_001", DEMO_USER, hash_password(DEMO_PASSWORD), "researcher", now()))
    cur = c.execute("SELECT COUNT(*) AS n FROM companies")
    if cur.fetchone()["n"] == 0:
        for row in COMPANIES:
            c.execute("INSERT INTO companies(code, name, industry, market, listed_date) VALUES (?,?,?,?,?)", row)

        for (code, period), values in SEED_VALUES.items():
            filing_id = "seed_%s_%s" % (period, code)
            c.execute(
                "INSERT OR IGNORE INTO filings(filing_id, company_code, period, file_name, file_path, pages,"
                " status, progress, stage, error, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (filing_id, code, period, "示例数据（预置）", "", 0, "success", 100, "done", None, now()))
            for item_code, name, statement in ITEM_DEFS:
                value = float(values[item_code]) * 1e8
                c.execute(
                    "INSERT OR IGNORE INTO financial_items(item_id, filing_id, company_code, period, statement,"
                    " item_code, name, value, unit, page, confidence, source, editable)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("%s_%s_%s" % (code, period, item_code), filing_id, code, period, statement,
                     item_code, name, value, "元",
                     {"income": 42, "balance": 45, "cashflow": 58}.get(statement, 0), 1.0, "seed", 1))

        for q in SEED_QUOTES:
            c.execute("INSERT INTO quotes(company_code, period, page, text) VALUES (?,?,?,?)", q)

    c.commit()
    c.close()
