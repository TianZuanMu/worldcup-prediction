# 2026世界杯预测模型 V4.8

> 多维度预测系统：决策树11路径 · 因子乘法链 · 12维度 · 泊松比分 · 庄家结构分析
>
> **回测：46/68 = 67.6%**（含淘汰赛）· 96场XLS+BF双全 · QF四场就绪
>
> 最后更新：2026-07-09

---

## 快速开始

```bash
cd "C:/Users/A/PyCharmMiscProject"

# 数据刷新
PYTHONIOENCODING=utf-8 python auto_fetch.py --cron

# 赛前预测
PYTHONIOENCODING=utf-8 python -c "
from pre_match_report import batch_report
print(batch_report(['西班牙VS比利时', '挪威VS英格兰']))
"

# 回测
PYTHONIOENCODING=utf-8 python backtest_runner.py

# 趋势分析
PYTHONIOENCODING=utf-8 python batch_trend_extract.py
PYTHONIOENCODING=utf-8 python trend_report_v2.py
```

---

## 项目结构

### 一、竞彩数据系统 🆕（3个文件）

| 文件 | 功能 |
|------|------|
| `jingcai_config.py` | 竞彩统一配置。三级联赛关键词分类（core/secondary/reference），动态采集频率（5/15/30min），最小样本量100，赔率列名映射（HAD/HHAD/TTG/HAFU），API端点 |
| `jingcai_db.py` | 竞彩SQLite数据库。SCD Type 2存储（赔率不变时零写入），指纹去重（5种玩法通用），`captured_at` 严格代表首次出现时间 |
| `jingcai_debug_probe.py` | 竞彩API探针。赛前→赛时→赛后多时间点探测数据存续行为。requests优先、Playwright降级。输出 `probe_summary.json` |

### 二、数据采集（7个文件）

| 文件 | 功能 |
|------|------|
| `auto_fetch.py` | 一键数据获取主控。`--all` 全量拉取，`--cron` 智能调度（V4.8: 统一1h强制刷新） |
| `auto_fetch_xls.py` | 500.com XLS下载。欧赔/亚盘/大小球/让球指数，`discover_match_ids()` 自动扫描新比赛ID，双向名字查找 |
| `auto_fetch_betfair.py` | 必发数据抓取。bfindex/500.com多源，冷热+盈亏解析，JSON快照存储 |
| `betfair_parser.py` | 必发数据解析。成交量和冷热指数 |
| `betfair_store.py` | 必发数据存储。JSON快照管理，增量追加 |
| `betfair_trend.py` | 必发趋势分析。跨版本冷热变化追踪 |
| `download_500_xls.py` | 500.com XLS早期下载脚本（已被 `auto_fetch_xls.py` 取代） |

### 三、预测核心（4个文件）

| 文件 | 功能 |
|------|------|
| `pre_match_report.py` | **赛前预测主引擎（~4500行）**。`generate_report()` 生成完整预测报告。V4.8集成：降盘豁免（P0-2a）、退盘分级（P0-1）、欧赔降级（P1-1）。12维度因子乘法链、11条决策树路径、BIG三条件、共识质量交叉矩阵、庄家分歧检测、诱盘/诱平检测 |
| `config.py` | V3.0全局配置。过热阈值、实力差距四级、置信度边界、V4.8降盘交叉矩阵（`ASIAN_DOWNGRADE_COVER`）、退盘分级（`TOTALS_DRAWDOWN_V48`）、欧赔降级（`EUROPEAN_ODDS_SIGNAL_V48`）、队伍名映射（`name_map`） |
| `v24_optimization.py` | V2.4优化模块。决策树路径优化、信号权重调整 |
| `score_prediction.py` | 泊松比分预测。`_calc_pure_xg()` 纯净xG（仅实力+赔率），进球分布、比分格局、覆盖场景 |

### 四、预测维度（18个文件）

