# -*- coding: utf-8 -*-
"""公司搜索：名称 / 代码 / 拼音（同音、近音、错别字）/ 业务标签 / 财务指标。

设计目标（对应产品需求）：
- 输入公司名或代码，支持简称（茅台、汾酒、海尔…）；
- 同音不同字、拼音输入、常见错别字也能识别（贵州毛台 → 贵州茅台、五粮液 → 五娘液）；
- 用“相关数据”搜索：行业 / 产品标签（白酒、电池、牛奶、酱油…）；
- 还能用财务指标找公司：ROE 最高、低估值、高成长、低负债、现金流最好，或 ROE>20%、PE<20 等。
"""
import re
import unicodedata
from difflib import SequenceMatcher

from pypinyin import lazy_pinyin, Style

# 业务 / 产品 / 地域标签：把“相关数据”变成可以被搜到的关键词
COMPANY_TAGS = {
    '600519': ['白酒', '高端白酒', '酱香', '酱香酒', '茅台酒', '食品饮料', '贵州', '遵义', '消费'],
    '000858': ['白酒', '浓香', '浓香白酒', '五粮液', '食品饮料', '四川', '宜宾', '消费'],
    '600809': ['白酒', '清香', '清香型', '汾酒', '食品饮料', '山西', '杏花村', '消费'],
    '000568': ['白酒', '浓香', '浓香白酒', '老窖', '食品饮料', '四川', '泸州', '消费'],
    '600887': ['乳制品', '乳业', '牛奶', '奶粉', '酸奶', '液态奶', '伊利', '食品饮料', '内蒙古', '呼和浩特', '消费'],
    '603288': ['调味品', '酱油', '蚝油', '酱料', '海天', '食品饮料', '广东', '佛山', '消费'],
    '000333': ['家电', '家用电器', '白色家电', '空调', '冰箱', '洗衣机', '小家电', '美的', '广东', '佛山', '消费'],
    '600690': ['家电', '家用电器', '白色家电', '空调', '冰箱', '洗衣机', '海尔', '青岛', '山东', '智能家居', '消费'],
    '600276': ['医药', '医药生物', '创新药', '仿制药', '抗肿瘤药', '麻醉药', '造影剂', '恒瑞', '江苏', '连云港'],
    '300750': ['新能源', '电池', '锂电池', '动力电池', '锂电', '储能', '电动车', '新能源汽车', '宁德时代', '宁德', '福建', '电力设备'],
}

# 搜索口语里的填充词（先去掉它们再匹配）
_FILLERS = (
    '相关的公司', '相关的上市公司', '相关公司', '有关的公司', '有关的', '上市公司',
    '财务数据', '数据', '信息', '情况', '怎么样', '怎么看', '怎样', '如何', '是什么', '好不好', '好吗',
    '有哪些', '哪些', '哪个', '哪家', '哪只', '搜索', '查找', '查询', '找一下', '帮我找', '帮我', '我想找', '我想买', '想找',
    '推荐一下', '推荐', '看看', '看一下', '一下', '一些', '行业板块', '板块', '行业', '概念股', '概念',
    '公司', '企业', '个股', '股票', '相关', '有关', '做', '生产', '制造', '卖', '经营', '从事', '主要',
)

_METRIC_FIELDS = {
    'roe': ('净资产收益率', '净资产回报率', 'roe'),
    'pe': ('市盈率', 'pe'),
    'net_margin': ('销售净利率', '净利率'),
    'gross_margin': ('毛利率',),
    'debt_ratio': ('资产负债率', '负债率'),
    'revenue_growth': ('营业收入增速', '营收增速', '营收增长', '收入增长', '收入增速', '营收同比'),
    'ocf_to_profit': ('经营现金流', '现金流', '现金含量'),
}
_METRIC_LABELS = {
    'roe': 'ROE', 'pe': 'PE', 'net_margin': '净利率', 'gross_margin': '毛利率',
    'debt_ratio': '资产负债率', 'revenue_growth': '营收增速', 'ocf_to_profit': '经营现金流/净利润',
}
_RATIO_FIELDS = {'roe', 'net_margin', 'gross_margin', 'debt_ratio', 'revenue_growth'}

_QUAL = [
    ('roe', ('roe最高', 'roe最大', 'roe最强', 'roe最好', '高roe', 'roe高', '高回报', '价值投资'), False, 'ROE'),
    ('pe', ('低估值', '估值最低', '估值低', '便宜', '最便宜', '低pe', 'pe最低', 'pe低', '市盈率最低', '市盈率低', '性价比'), True, 'PE'),
    ('revenue_growth', ('高成长', '高增长', '成长最快', '成长性强', '成长快', '成长性好', '增长最快', '增速最快', '增长快'), False, '营收增速'),
    ('debt_ratio', ('低负债', '负债最低', '负债率最低', '负债率低', '负债低', '稳健', '低风险', '风险低'), True, '资产负债率'),
    ('net_margin', ('净利率最高', '净利率高', '高净利率', '利润率高', '利润率最高'), False, '净利率'),
    ('ocf_to_profit', ('现金流最好', '现金流好', '现金流强', '现金含量高', '现金流高'), False, '经营现金流/净利润'),
]

