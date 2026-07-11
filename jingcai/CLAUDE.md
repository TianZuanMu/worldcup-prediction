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
  betfair.py       必发·500.com投注页·冷热/盈亏
  xls.py           国际欧赔·POST表单·零Playwright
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
| euro_odds | 国际欧赔·多公司赔率+凯利 |
| pending_matches | 未匹配数据·待人工关联 |

## 数据品种覆盖

| 品种 | 状态 | 数据源 |
|------|:--:|------|
| 竞彩赔率 | done | 竞彩API getFixedBonusV1 |
| 国际欧赔 | done | 500.com POST表单 europe_xls.php |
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
不是URL下载·是POST表单 /fenxi/europe_xls.php
requests直连·零Playwright·2秒完成

## 当前状态 (2026-07-12)

比赛约30场·赔率376条·赛果6场·必发15条·欧赔52条

## Phase 3 路线

Phase 3a (本周末): 数据积累到22+场完赛
Phase 3b (下周一): 特征提取+基线Logistic
Phase 3c (50+场后): XGBoost+滚动回测
