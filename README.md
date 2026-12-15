# FinResearch · 金融投研系统（两周 MVP）

基于 DeepSeek 大模型的金融投研工作台。把“读年报”做成一条研究链路：

**年报解析 → 财务指标 → 估值定价（DCF / PE / PB）→ 投资结论（评级 / 目标价 / 逻辑 / 风险）→ 同业对比 → 投研简报**

系统的落点是“值多少钱、该不该买、风险在哪”，而不是单纯罗列财务数据。

- 后端：FastAPI + SQLite + PyMuPDF
- 前端：原生 HTML/CSS/JS（无构建、无 Node）
- AI：配置了 `DEEPSEEK_API_KEY` 调 DeepSeek，未配置时自动降级为本地规则引擎（离线也能演示）
- 数据算法：PDF 抽取、杜邦拆解、风险规则、证据检索/拒答、关系图谱数据、DCF/PE 参数化估值

![界面截图](docs/screenshot.png)

![季度视图](docs/quarter.png)

## 一、快速开始

> 数据库：MySQL 8（localhost:3306，库名 `finresearch`，默认 root / Gt221127，可用环境变量覆盖）。首次启动自动建库建表并写入真实财报数据。

### Windows（推荐，两步）

1. 双击项目里的 **`run.bat`**（或 `启动系统.bat`）——脚本会自动创建运行环境、安装依赖、启动服务，**并自动打开浏览器**。
2. 浏览器里用演示账号登录：

| 用户名 | 密码 |
|---|---|
| `researcher` | `demo1234` |

说明：

- 第一次运行要装依赖，约 1 分钟，窗口里会显示 `[1/3] → [3/3]`；之后再运行是秒开。
- 如果浏览器没自动打开，手动访问窗口里显示的地址（默认 <http://127.0.0.1:8000>）。
- 8000 端口被占用时会自动换到 8001、8002……窗口里会打印实际地址。
- **不要直接双击 `static/index.html`**，那样只是打开一个静态文件，接口全都不通。
- 想跳过登录演示，访问 `http://127.0.0.1:8000/?demo=1`。

### 命令行 / macOS

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 二、页面上能做什么

| 区域 | 功能 |
|---|---|
| 投资结论 | 评级（买入/增持/中性/减持）、目标价、上行空间、核心逻辑 3–4 条、风险提示 3 条 |
| 估值测算 | DCF（WACC/增长率可调）+ PE 法 + PB 参考，输出目标价区间与现价对比 |
| 同业对比 | 同行业公司的营收增速、净利率、ROE、资产负债率、PE 横向对比 |
| 关键财务 | 8 个指标 + 多期趋势（折线/柱状可切换） |
| 研究与解读 | 三段式解读（经营质量/风险点/关注问题），每段带原文引用 |
| 数据底稿 | 三表 10 个科目，可点击校对 |
| 共享报告库 | 所有用户上传的财报写入同一个 SQLite 库（WAL 模式），可按「全部/我上传的」查看，显示上传者与时间，点「查看」直接跳转到对应公司+报告期 |
| 左侧公司列表 | 预置 10 家公司（白酒 / 乳制品 / 调味品 / 家电 / 医药 / 新能源），2021—2024 年度 + 2023/2024 季度 |
| 左侧上传区 | 上传一份文本层 PDF 年报，填写代码与报告期，后台解析并轮询进度 |
| 账号 | 注册 / 登录 / 记住我（30 天内免登录）/ 修改密码；所有用户同一角色，不设管理员 |
| 关键指标 | 8 个指标卡片 + **多指标折线趋势**（营收/净利/净利率/毛利率/ROE/负债率可勾选） |
| 年度 / 季度 | 「年度报表 / 季度报表」一键切换，年度 2021—2024，季度 2023Q1—2024Q4 |
| 三表科目 | 10 个核心科目，显示页码与置信度，**点击金额可直接改**，改完指标自动重算 |
| AI 解读 | 三段式（经营质量 / 风险点 / 关注问题），每段带「第 N 页 · 引用」标签，点击可看原文 |
| 导出简报 | 生成 PDF 简报（含公司概况、指标、解读、免责声明） |

