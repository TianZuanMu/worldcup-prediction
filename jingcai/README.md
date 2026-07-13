# 竞彩数据采集系统 (FIFA20260711)

> 独立的足球比赛数据采集与分析基础设施 · V1.0 · Phase 2 完成
> 五大品种全部就绪：竞彩赔率 · 国际欧赔 · 必发资金面 · 凯利指数 · 赛果

从世界杯预测模型拆分为**独立包**，闭环运行、双管道守护，为任意足球比赛提供结构化数据采集。

---

## 特性

| 数据品种 | 状态 | 数据源 |
|------|:--:|------|
| 竞彩赔率 (HAD/HHAD/TTG/HAFU) | ✅ | 竞彩官方 API `getFixedBonusV1` |
| 国际欧赔 (多公司+凯利) | ✅ | 500.com POST 表单 `europe_xls.php` |
| 必发资金面 (成交价/量/冷热/庄亏) | ✅ | 500.com 投注页 `touzhu-{mid}.shtml` |
| 凯利指数 (自凯利+多公司温差) | ✅ | `kelly.py` 派生计算 |
| 赛果 (含让球/总进球/半全场彩果) | ✅ | 500.com 开奖页 `kaijiang.php` |

---

## 安装

```bash
pip install requests beautifulsoup4 lxml xlrd playwright
python -m playwright install chromium   # 仅高频窗口降级用
```

> 运行目录为**包的父目录**（模块用绝对导入 `from jingcai.config import ...`）。

---

## 架构

```
jingcai/
  config.py     采集调度 · 联赛三级分类 · API 端点 · 分析阈值
  db.py         SQLite · SCD Type 2 去重 · is_backfill 行数偏移
  collector.py  赔率采集守护 · requests/Playwright 双通道 · Define 探活
  result.py     500.com 开奖页赛果管道 · match_num+日期匹配 · 幂等
  betfair.py    必发资金面 · 500.com 投注页 · BetfairSnapshot
  xls.py        国际欧赔 XLS · POST 表单 · 零 Playwright
  kelly.py      凯利指数 · 多公司温差 · TTG→大小球映射
  probe.py      API 探针 · --now / --rapid / --summary
  data/         运行时数据 (DB + XLS 缓存 + 探针)  ← .gitignore
  docs/         诊断文档
```

### 数据流

```
collector --sync  (getMatchListV1)
        │  拉取当前可售/未来比赛
        ▼
   match_info ──────────────┐
        │                   │
  scheduler_tick            │ 赛后
  (按距开球四级频率)         ▼
        │             result (500.com kaijiang)
        ▼             或 API 轮询 → 回填比分
   odds_snapshot            │
  (仅存变化点·SCD Type 2)   ▼
                       match_info.status=Finished
  旁路: betfair(资金面) · xls(国际欧赔) · kelly(派生特征)
```

---

## 快速开始

```bash
# 守护进程 (建议 24/7 常驻·见下方运维要点)
python -m jingcai.collector --daemon    # 赔率采集 + Define 探活 + API 赛果轮询
python -m jingcai.result --daemon        # 500.com 赛果 (耐久路径·每 4h)

# 手动操作
python -m jingcai.collector --sync       # 同步比赛列表
python -m jingcai.result --date 2026-07-11   # 补录指定日期赛果
python -m jingcai.xls --all              # 批量下载国际欧赔
python -m jingcai.betfair --match-id 1359166   # 单场必发数据
python -m jingcai.probe --now            # 即时 API 诊断
```

---

## 采集频率 (赛前 72h → 开球)

| 时段 | 间隔 | 次数 |
|------|:--:|:--:|
| 72h → 48h | 6h | 4 |
| 48h → 24h | 2h | 12 |
| 24h → 6h | 1h | 18 |
| 6h → 开球 | 15min | ~24 |
| **合计** | | **~58 次/场** |

赛后：不采赔率，仅轮询赛果（每 30min，4h 后放弃）。

---

## 数据库表

| 表 | 内容 |
|------|------|
| `match_info` | 比赛信息 · 状态 · 比分 · `xls_match_id` 映射 |
| `odds_snapshot` | HAD/HHAD/TTG/HAFU 赔率快照 (SCD Type 2·仅变化点) |
| `betfair_data` | 必发成交价/量 · 冷热指数 · 庄家盈亏 |
| `euro_odds` | 国际欧赔 · 多公司赔率 + 凯利 |

---

## 核心设计

**SCD Type 2 去重** — 只比对最新一条，值变化才 INSERT，赔率不变零写入；`captured_at` 严格代表首次出现时间。首次拉取用行数偏移回填完整历史（初盘→即时）。

**Define 探活** — `getMatchListV1` 漏掉的比赛用 `getFixedBonusV1` 补发现：检查 `hadList[-1]` 的 h/d/a > 0 判定开盘，`Define → Selling`。

**500.com 赛果优于竞彩 API** — 数据永久保留、单请求全天、附赠让球/总进球/半全场彩果；而 `getMatchListV1` 完赛即消失。

**XLS 下载是 POST 表单** — 不是 URL 下载，是 `POST /fenxi/europe_xls.php`，requests 直连、零 Playwright、2 秒完成。

**双通道采集** — requests 优先；赛前 ≤30min 高压窗口 WAF 易拦截 → Playwright 优先。

---

## ⚠️ 运维要点

1. **守护进程需 24/7 常驻。** `getMatchListV1` 是"可售窗口"API，比赛一结束就从返回中消失。若守护未在比赛可售期间运行，该场永不进 `match_info`，其 500.com 赛果也无处 join（result 只回填已追踪的比赛，这是设计如此——无赛前赔率的比赛对建模无价值）。

2. **网络分流。** 竞彩/500.com 为境内站点（需直连、代理**关**）；`git push`/GitHub 为境外（需代理**开**）。本仓库已配 `http.proxy=http://127.0.0.1:7897`。

3. **赛果耐久路径是 `result.py`（500.com），非 API。** collector 内的 `_collect_result` 走 `getMatchListV1`，完赛掉出后不可靠；500.com 开奖页才是永久记录。

---

## 当前状态 (2026-07-12)

比赛 19 场 · 赔率 154 条 · 赛果 0 场 · 必发 15 条 · 欧赔 52 条

---

## Roadmap

- **Phase 3a** — 数据积累到 22+ 场完赛
- **Phase 3b** — 特征提取 + 基线 Logistic
- **Phase 3c** — XGBoost + 滚动回测 (50+ 场后)

---

*独立于世界杯预测模型 · 通用足球数据采集基础设施*
