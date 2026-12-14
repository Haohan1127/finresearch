# -*- coding: utf-8 -*-
"""拉取 10 家公司真实财务数据（新浪三大报表 + 腾讯行情），生成 app/real_data.json。"""
import json
import os
import time
import urllib.request

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
           "Referer": "https://finance.sina.com.cn"}

COMPANIES = {
    "600519": ("贵州茅台", "食品饮料"),
    "000858": ("五粮液", "食品饮料"),
    "600809": ("山西汾酒", "食品饮料"),
    "000568": ("泸州老窖", "食品饮料"),
    "600887": ("伊利股份", "食品饮料"),
    "603288": ("海天味业", "食品饮料"),
    "000333": ("美的集团", "家用电器"),
    "600690": ("海尔智家", "家用电器"),
    "600276": ("恒瑞医药", "医药生物"),
    "300750": ("宁德时代", "电力设备"),
}

ROOT = r"C:\Users\haoha_99nt8ny\Desktop\finresearch"
CACHE = os.path.join(ROOT, "data", "_cache")
os.makedirs(CACHE, exist_ok=True)


def fetch(url, encoding="gbk", cache_name=None):
    if cache_name:
        p = os.path.join(CACHE, cache_name)
        if os.path.exists(p) and os.path.getsize(p) > 1000:
            return open(p, encoding="utf-8").read()
    req = urllib.request.Request(url, headers=HEADERS)
    raw = urllib.request.urlopen(req, timeout=40).read()
    for enc in (encoding, "gb18030", "utf-8"):
        try:
            txt = raw.decode(enc)
            break
        except Exception:
            txt = raw.decode("utf-8", "ignore")
    if cache_name:
        open(p, "w", encoding="utf-8").write(txt)
    return txt


def parse_statement(txt):
    lines = [ln for ln in txt.splitlines() if ln.strip()]
    if not lines:
        return [], {}
    header = lines[0].split("\t")
    periods = [c.strip() for c in header[1:] if c.strip().isdigit() and len(c.strip()) == 8]
    data = {}
    for ln in lines[1:]:
        cells = ln.split("\t")
        name = cells[0].strip()
        if not name or name in ("单位", "报表日期"):
            continue
        vals = {}
        for i, p in enumerate(periods):
            if i + 1 >= len(cells):
                break
            v = cells[i + 1].strip().replace(",", "")
            if not v or v in ("--", "-", "None"):
                continue
            try:
                vals[p] = float(v)
            except ValueError:
                continue
        if vals:
            data.setdefault(name, {}).update(vals)
    return periods, data


def pick(data, *names):
    for n in names:
        if n in data:
            return data[n]
    return {}


def pick_end(data, *suffixes, exclude=()):
    """按后缀匹配科目（去掉“一、”“（一）”等前缀后的名称）。"""
    for suf in suffixes:
        for k, v in data.items():
            if k.endswith(suf) and not any(x in k for x in exclude):
                return v
    return {}


def pick_net_profit(data):
    for k, v in data.items():
        if '归属于母公司' in k and '净利润' in k:
            return v
    if '净利润' in data:
        return data['净利润']
    for k, v in data.items():
        if k.endswith('净利润') and '归属' not in k and '少数股东' not in k and '扣除' not in k:
            return v
    return {}


def get_quote(code):
    prefix = "sh" if code.startswith("6") else "sz"
    txt = fetch("https://qt.gtimg.cn/q=%s%s" % (prefix, code), encoding="gbk", cache_name="q_%s.txt" % code)
    body = txt.split('"')[1] if '"' in txt else ""
    parts = body.split("~")
    price = float(parts[3]) if len(parts) > 3 and parts[3] else 0.0
    mcap = float(parts[45]) if len(parts) > 45 and parts[45] else 0.0   # 总市值（亿元）
    shares = (mcap / price) if price else 0.0
    return round(price, 2), round(shares, 2)


records = []
quotes = []
company_meta = {}
problems = []

