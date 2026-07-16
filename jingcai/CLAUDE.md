# 竞彩数据采集系统 V1.2

> 2026-07-13 · nowscore(捷报比分)接入 · 亚盘/大小球公司名干净 · 六任务常驻

## 环境

```bash
pip install requests beautifulsoup4 xlrd playwright
cd C:/Users/A/PyCharmMiscProject
```

## 架构

```
jingcai/
  config.py        采集调度·联赛分级·API端点·nowscore URL
  db.py            SQLite SCD Type 2·is_backfill·source列
  collector.py     赔率采集守护·Define探活
  result.py        500.com赛果管道
  betfair.py       必发·500.com投注页·冷热/盈亏
  xls.py           500.com欧赔POST·三盘Playwright(备用)
  xls_parse.py     亚盘/大小球/让球解析·文字盘口·让球双格式
  discover.py      xls_match_id自动发现
  nowscore.py      🆕 捷报比分采集器(欧赔JS+三盘HTML)·自动发现+变频调度
  bookmaker_map.py 🆕 公司名归一化(英文全名+中文缩写→标准名)·51条预置
  kelly.py         凯利指数·多公司温差·TTG映射
  probe.py         API探针·--now/--rapid
  data/            运行时数据 + XLS缓存 + 探针 + run_nowscore.bat
  docs/            诊断文档
```

## 快速命令

```bash
python -m jingcai.collector --daemon &
python -m jingcai.result --daemon &
python -m jingcai.collector --sync
python -m jingcai.xls --all --market euro          # 仅欧赔(500.com)
python -m jingcai.nowscore --all                    # 欧赔+亚盘+大小球(捷报)
python -m jingcai.nowscore --discover               # 自动发现新比赛映射
python -m jingcai.nowscore --match-id 2912196       # 单场采集
python -m jingcai.probe --now
```

> 🔧 24/7 常驻(Windows 计划任务·换机重建)见 `docs/DEPLOY.md`。

## 采集频率 (赛前72h到开球)

| 时段 | 间隔 | 次数 |
|------|:--:|:--:|
| 72h-48h | 6h | 4 |
| 48h-24h | 2h | 12 |
| 24h-6h | 1h | 18 |
| 6h-开球 | 15min | ~24 |

## 数据库表

| 表 | 内容 | source |
|------|------|:--:|
| match_info | 比赛信息·状态·xls_match_id·nowscore_id | — |
| odds_snapshot | HAD/HHAD/TTG/HAFU (SCD Type 2) | — |
| betfair_data | 必发成交价/成交量/冷热/庄家盈亏 | 500.com |
| euro_odds | 欧赔·多公司+凯利 | 500xls / **nowscore** |
| asian_odds | 亚盘·盘口/主客水位 | **nowscore** |
| totals_odds | 大小球·盘口/大小水位 | **nowscore** |
| handicap_odds | 让球指数·多档位胜平负 | (空·待数据源) |
| bookmaker_map | 🆕 公司名归一化·51条预置+自动学习 | — |

## 数据品种覆盖

| 品种 | 状态 | 数据源 |
|------|:--:|------|
| 竞彩赔率 | ✅ | 竞彩API getFixedBonusV1 |
| 欧赔 | ✅ | 500.com POST (52家) + **nowscore JS (170家)** |
| 亚盘 | ✅ | **nowscore HTML (15家·公司名干净)** |
| 大小球 | ✅ | **nowscore HTML (18家·公司名干净)** |
| 让球指数 | ❌ | 空缺·nowscore不提供·500.com打码 |
| 必发资金面 | ✅ | 500.com投注页 touzhu-{mid}.shtml |
| 赛果 | ✅ | 500.com开奖页 kaijiang.php |

## nowscore 数据源 (🆕 V1.2)

| 接口 | URL | 格式 |
|------|------|------|
| 欧赔 | `1x2.nowscore.com/{mid}.js` | `var game=Array("id\|en_name\|...\|cn_abbr\|...")` |
| 三盘 | `live.nowscore.com/odds/match/{mid}.htm` | HTML table.oddstablebox·colspan=3 |
| 比赛发现 | `cp.nowscore.com/buy/jingcai.aspx?typeID=105` | HTML #MatchTable |

