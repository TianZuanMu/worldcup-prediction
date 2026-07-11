# 竞彩数据采集系统

独立于世界杯预测模型，为通用足球比赛数据采集提供基础设施。

## 模块

| 文件 | 功能 |
|------|------|
| `config.py` | 采集调度·联赛分级·API端点·重试参数 |
| `db.py` | SQLite SCD Type 2·指纹去重·`is_backfill` |
| `collector.py` | 赔率采集守护·双通道(requests+Playwright)·Define探活 |
| `result.py` | 500.com开奖页赛果管道·match_num匹配·幂等 |
| `probe.py` | API探针·`--now`/`--rapid`/`--summary` |

## 快速开始

```bash
# 启动全部守护
python -m jingcai.collector --daemon &
python -m jingcai.result --daemon &

# 同步比赛列表
python -m jingcai.collector --sync

# 即时诊断
python -m jingcai.probe --now
```

## 采集频率

| 时段 | 间隔 | 次数 |
|------|:--:|:--:|
| 赛前72h→48h | 6h | 4 |
| 赛前48h→24h | 2h | 12 |
| 赛前24h→6h | 1h | 18 |
| 赛前6h→开球 | 15min | ~24 |

## 数据存储

- `data/jingcai.db` — 比赛信息 + 赔率快照 (SCD Type 2)
- `data/probes/` — 探针状态和摘要