## 三、数据来源与口径（真实数据）

系统内置的是**真实财报数据**，不是编造数字：

| 数据 | 来源 | 说明 |
|---|---|---|
| 利润表 / 资产负债表 / 现金流量表 | 新浪财经（`vDOWN_ProfitStatement` 等接口） | 2022—2025 年报 + 2024Q4—2026Q3 季度 |
| 现价、总市值→总股本 | 腾讯证券行情（`qt.gtimg.cn`） | 现价可手动改（无行情源时可演示） |
| 行业分类 | 本项目人工归类 | 食品饮料 / 家用电器 / 医药生物 / 电力设备 |

**共享数据库（MySQL）**：所有用户上传的财报都写进同一个 MySQL 库 `finresearch`（localhost:3306，默认 root，连接名 finresearch，可用 Navicat 直接打开查看）。表结构与 SQLite 版一致：`users / companies / filings / financial_items / insights / briefs / theses / quotes`，其中 `filings.uploaded_by` 记录上传者，个人中心与共享报告库据此区分「我上传的」和「其他用户/系统预置」。首次启动会自动建库、建表并写入预置数据；连接参数可用环境变量 `FR_DB_HOST / FR_DB_PORT / FR_DB_USER / FR_DB_PASSWORD / FR_DB_NAME` 覆盖。

抓取脚本：`scripts/fetch_real_data.py`（`python scripts/fetch_real_data.py` 可重新拉取并生成 `app/real_data.json`）。

**口径说明：**

- 季度数据为**单季**：Q2 = 半年报 − 一季报，Q3 = 三季报 − 半年报，Q4 = 年报 − 三季报；
- 利润取**归母净利润**（用于 EPS 与 PE）；
- 增长率默认取**近 3 年营收复合增速（CAGR）**，可在估值区手动改；
- 数据质检：营收同比跌幅 >50% 或涨幅 >100% 的年份视为披露口径异常，自动剔除（如某公司 2025 年数据异常已剔除，改用最近年报）；
- 测试用的 10 份 PDF 是**格式样例**（数字与真实数据不同），只用于演示“上传→解析”流程。

## 四、数据与评测交付物（试点版）

- Pipeline：现有上传流程可处理 PDF → 文本解析（扫描页可尝试本机 Tesseract OCR）→ 规则抽取科目并统一为人民币元 → 保存页码/来源/置信度；指标与证据片段沿用现有接口。
- 指标：现有接口提供基础指标；`app.research.dupont` 和 `risk_flags` 提供杜邦拆解与阈值规则函数，供后端后续接入。风险阈值仅用于课堂演示。
- 图谱：`app.research.build_graph` 可从公司、行业和财务事实构造带来源信息的三元组；没有证据的供应商/客户关系不会伪造。样例 JSON：`docs/graph_sample.json`。
- RAG：`app.research.retrieve_evidence` 使用报告片段检索；没有达到匹配阈值时返回拒答。
- 估值：`app.research.dcf_value` 与 `app.research.pe_value` 支持显式假设下的 DCF 与 PE 参数计算。
- 抽取标注和试点评测：`data/evaluation/annotations.json`；运行 `python scripts/evaluate_pipeline.py` 可重算 `docs/extraction_accuracy_report.md` 与 `docs/evaluation_report.md`。

当前准确率报告只覆盖一份教学模拟文本 PDF 的 10 个字段，不能代表扫描件或真实年报的泛化准确率。

## 五、测试数据（可直接上传）

`samples/测试年报/` 下准备了 10 份文本层年报 PDF，**一家公司一份**，可直接在页面左侧上传。系统内置了 10 家公司 × 4 年年度 + 2 年季度的示例数据，不传文件也能直接看：