| 文件 | 功能 |
|------|------|
| `match_context.py` | 比赛背景。小组归属判定、主客场、东道主识别 |
| `recent_form.py` | 近期状态。5场加权、赛事类型权重（淘汰赛1.5×）、样本量惩罚、对手质量折扣 |
| `head_to_head.py` | 历史交锋。对战记录、心理优势 |
| `referee_analysis.py` | 裁判分析。判罚风格、黄牌率 |
| `weather_tracking.py` | 天气追踪。温度/湿度/风速对比赛的影响因子 |
| `lineup_correction.py` | 阵容修正。首发名单、伤停影响 |
| `knockout_motivation.py` | 淘汰赛战意。出线形势、路径倒挂检测（L2地狱）、第三名晋级概率 |
| `market_psychology.py` | 市场心理学。大众投注心理、热度泡沫检测 |
| `confidence_calibration.py` | 置信度校准。信号叠加→校准管道 |
| `discipline_risk.py` | 纪律风险。红黄牌概率、停赛影响 |
| `injury_tracker.py` | 伤病追踪。双向差分（热方→负向惩罚、弱方→正向补偿）。QF四场7/9更新 |
| `milestone_detection.py` | 里程碑检测。百场/国家队进球纪录等动力加成 |
| `sub_depth.py` | 替补深度。首发/替补身价比、轮换风险评估 |
| `setpiece_quant.py` | 定位球量化。角球转化率、任意球威胁 |
| `xls_trend_analysis.py` | XLS趋势分析。穿盘率趋势、共识加速/减速、跳变检测 |
| `trap_odds_detection.py` | 诱盘检测。竞彩背离、PnL矛盾、Pinnacle偏离、叙事-资金背离 |
| `dimension12_books.py` | 庄家结构分析（Dimension12）。PnL、热指、趋势 |
| `dimension3_handicap.py` | 亚盘分析（Dimension3）。盘口深度、水位变化 |

### 五、球队评分与数据库（8个文件）

| 文件 | 功能 |
|------|------|
| `team_ratings.py` | 48队三维评分。攻击/中场/防守0-10评分，S/A/B+/B分级 |
| `compute_ratings.py` | 评分计算引擎。`--save` 持久化 |
| `midfield_quality.py` | 中场质量。DB-Static混合评分、五大联赛/非五大分类、攻防归一化 |
| `opponent_db.py` | 对手质量判定。BIG三条件、五大射手检测、世界杯爆冷史（5年窗口）、精英FW拦截 |
| `fifa_rank_db.py` | FIFA排名/身价查询。自动查最新排名和转会市场身价 |
| `team_profiles.py` | 球队档案。历史战绩、风格、核心球员 |
| `match_time_impact.py` | 比赛时间影响。时差、开球时间对表现的影响 |
| `p2_enhancements.py` | P2增强。多项次要因子 |

### 六、回测系统（10个文件）

| 文件 | 功能 |
|------|------|
| `backtest_runner.py` | 回测主控。三级数据匹配（快照→config→mtime），V4.8：淘汰赛豁免 + 版本号/BF兜底 + `--compare-to` 对比 |
| `comprehensive_backtest.py` | 全维度回测。胜平负+大小球+进球数+比分Top-3+泊松Brier |
| `backtest_all.py` | 批量回测。多场比赛一键跑 |
| `backtest_cover_rate.py` | 穿盘率专项回测。按穿盘率分档统计 |
| `backtest_totals.py` | 大小球回测。xG背离仲裁回测 |
| `backtest_db.py` | 回测数据库。结果持久化 |
| `backtest_stats.py` | 回测统计。准确率分档、错误归因 |
| `backtest_ghana_panama.py` | 加纳VS巴拿马专项回测 |
| `backtest_haiti_scotland.py` | 海地VS苏格兰专项回测 |
| `backtest_iraq_norway.py` | 伊拉克VS挪威专项回测 |
| `backtest_june21.py` | 6月21日专项回测 |

### 七、趋势分析（4个文件）

| 文件 | 功能 |
|------|------|
| `batch_trend_extract.py` | 96场XLS批量提取。欧赔/亚盘/大小球初盘→即时趋势，输出 `trend_analysis_raw.json` |
| `trend_report.py` | 趋势报告V1。欧赔/亚盘/大小球趋势描述性统计 |
| `trend_report_v2.py` | 趋势报告V2（统计验证版）。P0-1退盘分层（Wilson CI）、P0-2降盘穿盘率交叉矩阵、P1-1欧赔预测力三阈值、P1-2 xG背离交叉验证 |
| `xls_reader_xlrd.py` | XLS底层读取。`read_all_versions()` 跨版本读取，欧赔/亚盘/大小球/让球指数解析 |

### 八、辅助工具（15个文件）

