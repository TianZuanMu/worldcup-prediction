# 竞彩数据采集系统 V1.0

> 2026-07-12 · 独立于世界杯预测模型 · 五大品种全部就绪 · Phase 2 完成

## 环境

```bash
pip install requests beautifulsoup4 xlrd playwright
cd C:/Users/A/PyCharmMiscProject
```

## 架构

```
jingcai/
  config.py        采集调度·联赛分级·API端点
  db.py            SQLite SCD Type 2·is_backfill
  collector.py     赔率采集守护·Define探活
  result.py        500.com赛果管道
  betfair.py       必发·500.com投注页·冷热/盈亏·变频调度--tick(同赔率)
  xls.py           4盘下载·euro(POST零浏览器)+亚盘/大小球/让球(Playwright)·变频调度--tick(同赔率)
  xls_parse.py     亚盘/大小球/让球解析·文字盘口·让球双格式
  discover.py      xls_match_id自动发现·竞彩编号(hd_box_this)精确匹配·零误配
  kelly.py         凯利指数·多公司温差·TTG映射
  probe.py         API探针·--now/--rapid
  data/            运行时数据 + XLS缓存 + 探针
  docs/            诊断文档
```

## 快速命令

```bash
python -m jingcai.collector --daemon &
python -m jingcai.result --daemon &
python -m jingcai.collector --sync
python -m jingcai.xls --all
python -m jingcai.probe --now
python -m jingcai.result --date 2026-07-11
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

| 表 | 内容 |
|------|------|
| match_info | 比赛信息·状态·xls_match_id |
| odds_snapshot | HAD/HHAD/TTG/HAFU (SCD Type 2) |
| betfair_data | 必发成交价/成交量/冷热/庄家盈亏 |
| euro_odds | 国际欧赔·多公司赔率+凯利 (不打码) |
| asian_odds | 亚盘·盘口/主客水位·初盘+即时 (公司名打码) |
| totals_odds | 大小球·盘口/大小水位·初盘+即时 (公司名打码) |
| handicap_odds | 让球指数·多档位胜平负·line列区分 (公司名打码) |

## 数据品种覆盖

| 品种 | 状态 | 数据源 |
|------|:--:|------|
| 竞彩赔率 | done | 竞彩API getFixedBonusV1 |
| 国际欧赔 | done | 500.com POST表单 europe_xls.php (零浏览器·不打码) |
| 亚盘/大小球/让球 | done | 500.com Playwright点击下载 (公司名硬打码·值真实) |
| 必发资金面 | done | 500.com投注页 touzhu-{mid}.shtml |
| 凯利指数 | done | kelly.py (竞彩自+多公司温差) |
| 赛果 | done | 500.com开奖页 kaijiang.php |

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

## 当前状态 (2026-07-12)

比赛19场·赔率154条·赛果0场·必发15条·欧赔52条

## Phase 3 路线

Phase 3a (本周末): 数据积累到22+场完赛
Phase 3b (下周一): 特征提取+基线Logistic
Phase 3c (50+场后): XGBoost+滚动回测
