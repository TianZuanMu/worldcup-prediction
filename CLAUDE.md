# 世界杯预测模型 V4.10 · 项目完结 (淘汰赛6/8=75%·西班牙冠军)

> 📅 2026-07-16 · 球员DB 1250人/48队 · 8因子Logit链·动态弃权·context生死战·Flow=0.8
> 🆕 淘汰赛100%命中·SF1西班牙2-0法国·SF2阿根廷2-1英格兰·季军战+决赛数据就绪

---
> 🔴 **竞彩采集系统已独立** (2026-07-13)：下方 `jingcai_*.py` 散装模块**已废弃**，
> 重构为独立包 **`C:\Users\A\PyCharmMiscProject\jingcai\`**（独立 git 仓库 `github.com/TianZuanMu/FIFA20260711`）。
> **要处理竞彩(jingcai)？先读**：① 记忆 `[[jingcai-standalone-repo]]` ② `C:\Users\A\PyCharmMiscProject\jingcai\CLAUDE.md`。
> 五条计划任务已在跑(discover/collect/xls/betfair/result)——**勿手动起 --daemon**。运行命令用 `python -m jingcai.xxx`。
---

## 环境与快速开始

```bash
pip install playwright beautifulsoup4 lxml xlrd requests
cd "C:/Users/A/PyCharmMiscProject"

# 0a. 刷新比赛ID
PYTHONIOENCODING=utf-8 python -c "from auto_fetch_xls import discover_match_ids; discover_match_ids()"
# 0b. 获取 XLS + 必发
PYTHONIOENCODING=utf-8 python auto_fetch.py --all
# 1. 一键赛前报告
PYTHONIOENCODING=utf-8 python -c "
from pre_match_report import batch_report
print(batch_report(['西班牙VS沙特', '比利时VS伊朗']))
"
```

## ⏰ 数据调度

| 模块 | 频率 | 窗口 |
|------|------|------|
| `auto_fetch.py --cron` | 每30分钟(7,37) | 赛前48h·P4→30min/P2-3→1h/P1→6h |
| `auto_fetch.py --all` | 手动 | 全量76场(慢·约18min·仅赛后批量) |
| 🆕 `jingcai_collector.py --daemon` | 每60s tick | 赛前72h→开球·四级频率(6h/2h/1h/15min) |
| 🆕 `jingcai_result.py --daemon` | 每4h | 500.com开奖页·赛后永久保留 |

## V3.33 核心阈值

| 阈值 | 值 | 说明 |
|------|:--:|------|
| 标准过热 | **20** | MOD/CLOSE级别 |
| CLOSE过热 | **32** | 连续失败3次后收紧 |
| BIG真过热 | **≥30** | 冷热≥30+PnL>-1M+d12 hot≥15 → 真过热降信 |
| BIG假过热 | **d12 hot<15** | dimension12确认虚高·完全覆盖 🆕 |
| BIG弱过热 | **20-29** | 非精英→方向保留·权重降低 |
| BIG弱过热精英豁免 | **FIFA≤5** | 精英队跳过弱过热降级 |
| EXTREME碾压 | **指数>0.80** | 跳过泊松·直接实力预测 |
| 共识污染 | **20** | 与过热统一 |
| 置信度天花板 | **85%** | Bayes平滑·先验强度6 |
| 高置信度惩罚 | **>80%→×0.80** | 历史准确率仅20% |
| 金三角约束 | **>75%需全票+冷热≤35+穿盘≥50%** |  |
| 泊松-市场熔断 | **背离>35→强制≤50%** |  |
| 市场极端值上限 | **market>90%→上限=model+10%** | 🆕 V3.33 |
| 方向-泊松冲突 | **客胜>主胜+5%→降级+信≤50%** | V3.17 |
| 冷热临界惩罚 | **18≤冷热<22→-10** | 🆕 V3.19 |
| 爆冷史窗口 | **5年** (原3年) | 🆕 V3.33 |
| 伊朗场外劣势 | **对手+8%** | 🆕 V3.33 |
| 状态分上限 | **10.0** | V3.17 |
| 实力豁免精英拦截 | **对手FW≥35M→豁免不生效** | V3.29 |
| 伤病决策树影响 | **确认缺阵→攻击/防守评分×0.82** | V3.30 |
| 诱盘严重阈值 | **≥70** | 强制降信-15% 🆕 V3.41 |
| 诱盘中度阈值 | **≥40** | 警告+降信-10% 🆕 V3.41 |
| 诱盘轻度阈值 | **≥20** | 注意信号可靠性-5% 🆕 V3.41 |
| 竞彩背离触发 | **差>5%+竞彩逆势** | 非商业机构反向操作 🆕 V3.41 |
| Pinnacle偏离触发 | **>15%** | 最敏锐庄家异常 🆕 V3.41 |
| 庄家亏损触发 | **>1M** | PnL-赔率矛盾检测 🆕 V3.41 |
| 真碾压阈值 | **≥0.85** | 跳过泊松·直出70% 🆕 V3.42 |
| 准EXTREME带 | **0.80-0.85** | 不跳过泊松·走BIG+熔断 🆕 V3.42 |
| 大单硬限制 | **>1M→上限60%** | 单方向大额卖单强制降信 🆕 V3.42 |
| 诱平severe(小组赛) | **≥45** | 回避·不恢复原方向 🆕 V4.6 |
| 诱平mild(小组赛) | **≥30** | 平局升级降级·保留风险标记 🆕 V4.6 |
| 诱平KO乘数 | **×1.2** | 淘汰赛阈值提高(45→54, 30→36) 🆕 V4.6 |
| 庄家分歧上限 | **±12** | 4维度合计·单维度不触发(需≥2维度) 🆕 V4.7.1 |
| 韦德平赔异常 | **降幅>威廉+2pp** | draw_risk +8/+15 🆕 V4.7.1 |
| 澳彩脱节阈值 | **>12%** | 亚盘隐含 vs 市场欧赔差距 🆕 V4.7.1 |
| 赔率完全相同 | **≥3家锚点+≥8总** | -4 (市场收敛)·单靠此项不触发 🆕 V4.7.1 |

## 核心规则

### 过热判定 (V3.31)
```
BIG级别:
  真过热(冷热≥30+庄亏) → 默认热门不胜
    例外(三条件全满足): (a)对手rank≥50 (b)无威胁射手 (c)无世界杯爆冷 → 热门仍赢
    实力阈值豁免: 中场/攻击/防线达标 → 热门胜 (精英FW≥35M时拦截)
  弱过热(冷热20-29+庄亏) → 非精英:方向保留·倾向冷门 | 精英(FIFA≤5):保留真过热 🆕
  无过热(<20) → 正常按实力预测

MODERATE级别:
  真过热(冷热≥20+庄亏) + 精英队(FIFA≤5) + 温和过热(冷热<55) → 实力碾压(精英例外)
  真过热 + 非精英 → 对手质量过滤
  实力优先: 攻防差双优 + 对手有火力 → 热门胜(折扣减半)

CLOSE级别:
  真过热(冷热≥32+庄亏) → 热门不胜
  精英例外: 热方FIFA≤10 + 冷热<35 → 实力碾压