for code, (name, industry) in COMPANIES.items():
    prefix = "sh" if code.startswith("6") else "sz"
    try:
        inc_txt = fetch("https://money.finance.sina.com.cn/corp/go.php/vDOWN_ProfitStatement/"
                        "displaytype/4/stockid/%s/ctrl/all.phtml" % code, cache_name="inc_%s.txt" % code)
        bal_txt = fetch("https://money.finance.sina.com.cn/corp/go.php/vDOWN_BalanceSheet/"
                        "displaytype/4/stockid/%s/ctrl/all.phtml" % code, cache_name="bal_%s.txt" % code)
        cfl_txt = fetch("https://money.finance.sina.com.cn/corp/go.php/vDOWN_CashFlow/"
                        "displaytype/4/stockid/%s/ctrl/all.phtml" % code, cache_name="cfl_%s.txt" % code)
    except Exception as e:
        problems.append("%s 报表下载失败: %s" % (code, e))
        continue

    _, inc = parse_statement(inc_txt)
    _, bal = parse_statement(bal_txt)
    _, cfl = parse_statement(cfl_txt)

    revenue = pick_end(inc, "营业总收入", "营业收入", exclude=("成本",))
    cost = pick_end(inc, "营业成本", exclude=("总成本",))
    netp = pick_net_profit(inc)
    ocf = pick_end(cfl, "经营活动产生的现金流量净额")
    assets = pick_end(bal, "资产总计")
    liab = pick_end(bal, "负债合计")
    equity = pick_end(bal, "所有者权益(或股东权益)合计", "所有者权益合计", "股东权益合计")
    cash = pick_end(bal, "货币资金")
    recv = pick_end(bal, "应收账款")
    inv = pick_end(bal, "存货")

    all_periods = sorted(set(revenue) | set(assets), reverse=True)
    annual = [p for p in all_periods if p.endswith("1231")][:4]
    quarterly = [p for p in all_periods][:8]
    quarterly = sorted(quarterly)

    def qval(series, period):
        v = series.get(period)
        if v is None:
            return None
        if period.endswith("0331"):
            return v
        prev_map = {"0630": "0331", "0930": "0630", "1231": "0930"}
        prev_suffix = prev_map.get(period[4:])
        if not prev_suffix:
            return v
        prev = series.get(period[:4] + prev_suffix)
        return None if prev is None else v - prev

    def add(raw_period, label, series, item, single_quarter):
        v = qval(series, raw_period) if single_quarter else series.get(raw_period)
        if v is None:
            problems.append("%s %s %s 缺失" % (code, label, item))
            return
        records.append([code, label, item, round(v / 1e8, 4)])

    # 数据质检：营收同比异常（跌超 50% 或涨超 100%）视为披露口径异常，剔除该年
    anomalous = set()
    annual_sorted = sorted(annual)
    for prev, cur in zip(annual_sorted, annual_sorted[1:]):
        r0 = revenue.get(prev)
        r1 = revenue.get(cur)
        if r0 and r1:
            yoy = r1 / r0 - 1
            if yoy < -0.5 or yoy > 1.0:
                anomalous.add(cur[:4])
                problems.append("%s %s 营收同比 %.1f%%，剔除该年" % (code, cur[:4], yoy * 100))

    for p in annual:
        label = p[:4]
        if label in anomalous:
            continue
        for series, item, single in ((revenue, "revenue", False), (cost, "cost", False),
                                     (netp, "net_profit", False), (assets, "total_assets", False),
                                     (liab, "total_liabilities", False), (equity, "equity", False),
                                     (ocf, "ocf", False), (cash, "cash", False),
                                     (recv, "receivables", False), (inv, "inventory", False)):
            add(p, label, series, item, single)
        rv = (revenue.get(p) or 0) / 1e8
        npv = (netp.get(p) or 0) / 1e8
        oc = (ocf.get(p) or 0) / 1e8
        quotes.append([code, label, 42, "本期营业收入 %.2f 亿元。" % rv])
        quotes.append([code, label, 44, "净利润 %.2f 亿元。" % npv])
        quotes.append([code, label, 58, "经营活动现金流量净额 %.2f 亿元。" % oc])

    for p in quarterly:
        label = "%sQ%d" % (p[:4], {"0331": 1, "0630": 2, "0930": 3, "1231": 4}[p[4:]])
        if p[:4] in anomalous:
            continue
        for series, item, single in ((revenue, "revenue", True), (cost, "cost", True),
                                     (netp, "net_profit", True), (assets, "total_assets", False),
                                     (liab, "total_liabilities", False), (equity, "equity", False),
                                     (ocf, "ocf", True), (cash, "cash", False),
                                     (recv, "receivables", False), (inv, "inventory", False)):
            add(p, label, series, item, single)

    try:
        price, shares = get_quote(code)
    except Exception as e:
        problems.append("%s 行情失败: %s" % (code, e))
        price, shares = 0.0, 0.0
    company_meta[code] = {"name": name, "industry": industry, "shares": shares, "price": price}
    print("%s %s annual=%s quarterly=%s price=%.2f shares=%.2f" %
          (code, name, annual, quarterly, price, shares))
    time.sleep(0.3)

out = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
       "source": "新浪财经三大报表 + 腾讯证券行情",
       "companies": company_meta, "records": records, "quotes": quotes}
p = os.path.join(ROOT, "app", "real_data.json")
json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("records=%d quotes=%d companies=%d" % (len(records), len(quotes), len(company_meta)))
print("problems=%d" % len(problems))
for x in problems[:20]:
    print("  !", x)