- match_num 是三平台(竞彩/500.com/nowscore)共同键
- nowscore_id 通过 --discover 自动映射·tick 内置发现
- 欧赔 170+家(含小众)·亚盘/大小球 15-18家(主流)
- 公司名归一化: 英文全名优先→中文缩写子串→euro_odds已有数据匹配

## 核心设计

### SCD Type 2 去重
只比对最新一条·值变化才INSERT·is_backfill用行数偏移

### Define 探活
getMatchListV1漏掉的比赛用getFixedBonusV1补发现
_probe_match_open(): 检查h/d/a大于0判定开盘

### 500.com赛果优于竞彩API
数据永久保留·单请求全天·附赠彩果字段

### XLS下载 (关键发现)
- 欧赔: POST表单 /fenxi/europe_xls.php·requests直连·零浏览器·2秒·公司名完整
- 亚盘/大小球/让球: 直连.xls恒404·POST端点缺参数 → 只能Playwright打开分析页点下载按钮
  (a.tb_xiazai_btn.downpl)·一次会话下三盘·6h缓存
- 公司名打码: 三盘XLS导出对公司名硬打码 (登录/VIP均无解·已验证)·盘口/水位/赔率值真实·
  → xls_parse.unmask_bookmaker() 按固定清单(长度+可见字符位)还原·12/16命中·
    锚点公司(威廉/立博/澳门/皇冠/Bet365/Pinnacle)全中·多义(1****等)保留打码

### 让球指数双格式
Format1(30行)每公司2行统一让球·Format2(72行)每公司4行两档位·
同公司名+同档位配对·line列区分·移植自世界杯 parse_handicap_index

## 当前状态 (2026-07-16)

- 比赛 44 场 · Selling 20 场 · Finished 24 场
- 竞彩快照 400+ 条 · 必发 280+ 条
- nowscore 欧赔 3,500+ 条 (21场) · 亚盘 250+ 条 · 大小球 280+ 条
- 500.com 欧赔 3,000+ 条 (34场)
- 计划任务 6/6 运行中
- Selling ns映射: 15/20 · xls映射: 20/20
- 世界杯决赛圈: 三四名(法国VS英格兰 ns=2907407) + 决赛(西班牙VS阿根廷 ns=2907406) 已映射
- 已知缺口: handicap_odds 全空 (nowscore不支持·500.com打码)

## 🆕 V1.3 修复 (2026-07-15)

### Bug 修复

| # | 问题 | 文件 | 修复 |
|:--:|------|------|------|
| 1 | `matched` 变量名 typo → `--tick` 每次崩溃 | `nowscore.py:92` | `matched` → `mapped` |
| 2 | 500.com 按开球日期查询 → 非当天开球场次系统性无法命中 | `discover.py:L101-142` | 改为当天页面 + 未来2天兜底 |

### 数据修复

| # | 比赛 | 问题 | 修复 |
|:--:|------|------|------|
| 2040511 | 杰尔VS雷克维京 | match_num错误(周四→周二)·队名不匹配·ns_id缺失 | 修正 → ns_id=2999988 |
| 2040523 | 圣路易城VS堪萨斯城 | match_num错误(周五→周四)·队名不匹配·ns_id+xls双缺 | 修正 → ns_id=2908634·xls_id=1427669 |
| — | 9场Selling | xls_match_id缺失 | 500.com 07-15页面批量映射 |

### 设计决策 (2026-07-15)

- 500.com `?e=DATE` 返回当天全部在售场次（含未来2-3天），非仅该日开球
- `_upsert_nowscore_id` 子串匹配对队名译名差异敏感（圣路易城 vs 圣路易斯城）→ 需人工修正DB队名
- Define 场次（欧联杯）赛前24h才上架·三平台均无数据·正常现象

## 设计决策 (2026-07-13)

- 500.com 三盘 XLS 公司名硬性打码无法使用 → nowscore 替代
- 500.com Playwright 下载因按钮 rect=0x0 失效 → 保留代码备用
- 两源欧赔共存 (500xls + nowscore) → source 列隔离
- bookmaker_map 精确匹配优先·模糊匹配仅用于人工确认