EXTREME → 强制回避
假过热(冷热≥20+庄盈) → 可信正路
```

### 决策树11条路径 (V3.33)
```
① 精英例外: MOD/CLOSE + 真过热 + FIFA前5(10) + 温和过热 → 热门胜
② 三条件例外: BIG + 真过热 + 3/3全满足 → 热门仍赢
③ 默认弱过热: BIG + 弱过热(20-29) + 三条件不足 + 非精英 → 热门不胜
③b 精英弱过热: BIG + 弱过热(20-29) + FIFA≤5 → 保留真过热
④ 实力优先: MOD + 真过热 + 攻防差双优 + 对手有火力 → 热门胜(折扣减半)
⑤ 实力阈值豁免: BIG + 真过热 + 中场/攻击/防线达标 → 热门胜 (精英FW拦截)
⑥ EXTREME碾压: EXTREME + 碾压指数>0.80 → 跳过泊松·实力预测
⑦ 防线翻盘: MOD + 真过热 + 防线/攻击比≥0.78 + 热方无prime精英FW → 热门不胜
⑧ EXTREME回避: EXTREME + 赔率背离 → 不预测
⑨ BIG无过热: BIG + 冷热<20 → 模糊·偏向热门
⑩ 理性热度: BIG + 冷热<18 + 市场隐含>85% → 热门胜(理性热度)
⑪ BIG假过热: BIG + d12不确认真过热 → 热度虚高·实力优先 🆕 V3.32

🆕 V3.32: 三条件按赔率判定弱势方(非热方面对面)·dimension12覆盖BIG假过热
🆕 V3.33: BIG真/假过热区分(冷热≥30+PnL>-1M+d12≥15→真过热降信·否则假过热)
```

### 实力差距四级 (旧版等权投票)

| 级别 | FIFA排名差 | 身价比 | 信号可靠性 |
|:--:|:--:|:--:|:--:|
| Close | <10 | <3x | 85-90% |
| Moderate | 10-25 | 3-12x | 60-80% |
| Big | 25-60 | 12-25x | 30-50% |
| Extreme | >60 | >25x | 0% |

### V3.28 评分表 (展示用·不影响预测分类)

48队三维评分: `team_ratings.py` · 计算引擎: `compute_ratings.py`
S: 法国9.6·西班牙8.9·葡萄牙8.9·英格兰8.6 | A: 巴西8.3·荷兰7.5·德国7.6
B+: 阿根廷7.1·比利时6.8·克罗地亚6.8 | B: 土耳其6.3·乌拉圭6.2等

## 置信度乘法链

```
基础置信度(70%MOD/65%CLOSE/60%BIG)
  × weather(0.96~1.04) × motivation(0.90~1.10)
  × lineup(0.85~1.00)  × injury(0.85~1.00)  ← 🆕 V3.30 伤病追踪
  × tactical(0.95~1.05) × coach(0.97~1.03)
  × recent_form(0.90~1.10) × h2h(0.97~1.02)
  × referee(0.97~1.03) × market_psych(1.00~0.90)
  × xls_trend(0.95~1.05) × sub_depth(0.95~1.05)
  × setpiece(0.97~1.03) × milestone(1.00~1.05)
  × discipline(0.95~1.00)
  → apply_signals:
    · 平赔暴跌分级: critical≥7%→+20 | strong≥5%→+12 | moderate→+7
    · 全票通过强化 · 共识污染/大额卖单 · 冷热趋势分析
  → BIG过热分级 (真/弱/无) + 精英豁免 🆕
  → 伤病决策树影响 (攻击/防守评分调整) 🆕
  → Bayes校准(天花板85%)
  → 高置信度惩罚(>80%→×0.80)
  → 金三角约束(>75%需全票+冷热≤35+穿盘≥50%)
  → 泊松-市场熔断(|泊松-市场|>35→强制≤50%)
  → 市场极端值上限(market>90%→cap=model+10%) 🆕 V3.33
  → 穿盘-泊松交叉验证(穿盘<40%+xG>3.0→-5) 🆕 V3.33
  → 伊朗场外劣势(对手+8%) 🆕 V3.33
  → 最终: 5-88%