_OPS = ('大于等于', '大于', '高于', '超过', '不低于', '至少', '小于等于', '小于', '低于', '不足', '不超过', '最多', '>=', '<=', '≥', '≤', '>', '<')
_NUM_RE = re.compile(
    r'(净资产收益率|净资产回报率|roe|市盈率|pe|销售净利率|净利率|毛利率|资产负债率|负债率|营业收入增速|营收增速|营收增长|收入增长|收入增速|营收同比|经营现金流|现金流|现金含量)'
    r'(' + '|'.join(re.escape(x) for x in _OPS) + r')?'
    r'(\d+(?:\.\d+)?)\s*(%|％)?'
)


def _pinyin(s):
    return ''.join(lazy_pinyin(s or ''))


def _initials(s):
    return ''.join(lazy_pinyin(s or '', style=Style.FIRST_LETTER))


def _bigrams(s):
    s = re.sub(r'[^\u4e00-\u9fffa-z0-9]', '', (s or '').lower())
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else set()


def _clean(q):
    """全角转半角、小写、去空格、去口语填充词。"""
    s = unicodedata.normalize('NFKC', q or '').strip().lower()
    s = re.sub(r'[\s\u3000]+', '', s)
    for w in sorted(_FILLERS, key=len, reverse=True):
        s = s.replace(w, '')
    if len(s) > 2:
        s = re.sub(r'[的了吗呢吧呀啊]+$', '', s)
    if s == '美的':
        return s  # 「美的集团」的“的”不能被当成句末语气词
    return s.strip('的了吗呢吧呀。，,.?!！？:：;；')


def _fmt_metric(field, v):
    if v is None:
        return '—'
    if field == 'pe':
        return '%.1f 倍' % v
    if field == 'ocf_to_profit':
        return '%.2f 倍' % v
    return '%.1f%%' % (v * 100)


def _text_score(q, company):
    """返回 (score, reasons)。score=0 表示不相关。"""
    if not q:
        return 0.0, []
    code = (company.get('code') or '').lower()
    name = company.get('name') or ''
    lname = name.lower()
    score = 0.0
    reasons = []

    def hit(sc, why):
        nonlocal score
        if sc > score:
            score = sc
        if why and why not in reasons:
            reasons.append(why)

    # 1) 名称 / 代码
    if q == code or q == lname:
        hit(1.0, '精确匹配')
    if q in code:
        hit(0.97, '代码匹配')
    if q in lname:
        hit(0.96 if q != lname else 1.0, '名称匹配')

    name_matched = score >= 0.9

    # 2) 拼音：全拼 / 首字母 / 同音 / 近音
    if not name_matched and len(q) >= 2:
        qpy = _pinyin(q)
        npy = _pinyin(name)
        if q.isascii() and q.isalpha() and len(q) >= 2:
            ini = _initials(name)
            if q == ini or ini.startswith(q):
                hit(0.9, '拼音首字母匹配')
        if len(qpy) >= 3 and npy:
            if qpy == npy and q != lname:
                hit(0.92, '同音匹配（%s ≈ %s）' % (q, name))
            elif qpy and (qpy in npy or npy in qpy):
                hit(0.86, '拼音匹配（%s → %s）' % (q, name))
            else:
                sim = SequenceMatcher(None, qpy, npy).ratio()
                if sim >= 0.82:
                    hit(0.78 + 0.1 * sim, '近音匹配（%s → %s）' % (q, name))

    # 3) 字形近似：错别字 / 漏字 / 多字
    if not name_matched and len(q) >= 2 and not q.isascii():
        ratio = SequenceMatcher(None, q, lname).ratio()
        overlap = _bigrams(q) & _bigrams(lname)
        if ratio >= 0.5 or overlap:
            hit(max(0.70, 0.78 * ratio + (0.05 if overlap else 0)), '错别字 / 近似匹配（%s → %s）' % (q, name))

    # 4) 业务 / 产品 / 地域标签 & 行业
    tags = COMPANY_TAGS.get(company.get('code'), [])
    industry = company.get('industry') or ''
    tag_hit = 0
    for tag in tags:
        tl = tag.lower()
        if q == tl:
            hit(0.90, '相关业务：' + tag)
            tag_hit += 1
        elif (len(q) >= 1 and q in tl) or (len(q) >= 2 and tl in q):
            hit(0.82, '相关业务：' + tag)
            tag_hit += 1
        if tag_hit >= 2:
            break
    if len(q) >= 2:
        if q in industry or industry in q:
            hit(0.82, '行业匹配：' + industry)
        elif not tag_hit and len(q) >= 2:
            qpy = _pinyin(q)
            for tag in tags:
                tpy = _pinyin(tag)
                if tpy and len(tpy) >= 2 and SequenceMatcher(None, qpy, tpy).ratio() >= 0.82:
                    hit(0.76, '标签近音：' + tag)
                    break
    return score, reasons