| 文件 | 功能 |
|------|------|
| `auto_post_match.py` | 赛后自动复盘。赛果录入 `matches.json` |
| `generate_schedule.py` | 赛程生成器。从赔率CSV提取未来比赛→更新 `赛前高频赔率.py` |
| `update_group_predictions.py` | 小组排名预测。`--save --web` 更新积分榜 |
| `generate_june25_html.py` | 6月25日HTML预测报告生成 |
| `generate_panel.py` | 面板生成。多场比赛汇总面板 |
| `dashboard_generator.py` | 仪表盘生成。数据可视化 |
| `odds_report.py` | 赔率报告。多源赔率汇总 |
| `data_archiver.py` | 数据归档。旧文件管理 |
| `cleanup_snapshots.py` | 快照清理。过期BF快照删除 |
| `setup_scheduler.py` | 调度器设置。定时任务配置 |
| `calibrate_v40.py` | V4.0校准。因子权重网格搜索 |
| `bayes_factors.py` | 贝叶斯因子。乘法链BF计算 |
| `risk_score.py` | 风险评分。综合风险评估 |
| `knockout_adjuster.py` | 淘汰赛调整。赛制系数 |
| `update_opponent_db.py` | 对手DB更新 |

### 九、旧版/废弃（7个文件）

| 文件 | 说明 |
|------|------|
| `xls_analyzer.py` | 旧版XLS分析器 |
| `xls_analyzer_fixed.py` | 修复版XLS分析器 |
| `xls_analyzer_old.py` | 最旧版XLS分析器 |
| `import_recent_form.py` | 早期状态数据导入 |
| `parse_recent_form.py` | 早期状态解析 |
| `recent_results_new.py` | 新版近期战绩数据 |
| `recent_results_parsed.py` | 已解析近期战绩数据 |

### 十、中文名脚本（5个文件）

| 文件 | 功能 |
|------|------|
| `赛前高频赔率.py` | 赛程表 + 淘汰赛占位符解析。`MATCH_SCHEDULE`（55场完整赛程）、`R32_MATCH_MAP`（16场R32对阵）、`KO_TREE`（Q/S递归树）、`_resolve_placeholder()` |
| `必发.py` | 必发数据早期脚本 |
| `赔率变化.py` | 赔率变动早期脚本 |
| `赔率获取.py` | 赔率获取早期脚本 |
| `对冲.py` / `对冲防走水.py` | 对冲策略计算 |

---

## 数据目录

| 目录 | 内容 |
|------|------|
| `backtest/` | `matches.json`（100场比赛含赛果）、`backtest_report*.json`（回测报告） |
| `betfair_data/` | 99个必发JSON快照 |
| `jingcai_data/` | 🆕 竞彩数据库（`jingcai.db`）+ 探针结果（`probes/`） |
| `D:\` | 7353个XLS文件（500.com赔率数据，每场平均15.7个版本） |
| `auto_fetch_config.json` | 比赛ID映射 + XLS路径 + BF快照计数 |

---

## 版本演进

| 版本 | 日期 | 关键变更 |
|------|------|------|
| V3.31 | 06-21 | BIG弱过热精英豁免·回测28/31=90.3% |
| V3.33 | 06-22 | λ预测赢家修正·真/假过热区分·5年爆冷窗口·46队状态DB |
| V3.35 | 06-24 | 熔断渐进式修复·置信度履历·BIG分歧降权·回测34/44=77.3% |
| V3.36 | 06-24 | 大小球-泊松背离仲裁·硬拒绝红线·动态加权 |
| V3.38 | 06-24 | 退盘分级权重·一致性加成·退盘优先规则 |
| V3.41 | 06-25 | 诱盘检测·6维度评分·竞彩背离·PnL矛盾 |
| V3.42 | 06-25 | 碾压指数三级体系·大额卖单硬限制 |
| V4.0 | 06-25 | 因子乘法链·8因子Logit空间组合·并行旧树 |
| V4.1 | 06-25 | 校准Flow=0.8·context重写·trap≥70降权·动态弃权·回测68.8% |
| V4.2 | 06-25 | xG管道重构·状态分修复·三维对齐·回测72.7% |
| V4.4 | 06-27 | 平局独立升级·状态分赛事权重·灰区标记·回测75.5% |
| V4.6 | 07-01 | 诱平前置过滤·回测数据版本锁定·新基线86.4% |
| V4.6.1 | 07-02 | 共识-基本面交叉矩阵·MOD无过热共识质量加权·R32 5/7=71.4% |
| V4.7 | 07-04 | 淘汰赛占位符自动解析·500.com顺序统一·全维度回测 |
| V4.7.1 | 07-05 | 庄家分歧检测·理论盘口·R16淘汰赛阶段检测·巴西中场补全 |
| **V4.8** | **07-09** | **趋势分析驱动修复（降盘豁免+退盘分级+欧赔降级）·回测68场67.6%·竞彩数据系统启动** |