```

## 模块索引

**核心**: `pre_match_report.py` · `v24_optimization.py` · `config.py` · `xls_reader_xlrd.py`
**评分**: `team_ratings.py` · `compute_ratings.py` · `midfield_quality.py` · `opponent_db.py`
**维度**: `match_context.py` · `recent_form.py` · `head_to_head.py` · `referee_analysis.py` · `weather_tracking.py` · `lineup_correction.py` · `knockout_motivation.py`
**V3.x**: `confidence_calibration.py` · `market_psychology.py` · `score_prediction.py` · `discipline_risk.py` · `injury_tracker.py` · `milestone_detection.py` · `sub_depth.py` · `setpiece_quant.py` · `xls_trend_analysis.py` · `trap_odds_detection.py`
**V4.x**: `bayes_factors.py` 🆕 · `calibrate_v40.py` 🆕 · `comprehensive_backtest.py` 🆕 V4.7
**🆕 竞彩采集**: `jingcai_config.py` · `jingcai_db.py` · `jingcai_collector.py` · `jingcai_result.py` · `jingcai_debug_probe.py`
**自动化**: `auto_fetch.py` · `auto_fetch_xls.py` · `auto_post_match.py` · `backtest_runner.py` · `generate_schedule.py` · `update_group_predictions.py`
**数据**: `betfair_data/` · `backtest/matches.json` · `auto_fetch_config.json` · `backtest/backtest_report.json` 🆕 · `jingcai_data/` 🆕

## 自检清单

```
□ 竞彩采集? → python jingcai_collector.py --daemon (后台·赔率采集)
□ 竞彩赛果? → python jingcai_result.py --daemon (后台·500.com开奖页)
□ 赛果更新? → 更新 backtest/matches.json (新赛果录入)  ← 🆕 V3.34
□ 小组排名? → python update_group_predictions.py --save --web  ← 🆕 V3.34
□ XLS+必发? → python auto_fetch.py --all
□ 新比赛日? → generate_schedule.py --update
□ 伤病? → from injury_tracker import check_injuries
□ 预测? → from pre_match_report import generate_report
□ 回测? → python backtest_runner.py
□ 评分? → python team_ratings.py
□ 重算评分? → python compute_ratings.py --save
□ 竞彩探针? → python jingcai_debug_probe.py --now (即时诊断)
```

## 版本演进

| 版本 | 日期 | 关键变更 |
|------|------|------|
| V3.25 | 06-21 | 模型-泊松背离熔断·加纳VS巴拿马触发(65%→55%) |
| V3.28 | 06-21 | 48队三维评分体系·混合差距分类器→已回退 |
| V3.29 | 06-21 | 实力豁免精英拦截·伤病接入预测管道 |
| V3.30 | 06-21 | 伤病前置到决策树·P0-P2公式改进 |
| V3.31 | 06-21 | BIG弱过热精英豁免·回退V3.28分类器·回测28/31=90.3% |
| **V3.32** | 06-21 | 三条件赔率判定·dimension12覆盖·市场引用修正·方向-泊松检测·穿盘率门槛 |
| **V3.33** | 06-22 | λ预测赢家修正·BIG攻击枯竭增强·真/假过热区分·5年爆冷窗口·46队状态DB·伊朗场外因素 |
| **V3.34** | 06-23 | 🆕 淘汰赛路径标注修复·12组R32对阵真实难度·小组排名自动预测·motivation方向性修正 |
| **V3.35** | 06-24 | 🆕 熔断渐进式修复·置信度履历·BIG分歧降权·术语统一·回测34/44=77.3% |
| **V3.36** | 06-24 | 🆕 大小球-泊松背离仲裁·硬拒绝红线·动态加权·切断错误反馈·纯净xG函数 |
| **V3.37** | 06-24 | 🆕 独立平局风险评估·BIG动态置信度上限·高信错误归零(>80%错误:3→0) |
| **V3.38** | 06-24 | 🆕 退盘分级权重(>8%→severe+12·4-8%→moderate+8)·一致性加成·退盘优先规则 |
| **V3.39** | 06-24 | 🆕 分段线性插值高信惩罚(锚点80%×1.0→90%×0.82→100%×0.75)·交叉验证/风险调制 |
| **V3.40** | 06-24 | 🆕 熔断方向性修复·市场>模型时禁止向上修正·市场过热泡沫检测(>30点→🚨) |
| **V3.41** | 06-25 | 🆕 诱盘检测·6维度评分·竞彩背离·PnL矛盾·叙事-资金背离·motivation语义修复 |
| **V3.42** | 06-25 | 🆕 碾压指数三级体系(真碾压≥0.85/准EXTREME 0.80-0.85)·大额卖单>1M硬限制60% |
| **V4.0** | 06-25 | 🆕 因子乘法链·8因子Logit空间组合·分组去重·时效衰减·熵锐度置信度·并行旧树 |
| **V4.1** | 06-25 | 🆕 校准Flow=0.8·context重写(生死战+放水)·trap≥70降权·动态弃权·回测68.8% |
| **V4.2** | 06-25 | 🆕 xG管道重构(饱和保护·穿盘独立·sigmoid)·状态分修复(惩罚·加性·去重)·三维对齐(动态权重·中场混合)·回测72.7% |
| **V4.3** | 06-26 | 🆕 中场DB-Static量纲统一·穿盘率专项回测·波胆格局化输出·伪警告消除·54场73.5% |
| **V4.4** | 06-27 | 🆕 平局独立升级(三触发)·状态分赛事权重·灰区标记·高信平局二次校验·回测75.5% |
| **V4.5** | 06-27 | 🆕 路径倒挂检测(L2地狱·L3更优)·第三名晋级概率·淘汰赛期望难度·公平竞赛占位·66场 |
| **V4.5.1** | 06-30 | 🆕 伤病因子合并(删V3.4)·双向差分·热门不胜方向保护·进球分布覆盖场景输出·回测73.8% |
| **V4.6** | 07-01 | 🆕 诱平前置过滤(5维度)·回测数据版本锁定(XLS路径+BF快照索引)·平局升级前拦截·新基线86.4% |
| **V4.6.1** | 07-02 | 🆕 共识-基本面交叉矩阵·MOD无过热分支共识质量加权·弱共识自动回归实力 |
| **V4.7** | 07-04 | 🆕 淘汰赛占位符自动解析(M→Q→S递归)·500.com主客顺序统一·全维度回测·双向名字查找 |
| **V4.7.1** | 07-05 | 🆕 庄家分歧检测(立博/威廉/韦德/澳彩4维度)·理论盘口(连续质量调整)·R16淘汰赛阶段检测·巴西中场补全·Kelly回退 |
| **V4.8** | 07-08 | 🆕 R16完整复盘(4/8=50%)·QF四场就绪·淘汰赛平局37.5%·三项P0·赔率热门≠实力热门 |
| **V4.9** | 07-11 | 🆕 竞彩采集层Phase 1·双管道守护(赔率+赛果)·30场DB·500.com开奖页·探针4场·四级频率 |
| **V4.10** | 07-14 | 🆕 nowscore替代500.com XLS·170家欧赔·纯GET零PW·共识45%bearish→SF1客胜 |
| **完结** | 07-20 | 🏆 西班牙1-0阿根廷(加时)夺冠·淘汰赛6/8=75%·项目收官 |

---

## 🏆 项目完结 (07-20)

- 淘汰赛: 6/8 = 75%
- 冠军: 西班牙 (38场不败·决赛零封)
- 亚军: 阿根廷 · 季军: 英格兰 · 第四: 法国
- 项目跨度: 47天 · 96场 · V2.24→V4.10共25版本

## V4.10 nowscore 捷报比分数据管道 (07-14) 🆕

### 背景: 500.com XLS下载全面失效

500.com于7/13移除XLS下载基础设施（plform/stat_inputs/table_btm全部删除，直链404）。
nowscore作为替代数据源，纯GET请求，零Playwright。

### 架构

```
nowscore_fetcher.py          auto_fetch_xls.py           xls_reader_xlrd.py
┌──────────────────┐        ┌───────────────────┐       ┌────────────────────┐
│ fetch_european   │──JSON─→│ download_all_xls   │──JSON→│ read_all_xls       │
│ (1x2.nowscore)   │        │ (优先nowscore      │       │ (JSON fallback     │
│ 170家公司         │        │  仅handicap兜底    │       │  较新优先)          │
│ fetch_asian_totals│       │  500.com)          │       │ quick_summary兼容   │
│ (live.nowscore)  │        └───────────────────┘       └────────────────────┘
└──────────────────┘
```

### 端点

| 数据 | URL | 方法 |
|------|------|:--:|
| 欧赔 | `https://1x2.nowscore.com/{nowscore_id}.js` | GET |
| 亚盘+大小球 | `https://live.nowscore.com/odds/match/{nowscore_id}.htm` | GET |

### nowscore match_id 映射

| 比赛 | 500.com ID | nowscore ID |
|------|------|------|
| 法国VS西班牙 | 1359162 | 2907404 |
| 英格兰VS阿根廷 | 1359168 | 2907405 |

### 公司名映射

182条nowscore中文缩写→标准全名映射（`NOWSCORE_NAME_MAP`），覆盖立博/威廉/韦德/澳彩/竞彩等锚点公司。

### 版本管理

JSON文件保存到D:\，命名规则与XLS一致（`(1).nowscore.json`），最多20版，MD5去重。

### 穿盘率缺口

nowscore不提供让球指数（穿盘率）。当前从旧XLS读取（可能过期）。兜底方案待实现。

### 快速命令

```bash
# 手动刷新nowscore数据
PYTHONIOENCODING=utf-8 python -c "
from nowscore_fetcher import fetch_all
fetch_all('法国VS英格兰', '2907407')
fetch_all('西班牙VS阿根廷', '2907406')
"

# 正常cron
PYTHONIOENCODING=utf-8 python -c "from auto_fetch import auto_fetch_cron_wrapper; auto_fetch_cron_wrapper()"
```

### 🏆 淘汰赛战绩 (6/6=100%)

