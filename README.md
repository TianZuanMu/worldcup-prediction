# 世界杯预测模型 V3.34

> 回测准确率 28/31 = 90.3% · 球员DB 1250人/48队 · 决策树11路径

## 快速开始

```bash
cd "C:/Users/A/PyCharmMiscProject"

# 1. 刷新比赛ID
PYTHONIOENCODING=utf-8 python -c "from auto_fetch_xls import discover_match_ids; discover_match_ids()"

# 2. 获取 XLS + 必发 + 赔率
PYTHONIOENCODING=utf-8 python auto_fetch.py --all

# 3. 一键赛前报告
PYTHONIOENCODING=utf-8 python -c "from pre_match_report import generate_report; print(generate_report('阿根廷VS奥地利'))"

# 4. 小组排名预测
PYTHONIOENCODING=utf-8 python update_group_predictions.py --save --web
```

## 核心模块

| 模块 | 文件 | 功能 |
|------|------|------|
| 赛前报告 | `pre_match_report.py` | 12维度 + 决策树11路径 |
| 数据获取 | `auto_fetch.py` | XLS + 必发 + 赔率一键获取 |
| 小组预测 | `update_group_predictions.py` | 🆕 12组排名自动预测 |
| 淘汰赛动力 | `knockout_motivation.py` | 🆕 基于真实R32对阵的战意分析 |
| 比分预测 | `score_prediction.py` | 泊松分布比分概率 |
| 回测 | `backtest_runner.py` | 历史准确率验证 |

## V3.34 新特性 (2026-06-23)

- 🔀 **淘汰赛路径标注修复**: 明确标注哪一方的淘汰赛路径更优及具体对手
- 📊 **小组排名预测**: 自动加载赛果 + 实力判定未赛场次 → 输出12组最终排名
- 🗺️ **R32对阵真实难度**: 基于FIFA官方bracket更新全部24个位置的对阵和难度评级
- ✅ **自检清单增强**: 赛果入库 + 小组排名刷新加入每日流程

## 数据文件

- 预测页面: [predictions_june23.html](predictions_june23.html)
- 小组排名: [group_predictions.html](group_predictions.html)
- 预测数据: [group_predictions.json](group_predictions.json)
- 模型文档: [CLAUDE.md](CLAUDE.md)