def _parse_num_metric(q, universe, pool=None):
    """解析 “ROE>20%”“PE低于20”“负债率<30%” 等数字条件。"""
    m = _NUM_RE.search(q)
    if not m:
        return None
    kw, op, num, unit = m.group(1), m.group(2), float(m.group(3)), m.group(4)
    field = None
    for f, kws in _METRIC_FIELDS.items():
        if kw in kws:
            field = f
            break
    if not field:
        return None
    if op is None:
        return None
    thr = num
    if field in _RATIO_FIELDS:
        if unit in ('%', '％'):
            thr = num / 100.0
        elif num > 1:
            thr = num / 100.0
    if op in ('大于', '高于', '超过', '>', '>'):  # > 
        cmp = lambda v: v > thr
        op_txt = '>'
    elif op in ('大于等于', '不低于', '至少', '>=', '≥'):
        cmp = lambda v: v >= thr
        op_txt = '≥'
    elif op in ('小于', '低于', '不足', '<'):
        cmp = lambda v: v < thr
        op_txt = '<'
    elif op in ('小于等于', '不超过', '最多', '<=', '≤'):
        cmp = lambda v: v <= thr
        op_txt = '≤'
    else:
        return None
    out = {}
    for u in universe:
        if pool is not None and u['code'] not in pool:
            continue
        v = u.get(field)
        if v is None:
            continue
        if cmp(v):
            out[u['code']] = (0.95, '%s %s（%s %s）' % (
                _METRIC_LABELS[field], _fmt_metric(field, v), op_txt,
                _fmt_metric(field, thr)))
    return out if out else {}


def _qual_metric(q, universe, pool=None):
    """解析 “ROE最高 / 低估值 / 高成长 …” 并在候选池里排序取前 3。"""
    for field, kws, asc, label in _QUAL:
        if any(k in q for k in kws):
            rows = [u for u in universe if u.get(field) is not None and (pool is None or u['code'] in pool)]
            if not rows:
                return {}
            rows.sort(key=lambda u: u[field], reverse=not asc)
            out = {}
            for i, u in enumerate(rows[:3]):
                out[u['code']] = (0.93 - i * 0.01, '%s %s（第 %d 名）' % (label, _fmt_metric(field, u.get(field)), i + 1))
            return out
    return None


def looks_like_metric_query(q):
    """问题里是否出现财务指标 / 阈值，用于决定要不要构建指标快照（避免普通文本搜索也查库）。"""
    s = _clean(q)
    if _NUM_RE.search(s) and re.search(r'\d', s):
        return True
    return any(any(k in s for k in kws) for _, kws, _, _ in _QUAL)


def _metric_matches(q, universe, pool=None):
    """返回 {code: (score, reason)} 或 None（不是指标搜索）。"""
    if not universe:
        return None
    if _NUM_RE.search(q) and re.search(r'\d', q):
        parsed = _parse_num_metric(q, universe, pool)
        if parsed is not None:
            return parsed
    return _qual_metric(q, universe, pool)


def search_companies(query, companies, universe=None):
    """公司搜索主函数；返回按相关度排序的列表。"""
    raw = (query or '').strip()
    if not raw:
        return [{'code': c['code'], 'name': c['name'], 'industry': c.get('industry') or '',
                 'score': 0, 'reasons': []} for c in companies]
    q = _clean(raw)
    uni = universe or []
    if not q:
        return []

    hits = {}
    for c in companies:
        sc, reasons = _text_score(q, c)
        if sc > 0:
            hits[c['code']] = {'code': c['code'], 'name': c['name'], 'industry': c.get('industry') or '',
                               'score': round(sc, 2), 'reasons': reasons}

    pool = set(hits.keys()) or None
    mm = _metric_matches(q, uni, pool)
    if mm:
        by_code = {c['code']: c for c in companies}
        # 有文字命中时，指标只是在候选池里排序：把指标理由补上
        if hits:
            for code, (msc, mr) in mm.items():
                if code in hits:
                    hits[code]['reasons'] = hits[code]['reasons'] + [mr]
                    hits[code]['score'] = round(max(hits[code]['score'], msc), 2)
                # 文字命中但没进指标前 3 的，依然保留为相关公司
        else:
            for code, (msc, mr) in mm.items():
                c = by_code.get(code)
                if c:
                    hits[code] = {'code': code, 'name': c['name'], 'industry': c.get('industry') or '',
                                  'score': round(msc, 2), 'reasons': [mr]}
    items = sorted(hits.values(), key=lambda x: -x['score'])
    return items[:10]