| 文件 | 公司代码 | 报告期 | 说明 |
|---|---|---|---|
| 600519_贵州茅台_2020年报.pdf | 600519 | 2020 | 已预置 2022—2024，2020 用于测试解析 |
| 000858_五粮液_2021年报.pdf | 000858 | 2021 | 已预置 2022—2024 |
| 600809_山西汾酒_2021年报.pdf | 600809 | 2021 | 已预置 2022—2024 |
| 000568_泸州老窖_2024年报.pdf | 000568 | 2024 | 新增公司，可直接上传 |
| 600887_伊利股份_2024年报.pdf | 600887 | 2024 | 新增公司 |
| 603288_海天味业_2024年报.pdf | 603288 | 2024 | 新增公司 |
| 000333_美的集团_2024年报.pdf | 000333 | 2024 | 新增公司 |
| 600690_海尔智家_2024年报.pdf | 600690 | 2024 | 新增公司 |
| 600276_恒瑞医药_2024年报.pdf | 600276 | 2024 | 新增公司（医药） |
| 300750_宁德时代_2024年报.pdf | 300750 | 2024 | 新增公司（新能源） |

上传步骤：左侧填「股票代码」和「报告期」→ 选择对应 PDF → 点「上传并解析」，约 2～3 秒完成，科目表出现 10 条数据。

> - 这些 PDF 是**教学模拟数据**（数值参考公开财报量级），不是真实年报扫描件，仅用于功能测试。
> - 同一公司同一报告期只保留一份成功记录，重复上传会提示“已存在”；想重测请换报告期，或删除 `data/finresearch.db` 重置。

## 六、手机访问（移动端）

手机和电脑连同一个 WiFi，打开启动窗口里打印的 **「手机访问：http://10.x.x.x:8000」** 即可（电脑端会自动弹浏览器，手机端需要手动输入这个地址）。

- 页面自动变成单列布局：公司列表变成可横向滑动的卡片，指标两列排布，表格左右滑动查看全部列；
- 按钮最小高度 42px，适合手指点按；
- 不需要装 App、不需要打包，和电脑端是同一个服务、同一份数据。

![手机端界面](docs/mobile.png)

> 手机打不开时依次检查：① 手机与电脑是否在同一网段；② Windows 防火墙首次会弹窗，选「允许访问」；③ 公司/校园网常开启“AP 隔离”，此时手机访问不到电脑，可改用手机热点让电脑连上再试。

## 七、目录结构

```
finresearch/
├─ app/
│  ├─ main.py        # 路由（业务接口 + /health + 静态页面）
│  ├─ db.py          # SQLite 建表 + 示例数据
│  ├─ auth.py        # HMAC 签名 token（简化版 JWT）
│  ├─ extract.py     # PDF 文本提取 + 10 科目规则抽取
│  ├─ metrics.py     # 基础指标公式
│  ├─ research.py    # 杜邦、风险、RAG检索、图谱、DCF/PE估值
│  ├─ insight.py     # DeepSeek 调用 + 规则降级
│  ├─ brief.py       # 简报 PDF 生成
│  ├─ config.py      # 路径与配置
│  └─ errors.py      # 业务异常
├─ static/           # index.html / app.js / style.css
├─ data/             # 运行后生成：finresearch.db、uploads/、briefs/
├─ samples/          # 测试用年报（可上传体验解析）
├─ requirements.txt
├─ run.bat           # Windows 一键启动
├─ run.sh
└─ README.md
```

## 八、配置

| 环境变量 | 说明 | 默认 |
|---|---|---|
| `DEEPSEEK_API_KEY` | DeepSeek API Key；不配则用规则引擎 | 空 |
| `FR_MODEL` | 模型名 | `deepseek-chat` |
| `FR_SECRET` | token 签名密钥，部署时务必改 | 开发默认值 |

PowerShell 里临时设置：

```powershell
$env:DEEPSEEK_API_KEY="sk-xxxx"
python -m uvicorn app.main:app --port 8000
```

## 九、五分钟演示路径

1. 打开 `http://127.0.0.1:8000/?demo=1`（自动登录）
2. 左侧点「贵州茅台」→ 看指标卡片与营收趋势
3. 三表科目里点「营业收入」的金额，改成别的数 → 回车，指标立刻重算（演示人在回路）
4. 点右上「生成 AI 解读」→ 三段结论出现，点「第 42 页 · 引用」看原文
5. 点「导出简报 PDF」→ 下载一份两页的投研简报
6. （可选）左侧上传 `samples/sample_600519_2021.pdf`，代码填 `600519`、报告期填 `2021`，看解析进度与页码溯源

