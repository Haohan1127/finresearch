# -*- coding: utf-8 -*-
"""示例数据生成：10 家公司、2021—2024 年度报表 + 2023/2024 季度报表。

所有数值以「亿元」定义，入库时乘 1e8 转成「元」。
年度数据按增长率反推历史年份，季度数据按季节性占比拆分，保证三表勾稽成立。
"""

import json
import os

_REAL_PATH = os.path.join(os.path.dirname(__file__), "real_data.json")


def _load_real():
    if not os.path.exists(_REAL_PATH):
        return None
    try:
        return json.load(open(_REAL_PATH, encoding="utf-8"))
    except Exception:
        return None


_REAL_DATA = _load_real()

BASE = {
    "600519": dict(name="贵州茅台", rev=1741.44, cost=137.00, np=862.28, assets=3000.0, liab=420.0,
                   ocf=900.00, cash=800.00, recv=6.00, inv=520.00, g=0.16),
    "000858": dict(name="五粮液", rev=900.00, cost=215.00, np=330.00, assets=1750.0, liab=400.0,
                   ocf=320.00, cash=1100.00, recv=4.00, inv=190.00, g=0.10),
    "600809": dict(name="山西汾酒", rev=380.00, cost=92.00, np=125.00, assets=520.0, liab=170.0,
                   ocf=130.00, cash=180.00, recv=3.00, inv=80.00, g=0.20),
    "000568": dict(name="泸州老窖", rev=311.96, cost=79.50, np=134.73, assets=700.0, liab=240.0,
                   ocf=150.00, cash=300.00, recv=0.50, inv=120.00, g=0.12),
    "600887": dict(name="伊利股份", rev=1210.00, cost=780.00, np=105.00, assets=1600.0, liab=900.0,
                   ocf=130.00, cash=500.00, recv=30.00, inv=130.00, g=0.05),
    "603288": dict(name="海天味业", rev=270.00, cost=160.00, np=63.00, assets=400.0, liab=100.0,
                   ocf=70.00, cash=250.00, recv=3.00, inv=20.00, g=0.09),
    "000333": dict(name="美的集团", rev=4000.00, cost=2900.00, np=380.00, assets=5000.0, liab=3200.0,
                   ocf=550.00, cash=900.00, recv=350.00, inv=450.00, g=0.08),
    "600690": dict(name="海尔智家", rev=2800.00, cost=2000.00, np=190.00, assets=2600.0, liab=1500.0,
                   ocf=260.00, cash=550.00, recv=200.00, inv=400.00, g=0.07),
    "600276": dict(name="恒瑞医药", rev=280.00, cost=60.00, np=63.00, assets=700.0, liab=100.0,
                   ocf=80.00, cash=250.00, recv=60.00, inv=30.00, g=0.12),
    "300750": dict(name="宁德时代", rev=4000.00, cost=3000.00, np=500.00, assets=8000.0, liab=5000.0,
                   ocf=900.00, cash=2000.00, recv=500.00, inv=600.00, g=0.25),
}

YEARS = [2021, 2022, 2023, 2024]
QUARTER_YEARS = [2023, 2024]
Q_SHARE = [0.22, 0.26, 0.25, 0.27]      # 季度收入/成本/利润/现金流占比
Q_ASSET_FACTOR = [0.95, 0.97, 0.99, 1.00]  # 期末资产相对年末的比例