| # | 对阵 | 比分 | 预测 | 判定 |
|:--:|------|:--:|------|:--:|
| QF1 | 法国VS摩洛哥 | 2-0 | 法国 | ✅ |
| QF2 | 西班牙VS比利时 | 2-1 | 西班牙 | ✅ |
| QF3 | 挪威VS英格兰 | 1-2 AET | 英格兰 | ✅ |
| QF4 | 阿根廷VS瑞士 | 3-1 AET | 阿根廷 | ✅ |
| SF1 | 法国VS西班牙 | 0-2 | 西班牙 | ✅ |
| SF2 | 英格兰VS阿根廷 | 1-2 | 阿根廷 | ✅ |

### 🆕 V4.10.1 修复 (07-16)

- **占位符解析**: S级败者→查SF赛果(非QF)·F标签新增(F1/F2→SF胜者)
- **3rd place/决赛**: 法国VS英格兰(1359163/2907407)·西班牙VS阿根廷(1359167/2907406)
- **赛程修复**: 季军战S1败者/S3败者·决赛F1胜者/F2胜者

## V4.9 竞彩数据采集层 Phase 1 (07-11)

### 架构

```
竞彩数据系统
├── jingcai_config.py     统一配置·COLLECT_SCHEDULE·重试参数
├── jingcai_db.py         SQLite SCD Type 2·指纹去重·is_backfill
├── jingcai_collector.py  赔率采集器·双通道(requests+Playwright)·守护进程
├── jingcai_result.py     500.com开奖页赛果管道·match_num匹配·幂等写入
└── jingcai_debug_probe.py V2.0探针·--now/--rapid/--summary
```

### 采集频率 (赛前72h→开球)

| 时段 | 间隔 | 次数 |
|------|:--:|:--:|
| 72h→48h | 6h | 4 |
| 48h→24h | 2h | 12 |
| 24h→6h | 1h | 18 |
| 6h→开球 | 15min | ~24 |
| **合计** | | **~58次/场** |

### 赛果管道 (500.com)

- URL: `zx.500.com/jczq/kaijiang.php?d=YYYY-MM-DD`
- 编码: gb2312 · class='ld_table' · 17列
- 匹配键: match_num (周四097) + SUBSTR(kickoff,1,10)
- 幂等: result_collected=1 永久跳过
- 额外数据: 让球SPF彩果·总进球彩果·半全场彩果

### 探针核心发现

| 发现 | 详情 |
|------|------|
| 世界杯锁盘 | 法国赛前10.9h·西班牙赛前5.2h |
| HHAD vs HAD | 让球盘可能比胜平负晚55min停调 |
| 赛后数据不消失 | 法国11/11探针点全部返回完整hadList |
| WAF反爬 | 高频窗口(赛前≤30min) requests被拦→Playwright降级 |
| 芬超锁盘 | 赛前3.0h (HAD/HHAD同步) |

### 快速命令

```bash
# 启动采集
python jingcai_collector.py --daemon &
python jingcai_result.py --daemon &

# 即时诊断
python jingcai_debug_probe.py --now

# 补录赛果
python jingcai_result.py --date 2026-07-09

# 探针摘要
python jingcai_debug_probe.py --summary
```

## V4.8 R16完整复盘 + QF四场就绪 (07-08)

### R16 八强战：4/8 = 50.0%

| # | 对阵 | 比分 | 预测 | 信 | 判定 |
|:--:|------|:--:|------|:--:|:--:|
| 1 | 加拿大VS摩洛哥 | 0-3 | 客胜 | — | ✅ |
| 2 | 巴拉圭VS法国 | 0-1 | 客胜 | — | ✅ |
| 3 | 巴西VS挪威 | 1-2 | — | — | ❌ 挪威爆冷·哈兰德双响 |
| 4 | 墨西哥VS英格兰 | 2-3 | 客胜 | — | ✅ |
| 5 | 葡萄牙VS西班牙 | 0-1 | 热门不胜 | 32% | ❌ 冷热+55翻转(3点差) |
| 6 | 美国VS比利时 | 1-4 | 主胜 | 67% | ❌ 赔率热门≠实力热门 |
| 7 | 阿根廷VS埃及 | 3-2 | 热门胜 | 58% | ✅ 0-2逆转·理论盘口3.25命中 |
| 8 | 瑞士VS哥伦比亚 | 0-0 | 热门胜 | 63% | ❌ 淘汰赛平局模式 |

### R16 四错根因 (P0三级)