## 十、接口

完整契约见《金融投研系统_接口文档_v1.0》。启动后也可打开 <http://127.0.0.1:8000/docs> 查看 FastAPI 自动生成的接口文档。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/auth/login` | 登录 |
| GET | `/api/v1/companies` | 公司列表 |
| GET | `/api/v1/companies/{code}/periods` | 可选年度/季度列表 |
| POST | `/api/v1/filings` | 上传年报（multipart） |
| GET | `/api/v1/filings/{id}` | 解析进度 |
| GET | `/api/v1/companies/{code}/financials` | 三表科目 |
| PATCH | `/api/v1/financials/{item_id}` | 校对科目 |
| GET | `/api/v1/companies/{code}/metrics` | 指标与序列 |
| POST | `/api/v1/companies/{code}/insights` | 生成解读 |
| GET | `/api/v1/companies/{code}/insights/{period}` | 获取解读 |
| POST | `/api/v1/companies/{code}/briefs` | 生成简报 |
| GET | `/api/v1/briefs/{id}` | 简报状态 |
| GET | `/api/v1/briefs/{id}/file` | 下载简报 |
| GET | `/health` | 健康检查 |

## 十一、与接口文档的两处差异（有意为之）

1. **指标清单**：文档写的是 `current_ratio`（流动比率），但本期只抽了 10 个科目、没有流动资产/流动负债，所以实现里换成了 `np_growth`（净利润增速），仍为 8 个指标。
2. **生成类接口是同步返回**：文档描述为 `pending` + 轮询，实现里数据量小，直接返回 `success`；前端按文档的轮询逻辑兼容两种返回。

## 十二、已知限制

- 文本层 PDF 优先；扫描页会尝试 PyMuPDF OCR，但需要本机安装 Tesseract 与 chi_sim 中文语言包，否则会提示改用文本层 PDF
- 单用户演示，未做多角色权限
- 抽取是规则匹配，复杂排版可能漏项，页面上可手工修正；准确率报告目前仅覆盖一份模拟 PDF
- 当前图谱以公司行业归属和财务事实为主，样例没有足够供应商/客户标注，产业链实体边仍需补充真实证据
- DCF 和 PE 估值需要使用者输入假设，不自动提供预测，也不构成投资建议
- 示例公司数据为教学用简化数据，非真实财报精确值

## 十三、三人分工对应（谁改哪里）

| 成员 | 负责目录/文件 |
|---|---|
| A（后端） | `app/main.py`、`app/db.py`、`app/auth.py`、`app/brief.py`、`run.bat` |
| B（数据/算法） | `app/extract.py`、`app/metrics.py`、`app/insight.py` |
| C（前端） | `static/*`，联调时只看 `/docs` 与接口文档 |

## 十四、常见问题

**双击 run.bat 后窗口一闪就没了 / 一堆乱码报错**：说明 `run.bat` 的文件被保存成了 Unix 换行（LF）。本仓库的 `run.bat` 已按 Windows 规范（GBK + CRLF）重写，如仍异常，右键 → 编辑，确认换行是 CRLF，或直接用命令行运行 `python start.py`。

**浏览器没自动打开**：看窗口里打印的地址，手动访问；或直接打开 <http://127.0.0.1:8000>。

**端口被占用（WinError 10048）**：如果本系统已经在运行，`start.py` 会检测到并直接打开浏览器，不会再重复启动；若不想复用，可手动 `python start.py`，它会自动换到 8001、8002……并打印实际端口。

**页面按钮点不动**：多半是浏览器缓存了旧页面。本系统已给 `app.js` / `style.css` 加了版本号，并让 HTML/JS/CSS 返回 `no-store`，按 **Ctrl + F5** 强刷一次即可。

**安装依赖很慢**：换清华源
`pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple`

**上传后一直失败**：多半是扫描件或加密 PDF，换一份文本层 PDF（能选中文字复制的那种）。

**想重置数据**：停止服务，删除 `data/finresearch.db`，重启后会重新写入示例数据。