ITEM_ORDER = [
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


def annual_values(base, year):
    """按 2024 年基数反推某年的三表数据（亿元）。"""
    gap = 2024 - year
    g = base["g"]
    rev = base["rev"] / ((1 + g) ** gap)
    cost = rev * (base["cost"] / base["rev"])
    np_ = base["np"] / ((1 + g) ** gap)
    assets = base["assets"] / ((1 + min(g, 0.12)) ** gap)
    liab = assets * (base["liab"] / base["assets"])
    ocf = base["ocf"] / ((1 + g) ** gap) * (0.92 if gap == 2 else 1.0)
    cash = base["cash"] / ((1 + min(g, 0.12)) ** gap)
    recv = base["recv"] / ((1 + g * 0.8) ** gap)
    inv = base["inv"] / ((1 + g * 0.6) ** gap)
    return dict(revenue=rev, cost=cost, net_profit=np_,
                total_assets=assets, total_liabilities=liab, equity=assets - liab,
                ocf=ocf, cash=cash, receivables=recv, inventory=inv)


def quarter_values(base, year, q_index):
    """把某年的年度数按季节占比拆成季度数（亿元），资产类按期末比例缩放。"""
    a = annual_values(base, year)
    share = Q_SHARE[q_index]
    f = Q_ASSET_FACTOR[q_index]
    assets = a["total_assets"] * f
    liab = a["total_liabilities"] * f
    return dict(
        revenue=a["revenue"] * share,
        cost=a["cost"] * share,
        net_profit=a["net_profit"] * share,
        total_assets=assets,
        total_liabilities=liab,
        equity=assets - liab,
        ocf=a["ocf"] * share,
        cash=a["cash"] * f,
        receivables=a["receivables"] * f,
        inventory=a["inventory"] * f,
    )


def build_records():
    """返回 [(code, period, item_code, name, statement, value_yi), ...] 与引用语料。

    若存在 app/real_data.json（由 scripts/fetch_real_data.py 从新浪/腾讯抓取），
    则直接使用真实报表数据；否则回退到下面的模拟数据。
    """
    if _REAL_DATA:
        meta = {code: (name, stmt) for code, name, stmt in ITEM_ORDER}
        rows = []
        for code, period, item, value in _REAL_DATA["records"]:
            name, stmt = meta[item]
            rows.append((code, period, item, name, stmt, value))
        return rows, [tuple(q) for q in _REAL_DATA["quotes"]]

    rows = []
    quotes = []
    for code, base in BASE.items():
        for year in YEARS:
            vals = annual_values(base, year)
            for item_code, name, statement in ITEM_ORDER:
                rows.append((code, str(year), item_code, name, statement, round(vals[item_code], 4)))
            quotes.extend(_annual_quotes(code, str(year), vals, base))
        for year in QUARTER_YEARS:
            for q in range(4):
                period = "%dQ%d" % (year, q + 1)
                vals = quarter_values(base, year, q)
                for item_code, name, statement in ITEM_ORDER:
                    rows.append((code, period, item_code, name, statement, round(vals[item_code], 4)))
    return rows, quotes


def _annual_quotes(code, period, vals, base):
    name = base["name"]
    g = base["g"] * 100
    return [
        (code, period, 42, "本期营业收入 %.2f 亿元，同比增长 %.1f%%，主要系核心业务稳健增长。" % (vals["revenue"], g)),
        (code, period, 44, "归属于母公司股东的净利润 %.2f 亿元，同比增长 %.1f%%。" % (vals["net_profit"], g)),
        (code, period, 58, "经营活动现金流量净额 %.2f 亿元，与净利润基本匹配。" % vals["ocf"]),
        (code, period, 45, "合同负债期末余额较期初增长 %.1f%%，渠道打款保持稳定。" % (g * 0.6)),
    ]

# 总股本（亿股）与模拟现价（元），用于估值与评级演示
SHARES = {
    "600519": (12.56, 1520.00),
    "000858": (38.82, 128.00),
    "600809": (12.20, 190.00),
    "000568": (14.72, 132.00),
    "600887": (63.66, 28.50),
    "603288": (55.60, 41.00),
    "000333": (76.60, 76.00),
    "600690": (94.00, 28.60),
    "600276": (63.80, 45.00),
    "300750": (44.00, 255.00),
}

# 真实数据存在时，用实时股本/现价覆盖演示值
if _REAL_DATA:
    SHARES = {code: (m["shares"], m["price"]) for code, m in _REAL_DATA["companies"].items()}