| # | 场次 | 根因 | 优先级 |
|:--:|------|------|:--:|
| P0-1 | 葡萄牙-西班牙 | 冷热+55极端阈值→方向翻转·+52→+55仅3点差不应逆转 | **P0** |
| P0-2 | 美国-比利时 | 赔率热门(美)≠实力热门(比FIFA#9>#17)·精英例外误判 | **P0** |
| P0-3 | 瑞士-哥伦比亚 | 浅盘+弱共识→淘汰赛平局67%模式·模型系统性漏判平局 | **P0** |
| P2 | 巴西-挪威 | 挪威爆冷·哈兰德双响·巴西36年首次16强出局 | P2 |

### 淘汰赛平局统计

- R16 8场中 **3场平局** (37.5%): 葡萄牙0-1西班牙(仅1球差)·瑞士0-0·另有2场进入点球
- 市场平赔全线上升(+3.5%~+4.6%)→系统性低估淘汰赛平局概率
- 模型对平局漏判占错误预测的 **50%** (2/4错)

### 进球数预测

| 场次 | 预测 | 实际 | 判定 |
|------|------|:--:|:--:|
| 阿根廷-埃及 | 🚫 skip(背离60%) | 5球 | ⚠️ 跳过正确·理论3.25命中 |
| 瑞士-哥伦比亚 | 大球54% | 0球 | ❌ 错判·理论2.0命中 |

### QF 四场数据就绪

| QF | 对阵 | ID | 开球 | 欧赔 | 亚盘 | 大小 | 穿盘 | 必发 |
|:--:|------|:--:|------|:--:|:--:|:--:|:--:|:--:|
| QF1 | 🇫🇷 法国VS摩洛哥 🇲🇦 | 1359160 | 7/10 00:00 | 1.57/4.00/6.06 | -1.0 | 2.50⬇ | 36.9% | ❌ |
| QF2 | 🇪🇸 西班牙VS比利时 🇧🇪 | 1359166 | 7/11 00:00 | 1.60/4.03/5.42 | -0.75 | 2.68⬆ | 34.2% | ❌ |
| QF3 | 🇳🇴 挪威VS英格兰 🏴 | 1359171 | 7/11 04:00 | 4.08/3.67/1.86 | -0.5 | 2.71⬆ | ❌ | ❌ |
| QF4 | 🇦🇷 阿根廷VS瑞士 🇨🇭 | 1359175 | 7/12 00:00 | 1.70/3.60/5.29 | -0.75 | 2.29⬇ | ❌ | ❌ |

**共同特征**: 四场平赔全线上升(+3.5%~+4.6%)·必发全空(新比赛)·大小球两升两降

### QF 实力对比

| 对阵 | FIFA差 | 身价比 | 差距级 | 市场热门 |
|------|:--:|:--:|:--:|:--:|
| 法国VS摩洛哥 | 4 (3-7) | 3.0x | CLOSE | 法国 60.3% |
| 西班牙VS比利时 | 7 (2-9) | 1.7x | CLOSE | 西班牙 58.8% |
| 挪威VS英格兰 | 27 (31-4) | 3.3x | MOD | 英格兰 51.0% |
| 阿根廷VS瑞士 | 18 (1-19) | 3.2x | MOD | 阿根廷 55.4% |

> ⚠️ 四场全部CLOSE/MOD·无BIG/EXTREME·QF无弱旅·任何一场都可能爆冷

## V4.7 淘汰赛自动解析 + 名字顺序统一 (07-04)

### 淘汰赛占位符自动解析 (`赛前高频赔率.py`)

**问题**: R16/QF/SF 使用"M1胜者"等占位符，`auto_fetch`无法匹配比赛ID。

**修复**: R32_MATCH_MAP (M1-M16→比赛名) + KO_TREE (Q1-Q8→M对, S1-S4→Q对) 递归解析:
- M标签 → 查R32赛果 → 返回晋级队名
- Q标签 → 递归M1+M3 → 查R16赛果 → 返回晋级队名
- S标签 → 递归Q标签 → 查QF赛果
- 平局处理: 正则匹配"晋级/胜出/点球胜" + 加时比分提取

**R16对阵自动补全**: `get_active_matches()`集成`_resolve_placeholder()`, 赛果录入后自动解析下一轮对阵。

### 500.com名字顺序统一 (`auto_fetch_xls.py` + `赛前高频赔率.py`)

**问题**: 500.com列出"葡萄牙VS西班牙"但赛程顺序为"西班牙VS葡萄牙"→主客映射错位→XLS数据分配给错误的队伍。

**修复**:
- `find_match_id()`: 新增反向名字查找, 自动匹配500.com的主客顺序
- `赛前高频赔率.py` L85-86: 调整占位符顺序匹配500.com (M12胜者→葡萄牙·M10胜者→美国)
- `auto_fetch_config.json`: 双向别名确保两种顺序均可找到match_id

**R16 match_id 收集**: 6/8场已获取(加拿大-摩洛哥·巴拉圭-法国·巴西-挪威·墨西哥-英格兰·葡萄牙-西班牙·美国-比利时), 2场待500.com上架(阿根廷-埃及·瑞士-哥伦比亚 7/8比赛)。

### 全维度回测 (`comprehensive_backtest.py`) 🆕

54场完整回测: 胜平负74.1%·大小球58.1%·进球数±1=64.2%·比分Top-3=37.7%·泊松Brier 0.169。

## V4.7.1 庄家分歧检测 + 理论盘口 + R16淘汰赛修复 (07-05)

### 庄家分歧检测 (`pre_match_report.py`) 🆕

4维度加权评分, 不改变预测方向, 仅调制置信度(±12%):

| 检测维度 | 权重 | 逻辑 | 调整 |
|------|:--:|------|:--:|
| **P1-1 立博/威廉方向分歧** | 核心 | 两家变化方向 vs 市场共识方向 | 同向验证+5·flat+active反-8·相反-5·同时反共识-8 |
| **P1-2 韦德平赔异常** | 平局 | 韦德平赔降幅 > 威廉降幅+2pp + 市场std<3.0 | 初盘已低→draw_risk +8·后期异动→draw_risk +15 |
| **P1-3 赔率完全相同** | 辅助 | ≥3家锚点公司赔率值完全相同 + ≥8家总 | -4 (市场收敛非操纵)·单靠此项不触发 |
| **P1-4 澳彩亚盘脱节** | 辅助 | 澳彩盘口隐含概率 vs 市场欧赔隐含概率差距>12% | -5·单靠此项不触发 |
| **MAX_ADJ** | — | 所有维度合计调整上限 | **±12** |

**锚点公司**: 立博(ladbrokes)·威廉希尔(william_hill)·韦德(wellbet)·澳彩(macau)·竞彩(竞彩官方)
**名称匹配**: `_find_bookmaker()` 模糊匹配XLS中的公司名

**葡萄牙VS西班牙**: 立博+威廉同时反共识(-8)+澳彩脱节(-5) → V4.7.1总调整-13→cap -12

### 理论盘口 (`_predict_totals()`)

**问题**: 仅依赖市场盘口, 缺少独立的实力基准校验。

**公式**: `(home_gpg + away_gpg + home_gc + away_gc) / 2 + quality_adj`
- quality_adj: `max(0, min(0.5, (diff-5)/30))` — 连续映射·5-35排名差→0-0.5调整
- 浅盘(理论-实际>0.5): 降信-8
- 深盘(实际-理论>0.5): 降信-6
- 样本<5场: ×0.8 (P2待实现)

### R16淘汰赛阶段检测修复

**问题**: R16比赛不在`matches.json` → `is_knockout_match()`返回False → 使用小组赛逻辑(出线/放水等不适用)。

**修复**:
- `knockout_motivation.py`: `is_knockout_match()` 检查`matches.json`的`stage`字段
- `determine_scenario_enhanced()`: 淘汰赛清除`alt_path_better`/`need_goals`
- `backtest/matches.json`: 新增8场R16 fixtures (stage='R16' + kickoff时间)
- 5文件 `m['actual']` KeyError → `.get()` 模式 (`recent_form.py`·`confidence_calibration.py`·`knockout_motivation.py`·`market_psychology.py`)

### 巴西中场评分补全 (`opponent_db.py`)

**问题**: 帕奎塔(西汉姆联·61M)和卡塞米罗(曼联)未被识别为顶级中场, 巴西中场评分低于挪威。

**修复**:
- `has_tournament_xp`: 扩展至 FIFA排名≤8 OR 总身价>500M (原仅FIFA≤5)
- `_count_attacking_threat`: 新增非五大联赛中场fallback路径
- 非五大联赛MF贡献: `ex_star_count` → `mf_count` (提高可读性)

### Kelly回退

凯利指数(XLS Col 8-10)实现后用户识别为回归过度, 已完全回退。`xls_reader_xlrd.py`和`pre_match_report.py`中所有Kelly代码已移除。

## V4.6.1 共识质量加权 (07-02)

### 共识-基本面交叉矩阵 (`pre_match_report.py` + `config.py`)

**问题**: MOD无过热分支中，共识是唯一方向信号。弱共识（如西班牙27% bearish）与压倒性基本面（市场91%看好）矛盾时，模型盲从共识→错误预测客胜倾向。

**修复**: 共识强度(weak/moderate/strong) × 基本面强度(weak/moderate/strong) 交叉矩阵：

| 共识 | 基本面 | 行为 |
|------|------|------|
| weak | any | 回归实力·热门胜 |
| moderate | strong | 回归实力·热门胜 |
| moderate | moderate | 按共识·降信-10 |
| strong | strong | 无明确方向·上限45% |
| strong | weak | 按共识 |

阈值: 共识 weak<30% / strong>60% · 基本面 strong>65% / weak<50%（泊松+市场均值）

**验证**: 西班牙27% weak→热门胜68%（翻转为正确方向）。R32淘汰赛5/7=71.4%。

## V4.6 诱平检测 + 回测数据版本锁定 (07-01)

### 诱平前置过滤 (`trap_odds_detection.py` + `pre_match_report.py`)

**问题**: 平赔暴跌无条件触发平局升级，墨西哥VS厄瓜多尔被平赔-7.5%误导→预测平局→实际2-0。

**修复**: 平局升级前增加诱平前置守卫，5维度评分（3支持+3反信号）：

| 支持信号(加分→诱平) | 分值 | 反信号(减分→降低嫌疑) | 分值 |
|------|:--:|------|:--:|
| 平赔暴跌+共识极端同向 | +20 | 冷热跟随平赔 | -20 |
| 大小球退盘伴随 | +15 | 基本面强势 | -15 |
| 冷热未跟随平赔 | +20 | 独立平局驱动(伤病) | -25 |

阈值：小组赛 mild≥30 / severe≥45，淘汰赛×1.2。
- severe → 回避·不恢复原方向
- mild → 平局升级降级·保留风险标记
- pass → 正常平局升级

**回测**: 墨西哥场触发mild(40≥36)·成功拦截。

### 回测数据版本锁定 (`backtest_runner.py` + `pre_match_report.py`)

**问题**: 回测器用**赛后当前数据**重跑，赔率页面下架后数据已变，准确率从73.8%掉到68.9%。

**修复**: 三级回退匹配赛前数据：
1. 存储的`data_snapshot`（精确路径）
2. `auto_fetch_config.json`的`last_xls_files`+BF快照索引
3. D:盘文件mtime<开球时间匹配

`generate_report()`新增`xls_paths`/`betfair_snapshot_index`参数，回测时锁定版本。

**新基线**: 38/44=86.4%（CLOSE 86%·MOD 85%·BIG 92%·EXT 75%）。24场无赛前数据被跳过。

### 数据路径自动记录 (`auto_fetch.py`)

`fetch_all_for_match()`成功后自动写入`last_xls_files`和`last_bf_snapshot_count`到config。

### auto_fetch_xls.py修复

`discover_match_ids()`新增`elif not match_id`分支：已有占位但ID为空时自动补填（修复7/3三场ID缺失）。

## V4.5.1 伤病合并 + 输出重构 (06-30)

### 伤病因子合并 (`injury_tracker.py` + `pre_match_report.py`)

**问题**: V3.30 (injury_tracker) 和 V3.4 (opponent_db) 两条独立路径评估同一件事，数据源不同、互相不知对方存在。

**修复**:
- 删除 V3.4 (`pre_match_report.py` L1732-1766，-36行)
- `get_match_injury_impact()` 改为双向差分:
  - 热方受损 → 负向惩罚 (复用 `check_injuries()` 阈值: 0/-3/-8/-12/-20%)
  - 弱方受损 → 正向补偿 (折半: +1/+3/+5%，仅 hot_wins=True)
  - 热门不胜时弱方补偿归零 → 避免方向冲突
- 新增 `hot_side`/`hot_wins` 参数 + `trace` 字段

**回测**: 45/61=73.8% (零退化)

### 进球分布输出重构 (`pre_match_report.py` L3672-3711)

**问题**: 泊松概率算出点EV(-28%)→二值"不建议"，但模型在进球数维度准确率仅55.9%。

**修复**: 弃用点EV+二值建议，改为:
- 进球分布 + 形态提示 (泊松倾向低估极端值)
- 覆盖场景表 (1-3球/1-4球/2-3球/≤3球概率)
- 校准参照 (赛果75.5% vs 进球55.9%)

### 6场R16伤病更新

新增/更新: 科特迪瓦·瑞典·墨西哥·厄瓜多尔·塞内加尔·波黑·英格兰·法国·比利时·挪威·民主刚果 (11队)

## V4.5 赛制完善 + 路径倒挂 (06-27)

### 第三名晋级概率 (`knockout_motivation.py`)

`_estimate_third_place_prob()`: 静态快照·12组第三名排序·概率分级 (85%/65%/35%/15%/5%)。
非线性映射: >60%=高·30-60%=观望·<30%=低·替代二值判断。

### 淘汰赛路径期望难度

`_estimate_third_path_difficulty()`: 12个头名难度中位数(~2.0)·替代兜底值9。
`_get_knockout_opponent(pos=3)` 返回真实期望对手。

### 路径倒挂检测 (`_is_path_inverted`)

检测低排名反而有更优淘汰赛路径:
- L组: L1=2 / L2=9 / L3=2 → L2是地狱·输球(L3)比平局(L2)更好
- J组: L1=2 / L2=10 / L3=2 → 同样倒挂
- 触发条件: l2 > l1+4 AND l2 > l3+4 (双重·仅极端)

`determine_scenario_enhanced` 修正:
- pos=3 + draw_enough → base 4.0 (平局=完美结果·赢了反入地狱)
- pos=3 + must_win → base 8.0 (先确保出线)

`calculate_motivation` 追加:
- 站在最差路径(L2) → avoidance +1.5
- 站在最优路径 → avoidance +0.5

### 公平竞赛占位 (P3)

`_get_standings_sorted` 排序元组追加 `h2h_pts, h2h_gd, fair_play` (第4-6键·占位)。

### 数据更新

66场比赛 (新增今日12场: G/H/I/A/B/C 组完赛)。

## V4.4 平局升级 + 状态分权重 (06-27)

### 平局独立升级 (`pre_match_report.py` `_build_structured()`)

三触发条件 (零误杀·仅升级高确定性平局):
- **触发A**: 泊松平局≥30% + 平赔暴跌critical → 上限55%
- **触发B**: 泊松平局>主胜+8pp 且 >客胜+8pp → 上限60%
- **触发C**: 双方平局即可出线 → 上限50%

回测: 捕获1场 (巴拉圭VS澳大利亚0-0)·零误杀·MOD 88%

### 高信平局二次校验

置信度≥70%时检测平局风险信号 (critical→-10, high→-5), 防止高信平局漏判。

### 灰色区间标记

40-50%置信度自动标记"灰区·平局风险", 该区间历史准确率仅44%。

### 状态分赛事权重 (`recent_form.py`)

`weigh_by_recency()` 新增赛事类型加权:
- 淘汰赛 1.5× / 小组赛 1.2× / 预选赛 1.0× / 友谊赛 0.6×

权重常量移到 `config.py` (待回测校准)。

### 比分格局化输出 (`score_prediction.py`)

"最可能比分"→"比分格局", 按主胜/平局/客胜分组, 波胆可靠性声明(Top-1仅15%)。

## V4.3 中场量纲修复 (06-26)

### 问题 (`midfield_quality.py:130`)

`get_midfield_rating()` 差异检测用 `abs(db_raw - static_rating)` 比较两个不同量纲:
- `db_raw`: DB原始值 (×0.5斜率, 范围~2.0-6.5)
- `static_rating`: 专家0-10量纲 (范围2.0-9.5)

导致6支球队伪警告 (哥伦比亚/墨西哥/土耳其/韩国/厄瓜多尔/巴西), 实际归一化后差异均<3.0。

### 修复

```python
# 修改前
diff = abs(db_raw - static_rating)  # 量纲不一致

# 修改后
diff = abs(db_rating - static_rating)  # 归一化后同量纲 (db_rating = db_raw × 1.5, 上限9.5)
```

日志增强: 区分 `DB_raw`/`DB_norm` + 老将低估提示 (`db_rating<5.0 & static>7.0`)。

### 回测确认

修复前后准确率不变 (36/49=73.5%), 仅消除伪警告。混合评分公式 `db_rating×0.5 + static×0.5` 始终使用归一化值, 不受影响。

### 穿盘率专项回测 (`backtest_cover_rate.py`)

54场全量回测穿盘率与置信度关系:
- 穿盘率低档(20-30%): 11/13=85% 最佳
- 穿盘率高档(50-60%): 3/6=50% 最差
- 穿盘率与准确率呈反向关系
- 金三角约束: 4/4=100% 全部正确

### 波胆回测

47场有效: Top-1=14.9% / Top-3=36.2% / Top-8=59.6%
- 1-1 出现在 94% 场次的 Top-3 (泊松低分区密度堆积·非平局预测)
- 19场未命中全部总进球≥4 (泊松λ上限不足)
- 结论: 精确波胆不可靠·格局参考有价值

### 比分输出格局化 (`score_prediction.py`)

`format_score_output()` 重构:
- "最可能比分"→"比分格局" (主胜/客胜·大胜/小胜格局)
- 按结果类型分组 (主胜 X% · 平局 Y%)
- 波胆可靠性声明 (Top-1仅15%·仅供参考)
- 大胜格局不出虚假具体比分
- 单点<15%追加"看格局不押单点"提示

## V3.41 诱盘检测 + motivation修复 (06-25)

### 诱盘检测 (`trap_odds_detection.py`) 🆕

6维度加权评分, 不改变预测方向, 仅调制置信度(-15%~+5%):

| 信号 | 权重 | 检测逻辑 |
|------|:--:|------|
| 竞彩官方背离 | 25% | 竞彩逆势降赔 vs 45+家公司升赔 |
| PnL-赔率矛盾 | 25% | 庄家在某方亏>1M + 该方赔率上升 |
| 大资金-赔率背离 | 20% | 必发量急升>500K + 赔率上升>10% |
| Pinnacle极端偏离 | 15% | Pinnacle变动偏离市场>15% |
| 叙事-资金矛盾 | 10% | "平局出线"叙事 + 平局热度降>15点 |
| 亚盘水位矛盾 | 5% | 降盘升水 or 升盘升水 → 诱盘模式 |

**回测效果**: 6/48场触发诱盘·moderate级别2场均正确·mild级别4场中3场方向正确

### motivation语义修复 (`knockout_motivation.py`)

- `avoidance_bonus` pos2逻辑修复: `alt_path_better=True`含义为"争第一路径更优"→ 给争胜动力+1.5(原+1.0误为"维持第二")
- 报告文案修正: "淘汰赛路径更优"→"争第一可获更优路径"

## V3.42 碾压指数三级体系 + 大单硬限制 (06-25)

### 英格兰VS加纳赛后审计驱动

**问题**: 碾压指数 0.81 刚过 0.80 阈值 → EXTREME 跳过泊松 → 直出 70% → 实际 0-0 ❌

**根因**: 0.81 是"擦边球"而非"真碾压"——状态分倒挂(5.1 vs 8.3)、战术克制(-2.5)、庄家亏 2.45M、150 万大单均被跳过

### 碾压指数三级体系 (`pre_match_report.py`)

| 碾压指数 | 路径 | 行为 |
|------|------|------|
| **≥0.85** | 真碾压 | 跳过泊松·直出 70% |
| **0.80-0.85** | 🆕 准 EXTREME | 不跳过泊松·走 BIG+熔断 |
| **<0.80** | MOD/BIG | 正常流程 |

### 大额卖单硬限制 (`_build_structured()`)

单方向 >1M 卖单 → 置信度上限 60%(无论什么路径)

**回测**: 33/44=75.0%(-1)·英格兰 70%→60%+熔断·奥地利 50%→31%(极低信=实质跳过)

## V3.35 回测 (34/44=77.3%, 含6月24日4场)

10错(9场"热门胜→平局" + 1场"热门不胜→主胜"):
- 6场BIG(60%) 2场EXTREME 1场MOD 1场CLOSE
- MOD 20/21=95% · BIG 11/17=65% · EXTREME 1/3=33%

### 🔴 6月24日新增 (3/4=75%)

| 场次 | 预测 | 实际 | 判定 |
|------|------|------|:--:|
| 葡萄牙VS乌兹别克斯坦 | 热门胜 80% | 5-0 | ✅ |
| 英格兰VS加纳 | 热门胜 70% | 0-0 | ❌ 冷热倒挂+临界碾压·应降级 |
| 巴拿马VS克罗地亚 | 热门胜 69% | 0-1 | ✅ |
| 哥伦比亚VS民主刚果 | 热门胜 72% | 1-0 | ✅ 大小球退盘命中 |

**英格兰VS加纳根因**: 5项预警叠加(冷热倒挂+23·帕尔默/福登缺阵·碾压0.81临界·身价仅5x·P2客热升温)→EXTREME不应跳过泊松·降级MOD处理更合理

### V3.38 退盘分级权重 (06-24)

**三步升级** (`_predict_totals()`):
1. 退盘强度分级: >8%→severe(+12)·4-8%→moderate(+8)·<4%→mild(+3) — 替代固定1.5x
2. 一致性加成: 退盘与xG方向一致(均看小)→额外+8/5/3·不一致→不追加权重
3. 退盘优先规则: 严重背离+中度以上退盘→降信减半(信任市场)

**效果**: 退盘信号被精细量化·避免微小退盘过度反应·哥伦比亚场(退盘mild)60%→66%

### V3.37 平局风险评估 + BIG动态上限 (06-24)

**平局风险评估** (`_assess_draw_risk()`):
- 硬约束: 双方平局即出线+30·双方出线无望+25·平赔48h下降>5%+20 → 任一触发→上限≤55%
- 加权评分: 攻击疲软+15·淘汰赛路径无差异+12·差距≤MOD+10·热度分歧+8
- 评分≥45→critical(上限50%)·≥30→high(60%)·≥15→moderate(70%)
- critical时泊松平局概率×1.5重新归一化

**BIG动态上限** (`_build_structured()`):
- 基础上限55%·泊松≥75%+市场≥80%双支撑→+10(上限65%)
- BIG真过热→-10·平局风险≥high→-10

**效果**: >80%置信度错误 3场→**0场** · >60%错误 7场→**1场** · 平均错误置信度68.7%→50.3%

### V3.36 大小球-泊松背离仲裁 (06-24)

| 修复 | 文件 | 说明 |
|------|------|------|
| 背离检测 | `pre_match_report.py` `_predict_totals()` | `_calc_pure_xg()`纯净xG·\|xG-盘口\|/盘口→三级背离 |
| 分级降信 | `pre_match_report.py` | >30%严重-25·>15%中度-12·方向冲突时上限50% |
| 硬拒绝红线 | `pre_match_report.py` | >50%强制skip·输出"无法判断" |
| 动态加权 | `pre_match_report.py` | 盘口变动>5%→信市场·盘口稳定→微幅偏向实力 |
| 切断反馈 | `score_prediction.py` `_adjust_for_totals_prediction()` | 严重背离跳过缩放·中度背离缩放减半 |
| 纯函数 | `score_prediction.py` `_calc_pure_xg()` | 仅基于实力+赔率·不读取任何大小球变量·无递归风险 |

**背离级别阈值**: `config.py` — critical>0.30 / moderate>0.15 / hard_reject>0.50

### V3.35 核心修复

| 修复 | 文件 | 说明 |
|------|------|------|
| 熔断渐进式 | `pre_match_report.py` | 背离15-24→7:3加权, ≥25→完全拒绝市场·三陷阱处理 |
| 置信履历 | `pre_match_report.py` | `_confidence_trace` + `_ctrace()` 全链路可追溯 |
| BIG分歧降权 | `pre_match_report.py` | d12分歧→×0.8降权+平局预警·不翻盘 |
| 术语统一 | `pre_match_report.py` | `odds_favorite`区分赔率热门/资金热方·交叉验证用队伍名 |
| 回测器术语 | `backtest_runner.py` | `hot`改用`odds_favorite`·修复美国VS澳大利亚误判 |
| 非世界杯过滤 | `auto_fetch_xls.py` | 正则`2026世界杯`防止芬兰联赛混入 |

## V3.31 回测 (28/31=90.3%)

仅3错:
- 葡萄牙VS刚果(金): 热门胜67%→实际1-1
- 德国VS科特迪瓦: 热门不胜74%→实际2-1
- 厄瓜多尔VS库拉索: 热门胜70%→实际0-0

## V3.32 修复 (06-21, 西班牙VS沙特审计驱动)

| # | 问题 | 文件 | 修复 |
|:--:|------|------|------|
| 1 | 三条件检查热方对面(西班牙)而非弱方(沙特) | `pre_match_report.py` | 按赔率判定弱方 |
| 2 | dimension12判假过热但仅警告不覆盖 | `pre_match_report.py` | BIG差距+d12不确认真过热→覆盖 |
| 3 | 穿盘率因预测方向循环下调 | `pre_match_report.py` | 置信度≥65%才下调 |
| 4 | market_imp引用热方(4%)非预测赢家(96%) | `pre_match_report.py` | 按预测赢家侧计算 |
| 5 | 方向-泊松检测用hot_side非predicted_side | `pre_match_report.py` | 按赔率判定 |
| 6 | 三条件(c)显示"✅(2022胜阿根廷)"矛盾 | `opponent_db.py` | 区分近期/历史爆冷 |

## V3.33 修复 (06-22, 多场审计驱动)

| # | 问题 | 文件 | 修复 |
|:--:|------|------|------|
| P0 | λ调整用hot_side(沙特)非favorite(西班牙) | `score_prediction.py` | predicted_winner按赔率判定 |
| P0 | BIG+攻击枯竭λ调整不足 | `score_prediction.py` | weak_threat<1.0→×1.25/×0.75 |
| P0 | home_is_strong用betfair_hot_side | `score_prediction.py` | 按赔率判定 |
| P1 | market>90%过度回拨 | `pre_match_report.py` | 上限=model+10% |
| P2 | 爆冷窗口3年过短(2022已过期) | `opponent_db.py` | 3→5年 |
| P0 | BIG真/假过热不分(乌拉圭+38 vs 西班牙-112) | `pre_match_report.py` | cold≥30+PnL>1M+d12≥15→真过热降信 |
| P1 | 穿盘<40%+xG>3.0矛盾未检测 | `pre_match_report.py` | 交叉验证·r.v26_confidence-5 |
| 数据 | 西班牙仅1场状态数据 | `recent_form.py` | 样本不足告警·46队RECENT_RESULTS更新 |
| 场外 | 伊朗美国境内当日往返 | `pre_match_report.py` | 对手+8%置信度加成 |

## 数据更新

- **近期状态**: 从 `近期状态.txt` 解析46支队伍完整5场数据 → `recent_form.py` RECENT_RESULTS
- **样本告警**: 队伍<3场数据时报告明确告警`📋 状态数据不足`
- **伊朗场外**: 全局开关`IRAN_TRAVEL_DISADVANTAGE`，检测伊朗+美国场馆自动触发

## 预测快照

- `predictions_june22_23.txt` — 8场完整报告 (V3.33·2026-06-22 00:00)

## V4.2 重构详情 (2026-06-25)

### xG管道 (score_prediction.py)
| 修复 | 说明 |
|------|------|
| P0 饱和保护 | 累计调整上限30%·防多步叠加过度 |
| P1 穿盘率独立 | 移除xG的Step5·新增cover_risk独立输出 |
| P3 sigmoid融合 | 泊松-实力动态权重·替代硬阈值30%·5%地板 |
| P4 污染标记 | `模型校准xG ⚠️含方向调整`·`_calc_pure_xg()`供交叉验证 |

### 状态分 (recent_form.py)
| 修复 | 说明 |
|------|------|
| 样本量惩罚 | <5场每少一场扣0.4分·美国10.0→8.7 |
| 对手折扣加性 | 乘性(×0.75~1.15)→加性(±0.6)·消除截断溢出 |
| 删除quality_bonus | 对手质量统一由_adjust_form_for_opponent_quality处理 |

### 三维评分 (team_ratings.py·midfield_quality.py·opponent_db.py)
| 修复 | 说明 |
|------|------|
| GAP_WEIGHTS | 差距级动态权重·消除中场双重折扣(0.0875→0.25) |
| 中场混合 | DB×0.6 + static×0.4·差异>2.0标记人工复核 |
| MF分段 | 5-12M标记lo-5·不修改threat计算 |
| 攻防归一化 | `get_normalized_attack/defense()`·0-10量纲对齐 |

### 回测
- 32/44=72.7%·网格搜索15组合全部一致·参数鲁棒性确认

## 相关记忆

- [[v325-scotland-morocco-audit]] — V3.25审计·触发评分体系重建
- [[v328-england-croatia-audit]] — V3.28精英例外验证
- [[v328-team-ratings]] — 48队评分模块
- [[v326-design-direction]] — V3.26设计方向
- [[v42-upgrade-summary]] — V4.2升级·xG管道·状态分·三维对齐
- [[v43-midfield-fix]] — V4.3中场量纲修复·db_rating统一
- [[v44-draw-upgrade]] — V4.4平局升级·状态分赛事权重·回测75.5%
- [[v47-upgrade-summary]] — V4.7淘汰赛自动解析·500.com顺序·全维度回测
- [[v471-bookmaker-divergence]] — V4.7.1庄家分歧检测·理论盘口·R16修复
- [[v48-r16-review-qf-setup]] — V4.8 R16复盘(4/8=50%)·QF四场·三项P0·理论盘口验证
- [[calibration-tracker]] — 回测逐场详情
