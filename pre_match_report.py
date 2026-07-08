# -*- coding: utf-8 -*-
"""
赛前一键汇总报告 — 整合XLS+赔率趋势+必发+V2.6规则

输入: 比赛名 (如 "法国VS塞内加尔")
输出: 完整的赛前分析报告

用法:
  from pre_match_report import generate_report
  report = generate_report("法国VS塞内加尔", betfair_text=raw_betfair)
  print(report)
"""

import csv, json, os
from pathlib import Path
from datetime import datetime
from dataclasses import dataclass, field
from typing import Optional

# 复用现有模块
from v24_optimization import classify_strength_gap, GapLevel, get_host_discount
from xls_reader_xlrd import read_all_xls, quick_summary

# V2.6 新模块
from risk_score import unanimity_signal, draw_collapse_signal, detect_xls_betfair_divergence
from opponent_db import check_three_conditions, check_moderate_opponent, opponent_quality
from fifa_rank_db import get_gap_info, get_team_info

# V2.9 新模块 (6项缺失因素)
from match_context import get_venue_for_match, get_match as get_group_match, get_team_group, normalize_team_name
from match_time_impact import analyze_match_time, TimeImpact
from team_profiles import get_team_profile, analyze_tactical_matchup, analyze_coach, get_tactical_edge, analyze_venue_tactic_interaction, get_venue_tactic_adj
from knockout_motivation import get_match_motivation, MatchMotivation, refresh_standings
from weather_tracking import get_weather, analyze_weather_impact, WeatherData, WeatherImpact
from lineup_correction import get_match_lineup_impact, LineupImpact

# V2.10 新模块 (近期状态·历史恩怨·裁判)
from recent_form import analyze_recent_form, get_form_diff, RecentForm
from head_to_head import analyze_h2h_impact, get_h2h
from referee_analysis import analyze_referee_impact, get_referee
from config import CONF, get_overheat_threshold
from market_psychology import get_cold_streak_factor
from confidence_calibration import calibrate as calibrate_confidence
from xls_trend_analysis import analyze_xls_trend, trend_summary, XlsTrendResult
from score_prediction import predict_score_from_report, format_score_output, format_score_output_compact, ScorePrediction

# V3.0 新模块 (预导入·容错)
try:
    from milestone_detection import detect_milestones
except ImportError:
    detect_milestones = None
    import sys; print('⚠️ V3.3: milestone_detection 导入失败 → 超巨里程碑维度将跳过', file=sys.stderr)
try:
    from sub_depth import analyze_sub_depth
except ImportError:
    analyze_sub_depth = None
    import sys; print('⚠️ V3.3: sub_depth 导入失败 → 替补深度维度将跳过', file=sys.stderr)
try:
    from setpiece_quant import analyze_setpiece
except ImportError:
    analyze_setpiece = None
    import sys; print('⚠️ V3.3: setpiece_quant 导入失败 → 定位球维度将跳过', file=sys.stderr)
try:
    from team_profiles import analyze_venue_tactic_interaction
except ImportError:
    analyze_venue_tactic_interaction = None
    import sys; print('⚠️ V3.3: team_profiles.analyze_venue_tactic_interaction 导入失败 → 场地战术联动将跳过', file=sys.stderr)
try:
    from injury_tracker import get_match_injury_impact
except ImportError:
    get_match_injury_impact = None
    import sys; print('⚠️ V3.3: injury_tracker 导入失败 → 伤病维度将跳过', file=sys.stderr)

PROJECT_DIR = Path(r"C:\Users\A\PyCharmMiscProject")
# V3.4: 赔率趋势改为从XLS版本计算 (替代不可靠的API CSV)



# ═══ V4.7.1: 博彩公司分歧检测 · 名称模糊匹配 ═══
ANCHOR_BOOKMAKERS = {
    'ladbrokes': ['立博', 'ladbrokes', 'ladbrokes'],
    'william_hill': ['威廉', '威廉希尔', 'william', 'william hill'],
    'weide': ['韦德', '韦德国际', 'wellbet', 'wed'],
    'aocai': ['澳门', '澳彩', 'macau', '澳門'],
    'jingcai': ['竞彩', '竞*官*', '竞彩官方'],
}

def _find_bookmaker(bookmakers, key):
    """模糊匹配博彩公司名称"""
    patterns = ANCHOR_BOOKMAKERS.get(key, [])
    for b in bookmakers:
        name_lower = b['name'].lower().replace(' ', '')
        for p in patterns:
            if p.lower().replace(' ', '') in name_lower:
                return b
    return None


@dataclass
class PreMatchReport:
    match_name: str = ""
    generated_at: str = ""

    # 实力差距
    gap_level: str = ""
    fifa_rank_gap: int = 0
    squad_value_ratio: float = 0.0
    hot_team_fifa_rank: int = 0       # 🆕 V3.2: 热方FIFA排名
    _totals_prediction: dict = field(default_factory=dict)  # 🆕 V3.2: 大小球预测
    midfield_comparison: dict = field(default_factory=dict)  # 🆕 V3.2: 中场对比
    books_structure: dict = field(default_factory=dict)       # 🆕 V3.3: dimension12交叉验证
    # 🆕 V3.3: dimension12_books原始数据 (用于analyze_books_structure交叉验证)
    _bf_raw_odds: dict = field(default_factory=dict)
    _bf_raw_volumes: dict = field(default_factory=dict)
    _bf_raw_pnls: dict = field(default_factory=dict)
    gap_detail: str = ""

    # XLS数据
    xls_summary: str = ""
    xls_consensus_pct: float = 0.0
    xls_consensus_direction: str = ""   # 'bullish'/'bearish'/'neutral'
    xls_consensus_source: str = ""      # 'XLS_stats'/'API_trend'/'manual'
    xls_consensus_confidence: str = ""  # 'high'/'medium'/'low'
    xls_handicap: str = ""
    xls_totals: str = ""
    _totals_line: float = 2.5  # 🆕 大小球实际数值
    _totals_line_init: float = 2.5  # 🆕 V3.36: 初盘数值·用于背离动态加权
    _draw_risk: str = 'none'        # 🆕 V3.37: 平局风险评估
    _draw_risk_score: int = 0       # 🆕 V3.37: 平局风险评分
    xls_cover_rate: float = 0.0
    xls_cover_rate_raw: float = 0.0  # V2.14 原始XLS值
    xls_bookmakers: int = 0
    xls_trend: Optional[XlsTrendResult] = None  # V2.15 XLS跨版本趋势

    # 赔率趋势
    odds_home_chg: float = 0.0
    odds_draw_chg: float = 0.0
    odds_away_chg: float = 0.0
    odds_signals: list = field(default_factory=list)

    # 必发 (来自 betfair_parser)
    betfair_cold: float = 0.0
    betfair_hot_side: str = ""           # 资金热方 (必发成交量)
    betfair_is_real_hot: bool = False
    big_weak_overheat: bool = False      # 🆕 V3.3: BIG级别弱过热 (冷热20-29)
    odds_favorite: str = ""              # 🆕 V3.35: 赔率热门 (低赔方·实力强队·与资金热方不同概念)
    _late_surge: bool = False            # 🆕 V3.6: 冷热真实飙升(早期<25→晚期≥40)
    _late_surge_early: float = 0.0       # 早期平均冷热
    _late_surge_late: float = 0.0        # 晚期平均冷热
    _betfair_trend: str = ''             # 🆕 V3.6: 冷热趋势(surging/fading/rising/cooling/stable)
    betfair_trend: any = None            # 🆕 V4.5 P2: BetfairTrendResult 对象
    betfair_pollution: bool = False
    betfair_pollution_gap: float = 0.0
    betfair_big_sell: bool = False
    betfair_big_sell_count: int = 0         # 🆕 V3.5: 大额卖单笔数
    betfair_big_sell_volume: float = 0.0    # 🆕 V3.5: 大额卖单总金额

    # V2.6 新信号
    unanimity: dict = field(default_factory=dict)
    draw_collapse: dict = field(default_factory=dict)
    xls_bf_divergence: dict = field(default_factory=dict)
    three_conditions: dict = field(default_factory=dict)
    moderate_threat: dict = field(default_factory=dict)

    # V2.6规则匹配
    v26_rule: str = ""
    v26_prediction: str = ""
    v26_confidence: int = 0
    _confidence_trace: list = field(default_factory=list)  # 🆕 V3.35: 置信度计算履历
    v26_score_predictions: list = field(default_factory=list)
    v26_warnings: list = field(default_factory=list)
    score_prediction: Optional[ScorePrediction] = None  # 🆕 V3.3: 泊松比分概率

    # V3.0 结构化输出 (P0#3 + P3#16)
    structured: Optional[dict] = None

    # 信号矩阵
    signal_matrix: dict = field(default_factory=dict)

    # ── V2.9 新维度 ──
    # 场地与赛程
    venue: Optional[dict] = None
    team_group_home: str = ""
    team_group_away: str = ""
    matchday: int = 0

    # 比赛时间影响
    time_impact: Optional[TimeImpact] = None

    # 天气
    weather: Optional[WeatherData] = None
    weather_impact: Optional[WeatherImpact] = None

    # 出线形势
    match_motivation: Optional[MatchMotivation] = None

    # 首发阵容 (赛前60-90分钟窗口)
    lineup_impact: Optional[LineupImpact] = None

    # 战术 & 教练
    tactical_edge: float = 0.0
    coach_impact: float = 0.0
    style_clash_note: str = ""

    # ── V2.10 新维度 ──
    # 近期状态
    home_recent_form: Optional[dict] = None
    away_recent_form: Optional[dict] = None
    form_diff: dict = field(default_factory=dict)

    # 历史恩怨
    h2h_result: dict = field(default_factory=dict)

    # 裁判因素
    referee_result: dict = field(default_factory=dict)

    # 🆕 V2.11 市场心理周期
    market_psychology: dict = field(default_factory=dict)


def generate_report(match_name: str,
                    betfair_text: str = "",
                    xls_version: int = None,
                    xls_paths: dict = None,            # 🆕 V4.6: 精确XLS文件路径(优先于version)
                    betfair_snapshot_index: int = None, # 🆕 V4.6: 必发快照索引(回测用)
                    fifa_rank_home: Optional[int] = None,
                    fifa_rank_away: Optional[int] = None,
                    squad_value_home: Optional[float] = None,
                    squad_value_away: Optional[float] = None) -> PreMatchReport:
    """生成完整的赛前分析报告"""
    r = PreMatchReport(match_name=match_name)
    r.generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 0. 队名规范化 + 自动匹配auto_fetch配置的文件名
    home_cn_raw = match_name.split('VS')[0].strip()
    away_cn_raw = match_name.split('VS')[-1].strip() if 'VS' in match_name else ''
    home_cn = normalize_team_name(home_cn_raw)
    away_cn = normalize_team_name(away_cn_raw)
    match_name_normalized = f'{home_cn}VS{away_cn}'

    # 0b. 如果规范化名称与auto_fetch配置的文件名不一致, 优先使用配置名 (XLS/必发文件以此命名)
    try:
        import json as _json
        _cfg = _json.load(open(PROJECT_DIR / 'auto_fetch_config.json', 'r', encoding='utf-8'))
        for _cfg_name in _cfg.get('matches', {}):
            _cfg_home = normalize_team_name(_cfg_name.split('VS')[0].strip())
            _cfg_away = normalize_team_name(_cfg_name.split('VS')[-1].strip())
            if _cfg_home == home_cn and _cfg_away == away_cn and _cfg_name != match_name_normalized:
                match_name_normalized = _cfg_name  # 使用实际文件名 (如 沙特VS乌拉圭)
                break
    except Exception:
        pass  # auto_fetch_config.json 不存在或格式错误, 使用规范化名称

    # 1. XLS数据 (V3.0: 支持指定历史版本) — 使用规范化名称
    # 🆕 V4.6: xls_paths优先于xls_version
    _load_xls(r, match_name_normalized, xls_version=xls_version, xls_paths=xls_paths)

    # 1b. 🆕 V2.15 XLS跨版本历史趋势
    r.xls_trend = analyze_xls_trend(match_name_normalized)

    # 2. 赔率趋势
    _load_odds_trend(r, match_name_normalized)

    # 3. 必发解析 — 使用规范化名称
    # 🆕 V4.6: betfair_snapshot_index用于回测时截断快照
    _load_betfair(r, betfair_text, match_name_normalized,
                  snapshot_index=betfair_snapshot_index)

    # 4. 实力差距 (自动从DB填充·使用规范化队名)
    wc_apps_home = 0
    wc_apps_away = 0
    if not fifa_rank_home:
        info = get_team_info(home_cn)
        fifa_rank_home = info['rank']
        squad_value_home = info['value_m']
        wc_apps_home = info.get('wc_apps', 0)
    if not fifa_rank_away:
        info = get_team_info(away_cn)
        fifa_rank_away = info['rank']
        squad_value_away = info['value_m']
        wc_apps_away = info.get('wc_apps', 0)

    if fifa_rank_home and fifa_rank_away:
        gap = classify_strength_gap(
            fifa_rank_home=fifa_rank_home,
            fifa_rank_away=fifa_rank_away,
            squad_value_home=squad_value_home,
            squad_value_away=squad_value_away,
            wc_appearances_home=wc_apps_home,
            wc_appearances_away=wc_apps_away,
        )
        r.gap_level = gap.level.value
        r.fifa_rank_gap = gap.fifa_rank_gap
        r.squad_value_ratio = gap.squad_value_ratio
        r.gap_detail = str(gap.level)
        # 🆕 V3.35: 赔率热门 (从实际赔率判定·与资金热方区分) — 必须先于V3.2
        try:
            ho = float(getattr(r, '_home_odds', 0) or 0)
            ao = float(getattr(r, '_away_odds', 0) or 0)
            if ho > 0 and ao > 0:
                r.odds_favorite = 'home' if ho < ao else 'away'
        except Exception:
            r.odds_favorite = r.betfair_hot_side  # 回退
        # 🆕 V3.2: 记录热方FIFA排名 (精英队过热例外)
        # V4.7.1修复: 使用odds_favorite而非betfair_hot_side, 避免显示错位
        if r.odds_favorite == 'home':
            r.hot_team_fifa_rank = fifa_rank_home
        elif r.odds_favorite == 'away':
            r.hot_team_fifa_rank = fifa_rank_away
        else:
            r.hot_team_fifa_rank = fifa_rank_home if r.betfair_hot_side == 'home' else fifa_rank_away

    # 4b. 🆕 V2.9 场地与赛程上下文
    try:
        r.venue = get_venue_for_match(match_name=match_name)
        gm = get_group_match(match_name=match_name)
        if gm:
            r.matchday = gm.matchday
            r.team_group_home = get_team_group(home_cn) or ''
            r.team_group_away = get_team_group(away_cn) or ''
    except Exception:
        pass

    # 4c. 🆕 V2.9 比赛时间影响
    try:
        r.time_impact = analyze_match_time(match_name, matchday=getattr(r, 'matchday', 1))
    except Exception:
        pass

    # 4d. 🆕 V2.9 天气追踪
    try:
        r.weather = get_weather(match_name)
        if r.weather:
            r.weather_impact = analyze_weather_impact(r.weather, home_cn, away_cn)
    except Exception:
        pass

    # 4e. 🆕 V2.9 战术与教练
    try:
        r.tactical_edge = get_tactical_edge(home_cn, away_cn)
        coach = analyze_coach(home_cn, away_cn)
        r.coach_impact = coach.get('impact', 0)
        matchup = analyze_tactical_matchup(home_cn, away_cn)
        r.style_clash_note = matchup.get('note', '')

        # 🆕 V3.0 P2#12: 场地-战术联动
        if analyze_venue_tactic_interaction and r.venue:
            try:
                hp = get_team_profile(home_cn)
                ap = get_team_profile(away_cn)
                vti = analyze_venue_tactic_interaction(r.venue, hp, ap)
                if vti.get('confidence_adj', 0) != 0:
                    r.tactical_edge += vti.get('confidence_adj', 0) * 0.5
                    for fct in vti.get('factors', [])[:2]:
                        r.v26_warnings.append(f'🏟️ {fct}')
            except Exception:
                pass
    except Exception:
        pass

    # 4f. 🆕 V2.13 出线形势 (自动加载实际赛果)
    try:
        refresh_standings()  # V2.13: 每次预测前刷新积分表
        r.match_motivation = get_match_motivation(match_name)
    except Exception:
        pass

    # 4g. 🆕 V2.9 首发阵容 (仅在窗口内激活)
    try:
        r.lineup_impact = get_match_lineup_impact(match_name)
    except Exception:
        pass

    # 4g2. 🆕 V3.30→V4.5.1: 伤病数据采集 (adj在乘法链中动态计算·方向保护)
    try:
        from injury_tracker import get_match_injury_impact as _gmii, check_injuries as _ci
        r._injury_impact = _gmii(home_cn, away_cn, r.betfair_hot_side, hot_wins=True)
        r._injury_home = _ci(home_cn)
        r._injury_away = _ci(away_cn)
        hi = r._injury_impact
        if hi['home']['loss'] > 0 or hi['away']['loss'] > 0:
            r.v26_warnings.append(
                '🏥 伤病: %s(%s) vs %s(%s)' % (
                    home_cn, hi['home']['overall'],
                    away_cn, hi['away']['overall']
                )
            )
    except Exception:
        r._injury_impact = None; r._injury_home = None; r._injury_away = None

    # 4h. 🆕 V2.10 近期状态
    try:
        r.home_recent_form = analyze_recent_form(home_cn).__dict__ if analyze_recent_form(home_cn) else None
        r.away_recent_form = analyze_recent_form(away_cn).__dict__ if analyze_recent_form(away_cn) else None
        r.form_diff = get_form_diff(home_cn, away_cn)
        # 🆕 V3.32: 样本不足告警 — 提示人工补充数据
        for side, rf in [('主', r.home_recent_form), ('客', r.away_recent_form)]:
            if rf and len(rf.get('matches', [])) < 3:
                team_name = rf.get('team', side)
                r.v26_warnings.append(
                    f'📋 状态数据不足: {team_name}仅{len(rf["matches"])}场近期数据·'
                    f'状态分{rf.get("form_score",5):.1f}不可靠·建议手动补充{team_name}赛前友谊赛/预选赛')
    except Exception:
        pass

    # 4i. 🆕 V2.10 历史恩怨
    try:
        r.h2h_result = analyze_h2h_impact(home_cn, away_cn)
    except Exception:
        pass

    # 4j. 🆕 V2.10 裁判因素
    try:
        r.referee_result = analyze_referee_impact(match_name, home_cn, away_cn)
    except Exception:
        pass

    # 5. XLS-必发背离检测
    if betfair_text and r.xls_consensus_direction:
        try:
            from betfair_parser import parse_betfair_text
            bf = parse_betfair_text(betfair_text, match_name)
            home_odds = r._home_odds if hasattr(r, '_home_odds') else 1.5
            # 判断强队交易比例
            if home_odds <= 1.60:
                strong_trade = bf.home_trade_ratio
            else:
                strong_trade = bf.away_trade_ratio
            r.xls_bf_divergence = detect_xls_betfair_divergence(
                r.xls_consensus_direction, strong_trade,
                bf.hot_index, home_odds
            )
        except Exception:
            pass

    # 🆕 V2.8: XLS加载失败时，从赔率趋势构造替代共识信号
    if r.xls_consensus_source == 'fallback' and r.odds_home_chg != 0:
        # 用赔率趋势方向替代XLS共识
        if r.odds_home_chg > 3:
            r.xls_consensus_direction = 'bearish'
            r.xls_consensus_pct = min(r.odds_home_chg * 5, 80)
        elif r.odds_home_chg < -3:
            r.xls_consensus_direction = 'bullish'
            r.xls_consensus_pct = max(r.odds_home_chg * 5, -80)
        elif r.odds_away_chg > 3:
            r.xls_consensus_direction = 'bearish'
            r.xls_consensus_pct = min(r.odds_away_chg * 3, 60)
        elif r.odds_away_chg < -3:
            r.xls_consensus_direction = 'bullish'
            r.xls_consensus_pct = max(r.odds_away_chg * 3, -60)
        else:
            r.xls_consensus_direction = 'neutral'
            r.xls_consensus_pct = 0
        r.xls_consensus_source = 'odds_trend_fallback'
        r.v26_warnings.append('⚠️ XLS数据缺失·使用赔率趋势替代 (置信度-10%)')

    # 5b. 🆕 V2.14 动态穿盘率修正
    _adjust_cover_rate(r, home_cn, away_cn)

    # 5c. 🆕 V3.41: 诱盘检测
    try:
        from trap_odds_detection import detect_trap_odds
        # 判断双方是否均可平局出线
        draw_advance_both = False
        if r.match_motivation:
            hm = r.match_motivation.home_motivation
            am = r.match_motivation.away_motivation
            if (hm.scenario == 'draw_enough' and am.scenario == 'draw_enough'):
                draw_advance_both = True

        # 🆕 V4.4: 写回report供平局升级路径使用
        r._both_draw_qualified = draw_advance_both

        r.trap_odds = detect_trap_odds(
            euro_bookmakers=getattr(r, '_euro_bookmakers', []) or [],
            betfair_snapshots=getattr(r, '_betfair_snapshots', []) or [],
            xls_consensus_direction=r.xls_consensus_direction or 'neutral',
            hot_side=r.betfair_hot_side if hasattr(r, 'betfair_hot_side') else 'home',
            asian_companies=getattr(r, '_asian_companies', []) or [],
            jingcai_euro=getattr(r, '_jingcai_euro', None),
            match_context={
                'home': home_cn,
                'away': away_cn,
                'gap_level': r.gap_level if hasattr(r, 'gap_level') else 'moderate',
                'draw_advance_both': draw_advance_both,
            },
        )
        if r.trap_odds.trap_level in ('severe', 'moderate'):
            r.v26_warnings.append(r.trap_odds.warning)
    except Exception:
        r.trap_odds = None

    # 6. V2.6规则匹配 (旧决策树)
    _apply_v26_rules(r)

    # 6b. 🆕 V4.0: 因子乘法链 (并行运行·尚未切换为主输出)
    try:
        from bayes_factors import (
            FactorResult, apply_factor_chain,
            calc_hot_factor, calc_pnl_factor, calc_consensus_factor,
            calc_d12_factor, calc_context_factor, calc_form_factor,
            calc_threat_factor, calc_trap_factor,
        )
        # 构建因子链上下文
        _cold = r.betfair_cold if hasattr(r, 'betfair_cold') else 0
        _gap = r.gap_level if hasattr(r, 'gap_level') else 'moderate'
        _hot_side = r.betfair_hot_side if hasattr(r, 'betfair_hot_side') else 'home'

        # 状态差
        _form_diff = 0.0
        try:
            _hf = getattr(r.home_recent_form, 'form_score', 5) or 5
            _af = getattr(r.away_recent_form, 'form_score', 5) or 5
            _form_diff = _hf - _af
        except Exception:
            pass

        # 对手攻击威胁
        _has_elite_fw = False
        _threat_count = 0
        if hasattr(r, 'moderate_threat') and r.moderate_threat:
            _has_elite_fw = r.moderate_threat.get('has_elite_fw', False)
            _threat_count = len(r.moderate_threat.get('top_players', []))

        # 战意 + 赛事性质
        _mot_diff = 0; _home_mot = 7; _away_mot = 7
        _rotation_risk = 0; _draw_advance = False; _matchday = 3
        _rank_gap = abs(getattr(r, 'fifa_rank_gap', 10))
        _is_strong_fav = False
        if r.match_motivation:
            _mot_diff = r.match_motivation.differential
            _home_mot = r.match_motivation.home_motivation.motivation_score
            _away_mot = r.match_motivation.away_motivation.motivation_score
            _rotation_risk = max(r.match_motivation.home_motivation.rotation_risk,
                                r.match_motivation.away_motivation.rotation_risk)
            _draw_advance = (r.match_motivation.home_motivation.scenario == 'draw_enough' and
                            r.match_motivation.away_motivation.scenario == 'draw_enough')
            _matchday = getattr(r.match_motivation, 'matchday', 3) or 3
            # 强队放水检测: 排名差>25 + 强队mot≤5 + 轮换>40%
            if _rank_gap > 25:
                strong_mot = _home_mot if _rank_gap > 0 else _away_mot
                _is_strong_fav = (strong_mot <= 5 and _rotation_risk > 0.3)

        # 共识方向
        _cons_dir = r.xls_consensus_direction if hasattr(r, 'xls_consensus_direction') else 'neutral'
        _cons_pct = r.xls_consensus_pct if hasattr(r, 'xls_consensus_pct') else 0
        _unanimity = r.xls_bookmakers / 52 if hasattr(r, 'xls_bookmakers') and r.xls_bookmakers else 0

        # d12
        _books_struct = r.books_structure if hasattr(r, 'books_structure') and r.books_structure else {}
        _is_real_hot = r.betfair_is_real_hot if hasattr(r, 'betfair_is_real_hot') else False

        # 庄家PnL
        _home_pnl = r._bf_raw_pnls.get('home', 0) if hasattr(r, '_bf_raw_pnls') else 0
        _away_pnl = r._bf_raw_pnls.get('away', 0) if hasattr(r, '_bf_raw_pnls') else 0
        _draw_pnl = r._bf_raw_pnls.get('draw', 0) if hasattr(r, '_bf_raw_pnls') else 0

        # 大单
        _big_sell_vol = r.betfair_big_sell_volume if hasattr(r, 'betfair_big_sell_volume') else 0

        # 诱盘
        _trap_score = r.trap_odds.trap_score if r.trap_odds else 0
        _trap_level = r.trap_odds.trap_level if r.trap_odds else 'none'

        # 泊松先验 (from score_probabilities.win_probs, or odds fallback)
        _prior_win = 50; _prior_draw = 25; _prior_lose = 25
        if hasattr(r, 'structured') and r.structured:
            sp = r.structured.get('score_probabilities') or {}
            wp = sp.get('win_probs', {}) if sp else {}
            if wp:
                _prior_win = float(wp.get('home', 0) or 0)
                _prior_draw = float(wp.get('draw', 0) or 0)
                _prior_lose = float(wp.get('away', 0) or 0)
        # Fallback: use odds for prior if Poisson unavailable (EXTREME matches)
        if _prior_win == 0 and _prior_lose == 0:
            bf_odds = getattr(r, '_bf_raw_odds', {}) or {}
            bf_h = bf_odds.get('home', 0) or 0
            bf_a = bf_odds.get('away', 0) or 0
            bf_d = bf_odds.get('draw', 0) or 0
            if bf_h > 1.0 and bf_a > 1.0:
                imp_h = 1/bf_h; imp_a = 1/bf_a; imp_d = 1/bf_d if bf_d > 1.0 else 0.05
                total = imp_h + imp_a + imp_d
                _prior_win = imp_h / total * 100
                _prior_lose = imp_a / total * 100
                _prior_draw = imp_d / total * 100

        # 碾压指数
        _crush_idx = 0.0
        try:
            _rg = abs(getattr(r, 'fifa_rank_gap', 10))
            _vr = getattr(r, 'squad_value_ratio', 5)
            _crush_idx = (_rg / 60.0 * 0.6) + (_vr / 25.0 * 0.4)
        except Exception:
            pass
        _is_extreme = _gap == 'extreme'

        raw_factors = [
            calc_hot_factor(cold=_cold, gap_level=_gap, form_diff=_form_diff,
                           hot_side=_hot_side, data_age_hours=2.0),
            calc_pnl_factor(home_pnl=_home_pnl, away_pnl=_away_pnl, draw_pnl=_draw_pnl,
                           hot_side=_hot_side, cold=_cold),
            calc_consensus_factor(consensus_pct=_cons_pct, consensus_direction=_cons_dir,
                                  hot_side=_hot_side, unanimity=_unanimity),
            calc_d12_factor(books_structure=_books_struct, is_real_hot=_is_real_hot),
            calc_context_factor(motivation_diff=_mot_diff, home_mot=_home_mot, away_mot=_away_mot,
                               rotation_risk=_rotation_risk, draw_advance_both=_draw_advance,
                               matchday=_matchday, rank_gap=_rank_gap,
                               is_strong_favorite=_is_strong_fav),
            calc_form_factor(form_diff=_form_diff),
            calc_threat_factor(has_elite_fw=_has_elite_fw, threat_count=_threat_count),
            calc_trap_factor(trap_score=_trap_score, trap_level=_trap_level),
        ]

        r._v40_posterior = apply_factor_chain(
            prior=(_prior_win, _prior_draw, _prior_lose),
            raw_factors=raw_factors,
            is_extreme=_is_extreme,
            crush_index=_crush_idx,
            big_sell_volume=_big_sell_vol,
        )
    except Exception as e:
        r._v40_posterior = None
        r.v26_warnings.append(f'V4.0因子链异常: {e}')

    return r


def _load_xls(r: PreMatchReport, match_name: str, xls_version: int = None,
              xls_paths: dict = None):  # 🆕 V4.6: 精确路径(优先于version)
    """加载XLS数据 (V3.0: xls_version指定历史版本·🆕 V4.6: xls_paths精确路径优先)"""
    try:
        if xls_paths and len(xls_paths) >= 4:
            data = read_all_xls(match_name, use_paths=xls_paths)
        elif xls_version is not None:
            data = read_all_xls(match_name, use_version=xls_version)
        else:
            data = read_all_xls(match_name, use_latest=True)
        r.xls_summary = quick_summary(data)

        # 提取欧赔共识
        if data and 'european' in data:
            euro = data['european']
            # 🆕 V3.41: 存储逐家公司数据供诱盘检测使用
            r._euro_bookmakers = euro.get('bookmakers', [])
            # 提取竞彩官方欧赔 (从欧赔列表中, 非让球指数)
            r._jingcai_euro = None
            for bk in r._euro_bookmakers:
                if '竞' in bk.get('name', ''):
                    try:
                        r._jingcai_euro = {
                            'name': bk.get('name', ''),
                            'init_win': float(bk.get('init_win', 0) or 0),
                            'init_draw': float(bk.get('init_draw', 0) or 0),
                            'init_lose': float(bk.get('init_lose', 0) or 0),
                            'now_win': float(bk.get('now_win', 0) or 0),
                            'now_draw': float(bk.get('now_draw', 0) or 0),
                            'now_lose': float(bk.get('now_lose', 0) or 0),
                            'win_change': float(bk.get('win_change', 0) or 0),
                            'draw_change': float(bk.get('draw_change', 0) or 0),
                            'lose_change': float(bk.get('lose_change', 0) or 0),
                        }
                    except (ValueError, TypeError):
                        pass
                    break
            # V2.14: 存储即时赔率供穿盘率计算使用
            inst = euro.get('summary', {}).get('instant', {})
            if inst:
                r._home_odds = float(inst.get('win', 2.0))
                r._away_odds = float(inst.get('lose', 2.0))
            stats = euro.get('stats', {})
            win_up = stats.get('win_up_count', 0)
            win_down = stats.get('win_down_count', 0)
            bk_list = euro.get('bookmakers', [])
            total = len(bk_list) if bk_list else 0
            r.xls_bookmakers = total
            if total > 0:
                r.xls_consensus_pct = (win_up - win_down) / total * 100
                r.xls_consensus_source = 'XLS_stats'
                # 共识置信度: 基于博彩公司数量和新鲜度
                if total >= 40 and abs(r.xls_consensus_pct) > 30:
                    r.xls_consensus_confidence = 'high'
                elif total >= 30:
                    r.xls_consensus_confidence = 'medium'
                else:
                    r.xls_consensus_confidence = 'low'

                if r.xls_consensus_pct > 15:
                    r.xls_consensus_direction = 'bearish'
                elif r.xls_consensus_pct < -15:
                    r.xls_consensus_direction = 'bullish'
                else:
                    r.xls_consensus_direction = 'neutral'

        # 提取穿盘率 + 竞彩官方赔率
        if data and 'handicap_index' in data:
            hi = data['handicap_index']
            by_line = hi.get('by_line', {})
            primary = hi.get('primary_line', None)
            if primary and primary in by_line:
                r.xls_cover_rate = by_line[primary].get('avg_win_prob', 0)
            # 🆕 提取竞彩官方赔率 (公司名含"竞")
            # 注意: 让球指数XLS含的是让球胜平负赔率·非直胜平负
            r.jingcai_handicap_odds = {}
            for comp in hi.get('companies', []):
                name = comp.get('name', '')
                if '竞' in name:
                    line = comp.get('line', '')
                    try:
                        r.jingcai_handicap_odds = {
                            'line': line,
                            'win': float(comp.get('win_odds', 0)),
                            'draw': float(comp.get('draw_odds', 0)),
                            'lose': float(comp.get('lose_odds', 0)),
                            'source': name,
                        }
                    except (ValueError, TypeError):
                        pass
                    break  # 只取第一个竞彩行

        # 提取亚盘/大小球方向
        if data and 'asian' in data:
            asian = data['asian']
            # 🆕 V3.41: 存储亚盘逐家公司数据供诱盘检测
            r._asian_companies = asian.get('companies', [])
            la = asian.get('line_analysis', {})
            r.xls_handicap = la.get('direction', '')
        if data and 'totals' in data:
            tot = data['totals']
            la = tot.get('line_analysis', {})
            r.xls_totals = la.get('direction', '')
            # 🆕 存储实际大小球数值
            r._totals_line = la.get('instant_line', 2.5)
            r._totals_line_init = la.get('init_line', r._totals_line)  # 🆕 V3.36: 初盘用于背离加权

    except Exception as e:
        r.xls_summary = f"XLS加载失败: {e}"
        # V2.8: XLS加载失败时，从赔率趋势构造替代共识信号
        # 防止沙特vs乌拉圭式的数据缺失导致置信度断崖
        r.xls_consensus_source = 'fallback'
        r.xls_consensus_confidence = 'low'
        r.xls_bookmakers = 0

    # 🆕 V4.5 P1: XLS数据新鲜度检测 (检测上次下载是否失败)
    try:
        import json as _json_fresh
        _cfg_path = Path(__file__).parent / 'auto_fetch_config.json'
        if _cfg_path.exists():
            with open(_cfg_path, 'r', encoding='utf-8') as _f:
                _cfg = _json_fresh.load(_f)
            _mcfg = _cfg.get('matches', {}).get(match_name, {})
            _fail_time = _mcfg.get('last_fetch_fail', '')
            _last_ok = _mcfg.get('last_fetch', '')
            if _fail_time and _last_ok:
                _warn = f'⚠️ XLS数据: 本次({_fail_time})更新失败·展示缓存({_last_ok})'
                if not hasattr(r, 'v26_warnings'): r.v26_warnings = []
                r.v26_warnings.insert(0, _warn)  # 置顶保证用户看到
                r._xls_freshness_stale = True
    except Exception:
        pass


def _load_odds_trend(r: PreMatchReport, match_name: str):
    """🆕 V3.4: 从XLS历史版本计算赔率趋势 (替代不可靠的API)"""
    try:
        from xls_reader_xlrd import read_all_xls
        data = read_all_xls(match_name, use_latest=True)
        if not data:
            return
        euro = data.get('european', {})
        if not euro:
            return

        stats = euro.get('stats', {})
        summary = euro.get('summary', {})
        bookmakers = euro.get('bookmakers', [])

        # 1. 赔率变化 (XLS自带统计·58家博彩公司)
        r.odds_home_chg = round(stats.get('win_avg_change', 0), 2)
        r.odds_draw_chg = round(stats.get('draw_avg_change', 0), 2)
        r.odds_away_chg = round(stats.get('lose_avg_change', 0), 2)

        # 2. 全票通过信号 (从bookmaker级别计算)
        home_changes = []
        draw_changes = []
        for bm in bookmakers:
            wc = float(bm.get('win_change', 0) or 0)
            dc = float(bm.get('draw_change', 0) or 0)
            lc = float(bm.get('lose_change', 0) or 0)
            home_changes.append(wc)
            draw_changes.append(dc)

        r.unanimity = unanimity_signal(home_changes)
        r.draw_collapse = draw_collapse_signal(draw_changes)

        # 3. 信号描述 (🆕 V4.8: 欧赔变动降级为辅助确认·最大提升仅+5.7%)
        eu_dir = _get_european_odds_direction(r)
        if eu_dir['direction']:
            r.odds_signals.append(f"📉 欧赔变动({eu_dir['direction']}方向·+{eu_dir['strength']:.1f}%变动)"
                                 f"·信号弱·仅辅助确认(V4.8)")
        if abs(r.odds_home_chg) > 2:
            r.odds_signals.append(f"主胜赔率{'上升' if r.odds_home_chg>0 else '下降'}{r.odds_home_chg:+.1f}%"
                                 f"{' ⚠️反信号' if r.odds_home_chg < -2 else ''}")
        if r.odds_draw_chg < -2:
            r.odds_signals.append(f"平赔下降{r.odds_draw_chg:+.1f}%·平局预警")
        if abs(r.odds_away_chg) > 2:
            r.odds_signals.append(f"客胜赔率{'上升' if r.odds_away_chg>0 else '下降'}{r.odds_away_chg:+.1f}%")

        if r.unanimity.get('triggered'):
            r.odds_signals.append(f"🔴 全票通过: {r.unanimity['ratio']:.0%}博彩公司同向·{r.unanimity['strength']}")
        if r.draw_collapse.get('triggered'):
            r.odds_signals.append(f"🔴🔴 平赔暴跌: {r.draw_collapse['avg_change']:.1f}% ({r.draw_collapse['down_count']}家)·{r.draw_collapse['severity']}")

        # 4. 显示博彩公司数
        r.xls_bookmakers = len(bookmakers) if bookmarks else r.xls_bookmakers

    except Exception as e:
        pass  # XLS不可用时静默跳过，保留默认值


def _load_betfair(r: PreMatchReport, betfair_text: str, match_name: str,
                  snapshot_index: int = None):  # 🆕 V4.6: 截断快照(回测用)
    """加载必发数据 — 🆕 JSON优先 (避免文本解析Bug)"""
    # 🆕 V3.3 P0-2: 默认标记为fallback，JSON成功则清除
    r._betfair_from_fallback = True
    # 1. 优先从 betfair_data/ JSON 读取
    try:
        # betfair_store 将文件名中的 / \ 空格 替换为 _
        safe_name = match_name.replace('/', '_').replace('\\', '_').replace(' ', '_')
        bf_file = PROJECT_DIR / 'betfair_data' / f'{safe_name}.json'
        if bf_file.exists():
            import json
            with open(bf_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if data.get('snapshots'):
                # 🆕 V4.6: 回测时截断快照至赛前最后一条
                all_snaps = data['snapshots']
                if snapshot_index is not None and 0 <= snapshot_index < len(all_snaps):
                    # 验证时间戳一致性(防索引错位)
                    expected_ts = all_snaps[snapshot_index].get('timestamp', '')
                    actual_snap = all_snaps[snapshot_index]
                    # 将快照截断至指定索引(含)
                    all_snaps = all_snaps[:snapshot_index + 1]

                # 🆕 V3.41: 存储完整快照序列供诱盘检测
                r._betfair_snapshots = all_snaps
                snap = all_snaps[-1]
                bf = snap['betfair']
                # 🆕 V4.5: 检查数据质量标记·降级处理
                if bf.get('_data_quality') == 'degraded':
                    _missing = bf.get('_missing_fields', [])
                    r.v26_warnings.append(f'⚠️ 必发数据不完整: 缺{_missing}·相关信号降级')
                    if 'home_heat' in _missing or 'away_heat' in _missing:
                        betfair_weak = True  # 缺冷热→过热判定不可靠
                # 找出热方: 取最大值 (正=热, 负=冷)
                colds = [bf.get('home_heat',0), bf.get('draw_heat',0), bf.get('away_heat',0)]
                max_c = max(colds)  # 最正=最热
                r.betfair_hot_side = ['home','draw','away'][colds.index(max_c)]
                # 🆕 V3.17fix: 冷热值取热方的实际热度, 保留方向约定(正=主热·负=客热)
                r.betfair_cold = max_c if r.betfair_hot_side == 'home' else -max_c
                r.betfair_is_real_hot = (max_c >= 20 and
                    [bf.get('home_pnl',0), bf.get('draw_pnl',0), bf.get('away_pnl',0)][colds.index(max_c)] < 0)
                # 共识污染
                trade = [bf.get('home_trade',0), bf.get('draw_trade',0), bf.get('away_trade',0)]
                prob = [bf.get('home_prob',0), bf.get('draw_prob',0), bf.get('away_prob',0)]
                if any(t > 0 for t in trade) and any(p > 0 for p in prob):
                    gaps = [abs(trade[i]-prob[i])*100 for i in range(3)]
                    r.betfair_pollution_gap = max(gaps)
                    r.betfair_pollution = any(g > CONF.pollution_threshold and abs(colds[i]) >= CONF.overheat_threshold and
                        [bf.get('home_pnl',0),bf.get('draw_pnl',0),bf.get('away_pnl',0)][i] < 0
                        for i, g in enumerate(gaps))
                # 大单
                trades = snap.get('big_trades', [])
                big_sells = [t for t in trades if t.get('direction') == '卖' and t['volume'] > 50000]
                r.betfair_big_sell = len(big_sells) > 0
                r.betfair_big_sell_count = len(big_sells)
                r.betfair_big_sell_volume = sum(t['volume'] for t in big_sells)
                r._betfair_from_fallback = False  # 🆕 V3.3: JSON成功·数据可靠
                # 🆕 V3.6: 冷热时段分析 (替代V3.4简单首尾对比)
                # note: all_snaps already defined above with V4.6 truncation
                if len(all_snaps) >= 3:
                    # 过滤空快照(odds全0的占位数据)
                    valid_snaps = []
                    for s in all_snaps:
                        b = s.get('betfair', {})
                        hp = b.get('home_price', 0) or b.get('home_odds', 0) or 0
                        ap = b.get('away_price', 0) or b.get('away_odds', 0) or 0
                        hh = b.get('home_heat', 0) or 0
                        ah = b.get('away_heat', 0) or 0
                        ch = max(hh, ah)
                        if hp > 0 and ap > 0:  # 有效数据
                            valid_snaps.append((s.get('timestamp', ''), ch, hp, ap, hh, ah))
                    if len(valid_snaps) >= 3:
                        # 分三段: 早期(前1/3) 中期(中1/3) 晚期(后1/3)
                        n = len(valid_snaps)
                        seg = max(n // 3, 1)
                        early = valid_snaps[:seg]
                        mid   = valid_snaps[seg:2*seg] if n >= 6 else []
                        late  = valid_snaps[-seg:]
                        early_avg = sum(e[1] for e in early) / len(early)
                        late_avg  = sum(l[1] for l in late) / len(late)
                        mid_avg   = sum(m[1] for m in mid) / len(mid) if mid else early_avg
                        r._late_surge_early = round(early_avg)
                        r._late_surge_late = round(late_avg)
                        # 🆕 V4.5: 保留方向 — 分别追踪主/客热度变化
                        early_home_avg = sum(e[4] for e in early) / len(early)
                        early_away_avg = sum(e[5] for e in early) / len(early)
                        late_home_avg  = sum(l[4] for l in late) / len(late)
                        late_away_avg  = sum(l[5] for l in late) / len(late)
                        surge_home = late_home_avg - early_home_avg
                        surge_away = late_away_avg - early_away_avg
                        r._late_surge_direction = 'home' if abs(surge_home) > abs(surge_away) else 'away'
                        # V3.6: 真实飙升 — 早期温和(<25) + 晚期极热(≥40) + 增幅≥20
                        surge = late_avg - early_avg
                        if early_avg < 25 and late_avg >= 40 and surge >= 20:
                            r._late_surge = True
                        # 趋势方向
                        if surge >= 30:
                            r._betfair_trend = ' surging'
                        elif surge <= -20:
                            r._betfair_trend = ' fading'
                        elif surge >= 10:
                            r._betfair_trend = ' rising'
                        elif surge <= -10:
                            r._betfair_trend = ' cooling'
                        else:
                            r._betfair_trend = ' stable'
                # 🆕 V3.3: 存储原始数据供 dimension12_books 交叉验证
                r._bf_raw_odds = {'home': bf.get('home_price', 0) or bf.get('home_odds', 0),
                                  'draw': bf.get('draw_price', 0) or bf.get('draw_odds', 0),
                                  'away': bf.get('away_price', 0) or bf.get('away_odds', 0)}
                r._bf_raw_volumes = {'home': bf.get('home_volume', 0), 'draw': bf.get('draw_volume', 0), 'away': bf.get('away_volume', 0)}
                r._bf_raw_pnls = {'home': bf.get('home_pnl', 0), 'draw': bf.get('draw_pnl', 0), 'away': bf.get('away_pnl', 0)}
                # 🆕 V4.5 P0: 传递PnL可疑标记
                r._bf_pnl_suspicious = bf.get('_pnl_suspicious', False) or bf.get('_pnl_unit_error', False)

                # 🆕 V4.5 P2: 必发跨版本趋势分析
                try:
                    from betfair_trend import analyze_betfair_trend
                    r.betfair_trend = analyze_betfair_trend(data['snapshots'])
                except Exception:
                    r.betfair_trend = None

                return  # JSON成功，跳过文本解析
    except Exception:
        pass

    # 2. 回退: 文本解析 (兼容旧接口)
    if betfair_text:
        try:
            from betfair_parser import parse_betfair_text
            bf = parse_betfair_text(betfair_text, match_name)
            r.betfair_cold = bf.hot_index
            r.betfair_hot_side = bf.hot_side
            r.betfair_is_real_hot = bf.is_real_hot
            r.betfair_pollution = bf.consensus_pollution
            r.betfair_pollution_gap = bf.pollution_gap
            r.betfair_big_sell = bf.big_sell_warning
            r.betfair_big_sell_count = bf.big_sell_count
            r.betfair_big_sell_volume = bf.big_sell_total_volume
        except Exception:
            pass


def _adjust_cover_rate(r: PreMatchReport, home_cn: str, away_cn: str):
    """
    V2.14 动态穿盘率修正

    原始穿盘率仅从XLS让球指数静态读取, 不考虑:
    - 对手防守质量 (排名越高防守越好 → 更难穿盘)
    - 热门近期进球效率 (进球多 → 更易穿盘)
    - 对手战意 (已淘汰/濒临淘汰 → 末段易崩盘)

    修正公式: adjusted = raw × defense_factor × attack_factor × motivation_factor
    """
    if r.xls_cover_rate <= 0:
        return

    raw = r.xls_cover_rate
    factors = []
    notes = []

    # ── 1. 对手防守质量因子 ──
    # 用赔率判断谁是热门方 (赔率低的=热门), 取其对手排名评估防守质量
    try:
        from fifa_rank_db import get_team_info
        home_info = get_team_info(home_cn)
        away_info = get_team_info(away_cn)

        home_rank = home_info.get('rank', 50) if home_info else 50
        away_rank = away_info.get('rank', 50) if away_info else 50

        # 用欧赔判断热门: 赔率低=热门
        home_odds = float(getattr(r, '_home_odds', 2.0))
        away_odds = float(getattr(r, '_away_odds', 2.0))
        if home_odds > 0 and away_odds > 0:
            if home_odds < away_odds:
                opp_rank = away_rank  # 主队热门 → 对手是客队
            else:
                opp_rank = home_rank  # 客队热门 → 对手是主队
        else:
            # 回退: 用共识方向
            if r.xls_consensus_direction == 'bullish':
                opp_rank = away_rank
            elif r.xls_consensus_direction == 'bearish':
                opp_rank = home_rank
            else:
                opp_rank = max(home_rank, away_rank)  # 用排名较差的(防守较弱)

        if opp_rank > 80:
            defense_factor = 1.35
            notes.append(f'对手排名{opp_rank}(>80·防守弱)')
        elif opp_rank > 60:
            defense_factor = 1.20
            notes.append(f'对手排名{opp_rank}(>60)')
        elif opp_rank > 40:
            defense_factor = 1.05
        elif opp_rank <= 15:
            defense_factor = 0.75
            notes.append(f'对手排名{opp_rank}(≤15·防守强)')
        elif opp_rank <= 30:
            defense_factor = 0.85
            notes.append(f'对手排名{opp_rank}(≤30)')
        else:
            defense_factor = 1.0
        factors.append(defense_factor)
    except Exception:
        defense_factor = 1.0

    # ── 2. 热门近期进球效率因子 ──
    # 用赔率判断热门方, 取其近期进球率
    try:
        home_odds = float(getattr(r, '_home_odds', 2.0))
        away_odds = float(getattr(r, '_away_odds', 2.0))
        home_is_favorite = (home_odds > 0 and away_odds > 0 and home_odds < away_odds)

        if home_is_favorite and r.home_recent_form:
            avg_goals = r.home_recent_form.get('avg_goals_scored', 1.5)
        elif not home_is_favorite and r.away_recent_form:
            avg_goals = r.away_recent_form.get('avg_goals_scored', 1.5)
        else:
            avg_goals = 1.5

        if avg_goals >= 3.0:
            attack_factor = 1.30
            notes.append(f'热门场均{avg_goals:.1f}球(≥3.0)')
        elif avg_goals >= 2.5:
            attack_factor = 1.20
            notes.append(f'热门场均{avg_goals:.1f}球(≥2.5)')
        elif avg_goals >= 2.0:
            attack_factor = 1.10
        elif avg_goals < 1.0:
            attack_factor = 0.80
            notes.append(f'热门场均{avg_goals:.1f}球(<1.0·攻击乏力)')
        else:
            attack_factor = 1.0
        factors.append(attack_factor)
    except Exception:
        attack_factor = 1.0

    # ── 3. 对手战意因子 ──
    # 对手已淘汰/濒临淘汰 → 末段容易崩盘 → 穿盘更容易
    try:
        if r.match_motivation:
            home_odds = float(getattr(r, '_home_odds', 2.0))
            away_odds = float(getattr(r, '_away_odds', 2.0))
            home_is_favorite = (home_odds > 0 and away_odds > 0 and home_odds < away_odds)

            if home_is_favorite:
                opp_mot = r.match_motivation.away_motivation
            else:
                opp_mot = r.match_motivation.home_motivation

            if opp_mot.scenario in ('eliminated',):
                motivation_factor = 1.25
                notes.append(f'{opp_mot.team}已淘汰·末段防守松懈')
            elif opp_mot.scenario == 'near_eliminated':
                motivation_factor = 1.15
                notes.append(f'{opp_mot.team}濒临淘汰·可能崩盘')
            elif opp_mot.rotation_risk > 0.3:
                motivation_factor = 1.15
                notes.append(f'{opp_mot.team}可能轮换')
            else:
                motivation_factor = 1.0
            factors.append(motivation_factor)
    except Exception:
        motivation_factor = 1.0

    # ── 4. 🆕 V4.8 降盘动量因子 (替代V3.0简单退盘因子) ──
    # 亚盘连续退盘 → 穿盘更难; 连续升盘 → 穿盘更易
    # V4.8修正: 降盘信号×实力级别交叉决策 (96场趋势分析P0-2)
    #   MOD微降穿盘率85.7%→豁免降信 | BIG降盘穿盘率30.8%→维持降信
    try:
        if r.xls_trend and r.xls_trend.analyzed:
            if r.xls_trend.cover_rate_trend == 'declining':
                # V4.8: 查表决定降盘动作
                strength_gap = getattr(r, 'gap_level', 'unknown')
                # 估算亚盘线变: cover_rate_change≈3pp≈降盘0.15 (粗略映射, 精确值从xls_data取)
                ah_line_change = -0.15  # 兜底值, 实际应从xls_data精确提取
                try:
                    if hasattr(r, '_ah_trend_line_change'):
                        ah_line_change = r._ah_trend_line_change
                except Exception:
                    pass
                action = _get_asian_downgrade_action(strength_gap, ah_line_change)
                if action == 'exempt':
                    momentum_factor = 1.0  # MOD微降·穿盘率85.7%→豁免
                    notes.append('MOD微降·穿盘率85.7%→豁免降信(V4.8)')
                elif action == 'warn_only':
                    momentum_factor = 1.0  # CLOSE/小样本→不调整
                    notes.append('降盘警告(小样本)·不调整(V4.8)')
                else:  # reduce_confidence
                    # V4.8: 降盘仅影响穿盘预期, 不影响方向 (BIG降盘热门胜率53.8%)
                    momentum_factor = CONF.cover_line_momentum_factor  # 0.90
                    notes.append('盘口连续退盘·穿盘更难(V4.8)')
            elif r.xls_trend.cover_rate_trend == 'rising':
                momentum_factor = 1.10
            else:
                momentum_factor = 1.0
            factors.append(momentum_factor)
    except Exception:
        momentum_factor = 1.0

    # ── 5. 🆕 V3.0 场馆因子 ──
    # 室内场馆 → 节奏慢 → 小球 → 更难穿盘
    try:
        if r.venue:
            if r.venue.get('indoor'):
                venue_factor = CONF.cover_venue_factor_indoor  # 0.95
                notes.append('室内场馆·节奏偏慢')
            else:
                venue_factor = 1.0
            factors.append(venue_factor)
    except Exception:
        venue_factor = 1.0

    # ── 6. 🆕 V3.4: 精英攻击力因子 ──
    # 热门拥有多名五大联赛攻击手 → 穿盘更容易
    try:
        from opponent_db import opponent_quality
        home_odds = float(getattr(r, '_home_odds', 2.0))
        away_odds = float(getattr(r, '_away_odds', 2.0))
        home_is_favorite = (home_odds > 0 and away_odds > 0 and home_odds < away_odds)

        fav_team = home_cn if home_is_favorite else away_cn
        fav_data = opponent_quality(fav_team)
        fav_attackers = fav_data.get('top5_attackers', 0)

        if fav_attackers >= 4:
            elite_attack_factor = 1.20
            notes.append(f'{fav_team}精英攻击群({fav_attackers}人)')
        elif fav_attackers >= 3:
            elite_attack_factor = 1.12
            notes.append(f'{fav_team}多名攻击手({fav_attackers}人)')
        elif fav_attackers >= 2:
            elite_attack_factor = 1.06
        else:
            elite_attack_factor = 1.0
        factors.append(elite_attack_factor)
    except Exception:
        elite_attack_factor = 1.0

    # ── 7. 🆕 V3.4: 实力差距因子 ──
    # BIG差距 → 强队更可能穿盘; CLOSE → 更难穿盘
    gap = getattr(r, 'gap_level', 'moderate')
    if gap == 'big':
        gap_cover_factor = 1.10
        notes.append('BIG差距·穿盘更易')
    elif gap == 'moderate':
        gap_cover_factor = 1.05
    elif gap == 'close':
        gap_cover_factor = 0.92
        notes.append('CLOSE差距·穿盘更难')
    else:
        gap_cover_factor = 1.0
    factors.append(gap_cover_factor)

    # ── 8. 🆕 V3.4: 盘口深度因子 ──
    # ⚠️ V4.5 P0: depth_factor仅用于亚盘穿盘难度文本标签(行1125-1130)
    # 严禁混入竞彩穿盘率乘法链! 已移除factors.append(depth_factor)
    # 历史原因: V2.x曾误将亚盘深度因子乘入竞彩穿盘率→跨量纲运算
    # 小盘口(让<0.5球) → 1-0即穿盘 → 大幅提升穿盘率
    # 大盘口(让>2.0球)  → 需大胜 → 降低穿盘率
    # 数据来源: 亚盘.xls 即时盘口 (非让球指数)
    try:
        from xls_reader_xlrd import read_all_xls
        xls_data = read_all_xls(r.match_name)
        if xls_data:
            asian_data = xls_data.get('asian', {})
            inst_line_str = asian_data.get('summary', {}).get('avg', {}).get('instant_line', '')
            if inst_line_str:
                actual_handicap = abs(float(inst_line_str))
                if actual_handicap < 0.25:
                    depth_factor = 1.50
                    notes.append(f'盘口仅{actual_handicap:.1f}球·平手盘极易穿')
                elif actual_handicap < 0.5:
                    depth_factor = 1.35
                    notes.append(f'盘口{actual_handicap:.1f}球·极易穿盘')
                elif actual_handicap < 0.75:
                    depth_factor = 1.20
                    notes.append(f'盘口{actual_handicap:.1f}球·较易穿盘')
                elif actual_handicap > 2.5:
                    depth_factor = 0.85
                    notes.append(f'盘口{actual_handicap:.1f}球·极难穿盘')
                elif actual_handicap > 2.0:
                    depth_factor = 0.92
                    notes.append(f'盘口{actual_handicap:.1f}球·较难穿盘')
                else:
                    depth_factor = 1.0
                # ⚠️ V4.5 P0: 不加入factors → depth_factor不参与竞彩穿盘率乘法链

                # 🆕 V4.5 P1: 小盘口标记改为亚盘维度·与竞彩穿盘率脱钩
                if actual_handicap < 0.75 and not getattr(r, '_cover_depth_forced', False):
                    r._cover_depth_forced = True
                    r.v26_warnings.append(
                        f'🎲 亚盘小盘口(让{actual_handicap:.1f}球<0.75)·亚盘穿盘难度较低(赢1球即赢半)·竞彩穿盘率另计'
                    )
    except Exception:
        pass

    # ── 计算调整后穿盘率 ──
    # 🆕 V4.3: 几何平均替代连乘·40%原始权重锚定
    import math
    if factors:
        geo_mean = math.prod(factors) ** (1.0 / len(factors))
        adjusted = raw * (0.4 + 0.6 * geo_mean)
    else:
        adjusted = raw

    # 🆕 V4.3: 取消80%硬截断·下游模块负责使用

    if abs(adjusted - raw) > 0.5:
        r.xls_cover_rate_raw = raw  # 保存原始值
        r.xls_cover_rate = round(adjusted, 1)  # 替换为调整后
        note_str = '·'.join(notes) if notes else ''
        r.v26_warnings.append(
            f'📐 穿盘率: {raw:.0f}%→{adjusted:.0f}% ({note_str})' if note_str
            else f'📐 穿盘率: {raw:.0f}%→{adjusted:.0f}%'
        )
    else:
        r.xls_cover_rate_raw = raw


# 🆕 V3.35 P2-7: 置信度计算履历 (模块级·跨函数可用)
def _ctrace(rpt, reason: str, value=None):
    if value is None:
        value = rpt.v26_confidence
    rpt._confidence_trace.append((reason, value))


# ── 🆕 V4.8: 欧赔变动方向判定 ──

def _get_european_odds_direction(r) -> dict:
    """
    V4.8: 欧赔变动方向与强度判定
    返回: {'direction': 'home'|'draw'|'away'|None, 'strength': float, 'conflicts_with_main': bool}

    数据支撑: 96场趋势分析 P1-1
    - 最大提升仅+5.7% (客胜赔↓→客胜, 阈值0.05)
    - 主胜赔下降反信号(-2.5%)
    """
    from config import CONF
    eu_cfg = CONF.european_odds_signal_v48
    thresholds = eu_cfg['thresholds']

    # 检测各方向变动是否超过阈值
    h_chg = abs(getattr(r, 'odds_home_chg', 0) or 0)
    d_chg = abs(getattr(r, 'odds_draw_chg', 0) or 0)
    a_chg = abs(getattr(r, 'odds_away_chg', 0) or 0)

    signals = []
    # 赔率下降=看好 (但V4.8验证: 预测力极弱)
    if getattr(r, 'odds_home_chg', 0) < -thresholds['home']:
        signals.append(('home', h_chg))
    if getattr(r, 'odds_draw_chg', 0) < -thresholds['draw']:
        signals.append(('draw', d_chg))
    if getattr(r, 'odds_away_chg', 0) < -thresholds['away']:
        signals.append(('away', a_chg))

    if not signals:
        return {'direction': None, 'strength': 0, 'conflicts_with_main': False}

    # 最强信号
    best = max(signals, key=lambda x: x[1])
    return {'direction': best[0], 'strength': best[1], 'conflicts_with_main': False}


# ── 🆕 V4.8: 降盘信号查表决策 ──

def _get_asian_downgrade_action(strength_gap: str, ah_line_change: float) -> str:
    """
    V4.8: 降盘信号 × 实力级别查表决策

    Args:
        strength_gap: 'close'/'moderate'/'big'/'extreme'
        ah_line_change: 亚盘终盘-初盘的线变 (负值=降盘)

    Returns:
        'reduce_confidence' | 'exempt' | 'warn_only'

    数据支撑: 96场趋势分析 P0-2
      - MOD微降穿盘率85.7% [48.7%-97.4%] → exempt
      - BIG+EXTREME明显降盘穿盘率30.8% [12.7%-57.6%] → reduce_confidence
      - CLOSE/UNKNOWN → 保守降信
    """
    from config import CONF
    config = CONF.asian_downgrade_cover

    # 规范化: 'extreme'→'big', 'moderate'保持不变, 未知→'default'
    level = strength_gap if strength_gap in config else 'default'
    if level == 'extreme':
        level = 'big'
    level_cfg = config[level]

    severity = 'severe' if abs(ah_line_change) >= 0.15 else 'mild'
    if severity not in level_cfg:
        severity = 'mild'

    return level_cfg[severity]['action']


# ── 🆕 V3.43: 概率偏移 — 替代二元硬切 ──

def _consensus_agrees_with_heat(r) -> bool:
    """检测共识方向是否与热度方向一致。一致=理性热度·不一致=需警惕"""
    cons_dir = getattr(r, 'xls_consensus_direction', 'neutral')
    hot_side = getattr(r, 'betfair_hot_side', '')
    # bearish共识=看衰主队, home热=主队热 → 分歧(共识看衰+资金追捧=矛盾)
    # bullish共识=看好主队, home热=主队热 → 一致(共识看好+资金追捧=理性)
    if cons_dir == 'bullish' and hot_side == 'home':
        return True
    if cons_dir == 'bearish' and hot_side == 'away':
        return True
    return False


def _apply_heat_probability_shift(r, gap_level: str, cold: float, is_real_hot: bool) -> dict:
    """
    V3.43: 将过热信号转换为概率偏移，而非二元翻转"热门胜/不胜"。

    返回: {'favorite': float, 'draw': float, 'underdog': float} (百分点偏移)
    """
    if not is_real_hot:
        return {'favorite': 0, 'draw': 0, 'underdog': 0}

    # 热度强度: |cold|越大 → 偏移越大, 上限60归一化
    intensity = min(abs(cold), CONF.heat_shift_intensity_cap) / CONF.heat_shift_intensity_cap
    base_shift = intensity * CONF.heat_shift_max  # 最多20pp

    # 按差距级别缩放
    scale_map = {
        'close': CONF.heat_shift_scale_close,
        'moderate': CONF.heat_shift_scale_moderate,
        'big': CONF.heat_shift_scale_big,
    }
    scale = scale_map.get(gap_level, 0.5)

    # 共识一致 → 热度是理性的 → 减半
    if _consensus_agrees_with_heat(r):
        scale *= CONF.heat_consensus_agree_scale
        r.v26_warnings.append(f'📊 共识与热度同向→热度理性·偏移减半(×{CONF.heat_consensus_agree_scale})')

    shift = base_shift * scale

    # 分配: 热门胜率下调 → 60%给平局, 40%给冷门
    result = {
        'favorite': -shift,
        'draw': shift * CONF.heat_shift_draw_split,
        'underdog': shift * (1 - CONF.heat_shift_draw_split),
    }

    r.v26_warnings.append(
        f'🌡️ 热度偏移: |cold|={abs(cold):.0f}→热门{result["favorite"]:+.1f}pp·'
        f'平{result["draw"]:+.1f}pp·冷门{result["underdog"]:+.1f}pp'
    )

    return result


def get_dynamic_heat_threshold(gap_level: str, rank_gap: float = 0, form_diff: float = 0) -> float:
    """
    🆕 V3.43: 动态冷热阈值 — 根据实力差和状态差调整"合理热度"基线。
    实力碾压→热度合理(阈值↑)·状态倒挂→热度可疑(阈值↓)
    """
    from config import get_overheat_threshold
    base = get_overheat_threshold(gap_level)  # 20/32/30

    # 实力差距越大 → 热度阈值越高 (热度更可能是理性的)
    if abs(rank_gap) > 30:
        base += CONF.heat_dynamic_rank_bonus  # +8
    elif abs(rank_gap) > 15:
        base += CONF.heat_dynamic_rank_mod    # +4

    # 状态优势大 → 热度合理
    if form_diff > 2.0:
        base += CONF.heat_dynamic_form_bonus  # +5
    elif form_diff < -2.0:
        base -= CONF.heat_dynamic_form_penalty  # -3

    return max(15, min(45, base))


def _apply_v26_rules(r: PreMatchReport):
    """V2.7 规则引擎: 信号矩阵 + 动态置信度 + 比分预测"""
    gap = r.gap_level
    cold = r.betfair_cold
    is_real_hot = r.betfair_is_real_hot
    # 🆕 V3.19: 冷热模糊带 — 18-22区间为临界值·降信10%
    r._near_threshold = 18 <= abs(cold) < 22
    if r._near_threshold:
        r.v26_warnings.append(f'🔺 冷热临界({abs(cold):.0f}∈[18,22))·阈值敏感区间·不确定性+10%')
    # 🆕 V3.43: 动态冷热基线参数
    _rank_gap = abs(getattr(r, 'fifa_rank_gap', 10))
    _form_diff = 0
    try:
        _form_diff = (getattr(r.home_recent_form, 'form_score', 5) or 5) - (getattr(r.away_recent_form, 'form_score', 5) or 5)
    except Exception:
        pass
    _dyn_thresh = get_dynamic_heat_threshold(gap, _rank_gap, _form_diff)
    r._dynamic_heat_threshold = _dyn_thresh  # 存储供报告使用
    # 🆕 V3.0 P0#1→V3.43: CLOSE动态阈值
    if gap == 'close' and not is_real_hot:
        if abs(cold) >= CONF.overheat_threshold and abs(cold) < _dyn_thresh:
            is_real_hot = False  # 确认不触发真过热
            r.v26_warnings.append(f'CLOSE动态阈值{_dyn_thresh:.0f}(基32·排名{_rank_gap}·状态{_form_diff:+.0f})→不触发真过热')
    # 🆕 V3.2→V3.43: BIG级别过热分级(动态阈值)
    if gap == 'big':
        big_threshold = max(_dyn_thresh, 25)  # 动态但不低于25
        if is_real_hot and abs(cold) < big_threshold:
            # 🆕 V3.31: 精英队豁免弱过热降级 (阿根廷FIFA#1·cold=20是正常热度)
            elite_exempt = (r.hot_team_fifa_rank <= CONF.elite_team_max_rank)
            if abs(cold) >= 20 and not elite_exempt:
                # 🆕 V3.3: 冷热20-29 → 弱过热 (保留部分信号, 降低权重)
                is_real_hot = False
                r.big_weak_overheat = True
                r.v26_warnings.append(f'BIG级别·弱过热(冷热{abs(cold):.0f}∈[20,{big_threshold}))→方向信号保留·权重降低')
            elif abs(cold) < 20:
                # 冷热<20 → 完全无过热
                is_real_hot = False
                r.v26_warnings.append(f'BIG级别·过热阈值提高至{big_threshold}→冷热{abs(cold):.0f}不足·降级')
            elif elite_exempt:
                r.v26_warnings.append(f'BIG级别·精英豁免(FIFA#{r.hot_team_fifa_rank})·冷热{abs(cold):.0f}保留真过热信号')
    has_bf = r.betfair_cold != 0 or r.betfair_hot_side != ''  # 是否有有效必发数据
    # 🆕 V3.3 P0-2: 必发数据质量评估 (无JSON或fallback→数据不足)
    betfair_weak = not has_bf or getattr(r, '_betfair_from_fallback', True)

    # 提前提取队名 (供交叉验证和东道主检测使用)
    away_team = _extract_away(r.match_name)
    home_team = _extract_home(r.match_name)

    # 🆕 V2.8: 东道主因子检测 (提前至交叉验证之前)
    # 2026世界杯联合主办: 美国、加拿大、墨西哥
    HOST_NATIONS = {'USA': 'co_host', 'Canada': 'co_host', 'Mexico': 'co_host'}
    home_host = HOST_NATIONS.get(home_team, None)
    away_host = HOST_NATIONS.get(away_team, None)
    is_host_match = home_host or away_host

    # 🆕 V3.3 Fix#1: dimension12_books 交叉验证 (庄家盈亏结构分析)
    if has_bf and not betfair_weak and r._bf_raw_odds:
        try:
            from dimension12_books import analyze_books_structure
            bs = analyze_books_structure(
                home_odds=r._bf_raw_odds.get('home', 0) or 2.0,
                draw_odds=r._bf_raw_odds.get('draw', 0) or 3.5,
                away_odds=r._bf_raw_odds.get('away', 0) or 4.0,
                home_volume=r._bf_raw_volumes.get('home', 0),
                draw_volume=r._bf_raw_volumes.get('draw', 0),
                away_volume=r._bf_raw_volumes.get('away', 0),
                home_pnl=r._bf_raw_pnls.get('home', 0),
                draw_pnl=r._bf_raw_pnls.get('draw', 0),
                away_pnl=r._bf_raw_pnls.get('away', 0),
                handicap_direction=r.xls_handicap_direction if hasattr(r, 'xls_handicap_direction') else None,
                strength_gap=gap,
                is_host_nation=is_host_match,
                is_opening_match=(r.match_name and '揭幕' in str(r.match_context) if hasattr(r, 'match_context') else False),
            )
            r.books_structure = {
                'hot_side': bs.hot_side,
                'hot_index': bs.hot_index,
                'is_real_hot': bs.is_real_hot,
                'is_false_hot': bs.is_false_hot,
                'pnl_confidence': bs.pnl_confidence,
                'draw_signal': bs.draw_signal,
                'summary': bs.summary,
            }
            # 交叉验证: 若dimension12与内置判定不一致
            if bs.is_real_hot != is_real_hot and gap != 'extreme':
                # 🆕 V3.35 P0: BIG级别dimension12分歧→弱过热降权
                # 修复前: d12一律覆盖betfair·丢失"热门不胜"保护→6场BIG错误
                # 修复后: d12仅在高置信(热指<15+PnL信>0.8)时覆盖·其余分歧区降权+平局预警
                if gap == 'big' and not bs.is_real_hot:
                    bf_pnl_loss = abs(min(r._bf_raw_pnls.get('home',0), r._bf_raw_pnls.get('away',0)))
                    # 🆕 V4.5 P0: PnL安全格式化
                    _pnl_s = getattr(r, '_bf_pnl_suspicious', False)
                    if _pnl_s or bf_pnl_loss > 1e8:
                        pnl_str = f'>10亿(⚠️单位存疑·原始{bf_pnl_loss/1e4:.0f}万)' if bf_pnl_loss > 1e9 else f'{bf_pnl_loss/1e4:.1f}万(⚠️待核实)'
                    elif bf_pnl_loss >= 1e4:
                        pnl_str = f'{bf_pnl_loss/1e4:.1f}万'
                    else:
                        pnl_str = f'{bf_pnl_loss:.0f}'
                    d12_hot = abs(bs.hot_index)
                    d12_pnl_conf = bs.pnl_confidence if hasattr(bs, 'pnl_confidence') else bs.get('pnl_confidence', 0.5)

                    # 条件1: d12高置信判假过热 → 信任d12, 维持热门胜
                    if d12_hot < 15 and d12_pnl_conf > 0.8:
                        is_real_hot = False
                        r.v26_warnings.append(
                            f'📚 dimension12覆盖: BIG差距·d12高信判假过热'
                            f'(热指{d12_hot:.0f}<15·PnL信{d12_pnl_conf:.1f}>0.8)→热门仍赢'
                        )
                        _ctrace(r, 'dimension12→假过热·维持热门胜', None)
                    # 条件2+3: betfair判热但d12不确认 → 统一分歧降权
                    # 不翻盘(保持热门胜方向), 仅降权×0.8+平局预警
                    else:
                        is_real_hot = False
                        r._big_divergence_weak = True
                        if abs(cold) >= 30 and bf_pnl_loss > 1000000 and d12_hot >= 15:
                            r.v26_warnings.append(
                                f'📚 BIG三方确认但d12分歧: 冷热{cold:+.0f}·d12热指{d12_hot:.0f}·PnL=-{pnl_str}'
                                f'→降权×0.8·平局风险'
                            )
                        else:
                            r.v26_warnings.append(
                                f'⚠️ BIG过热分歧: betfair判热(cold{cold:+.0f}) vs d12判冷(热指{d12_hot:.0f}·PnL信{d12_pnl_conf:.1f})'
                                f'→降权×0.8·平局风险'
                            )
                else:
                    r.v26_warnings.append(
                        f'📚 庄家结构交叉验证: dimension12判定{"真过热" if bs.is_real_hot else "假过热"}'
                        f' vs 内置判定{"真过热" if is_real_hot else "假过热"}'
                        f' → {bs.summary[:80]}'
                    )
            # 平局信号检测
            if bs.draw_signal:
                r.v26_warnings.append(f'📚 庄家盈亏平局信号: 平局PNL突出→平局概率上升')

        except Exception:
            pass

    # 🆕 V3.33: 场外因素 — 伊朗受政治限制·美国境内比赛需当日往返
    # 影响: 无赛前适应+舟车劳顿→体能劣势·对手优势提升
    IRAN_TRAVEL_DISADVANTAGE = True  # 全局开关
    if IRAN_TRAVEL_DISADVANTAGE:
        iran_team = None
        opponent_team = None
        _parts = r.match_name.replace('vs', 'VS').replace('Vs', 'VS').split('VS')
        _hc = _parts[0].strip() if len(_parts) == 2 else ''
        _ac = _parts[-1].strip() if len(_parts) == 2 else ''
        if _hc and '伊朗' in _hc:
            iran_team = _hc; opponent_team = _ac
        elif _ac and '伊朗' in _ac:
            iran_team = _ac; opponent_team = _hc
        if iran_team:
            r.v26_warnings.append(
                f'✈️ 伊朗场外劣势: 美国境内比赛需当日往返·无赛前适应·舟车劳顿→'
                f'{opponent_team}优势+8%')
            # 对手置信度加成 (伊朗体能劣势→对手更易取胜)
            r._iran_travel_boost = True

    # 对手质量检查: 按实际实力判定弱势方(赔率优先), 而非热方对面
    # V3.32fix: 热方≠强方 (弱队被热捧时"热方对面=强队"导致三条件检查错对象)
    # (away_team/home_team 已在交叉验证之前提取)
    home_odds_val = float(getattr(r, '_home_odds', 2.0) or 2.0)
    away_odds_val = float(getattr(r, '_away_odds', 2.0) or 2.0)
    if home_odds_val > 0 and away_odds_val > 0:
        # 赔率低=强队, 赔率高=弱队 → 三条件检查弱队
        if home_odds_val < away_odds_val:
            underdog_team = away_team  # 主队强 → 客队弱
        else:
            underdog_team = home_team  # 客队强 → 主队弱
    else:
        # 回退: 用FIFA排名 (排名大=弱队)
        try:
            from fifa_rank_db import get_team_info
            h_info = get_team_info(home_team) if home_team else {}
            a_info = get_team_info(away_team) if away_team else {}
            h_rank = h_info.get('rank', 50) if h_info else 50
            a_rank = a_info.get('rank', 50) if a_info else 50
            underdog_team = home_team if h_rank > a_rank else away_team
        except Exception:
            underdog_team = away_team  # 最终回退
    if underdog_team:
        r.three_conditions = check_three_conditions(underdog_team, gap)
        r.moderate_threat = check_moderate_opponent(underdog_team, gap, getattr(r, 'hot_team_fifa_rank', 99))

    # 确定共识是否看衰东道主 (用于host discount matrix)
    # (is_host_match/home_host/away_host/HOST_NATIONS 已在交叉验证之前定义)
    if is_host_match:
        host_side = 'home' if home_host else 'away'
        if host_side == 'home':
            host_faded = r.xls_consensus_direction == 'bearish'
            host_backed = r.xls_consensus_direction == 'bullish'
        else:
            host_faded = r.xls_consensus_direction == 'bullish'
            host_backed = r.xls_consensus_direction == 'bearish'
        host_consensus = 'fading_host' if host_faded else ('backing_host' if host_backed else 'back_draw')
        host_gap = getattr(GapLevel, r.gap_level.upper(), None) if r.gap_level else None
        if host_gap:
            host_discount = get_host_discount(
                is_co_host=(home_host == 'co_host' or away_host == 'co_host'),
                gap_level=host_gap,
                consensus_direction=host_consensus,
            )
        else:
            host_discount = {'consensus_mult': 1.0, 'totals_mult': 1.0, 'cover_mult': 1.0}
        # V2.8: 东道主折扣只在我们跟随市场看衰时才降低置信度
        # 如果我们逆市看好东道主 → 这是更强的信号 (历史东道主超常表现)
        host_apply_discount = False
        host_boost = False

    # ── 初始化信号矩阵 ──
    uni_triggered = r.unanimity.get('triggered', False)
    uni_dir = r.unanimity.get('direction', '')
    dc_triggered = r.draw_collapse.get('triggered', False)
    diverge = r.xls_bf_divergence.get('divergence', False)

    # 🆕 V3.16: 裁判调整状态
    ref_status = '无数据'
    if r.referee_result and r.referee_result.get('referee'):
        ref_ca = r.referee_result.get('confidence_adj', 0)
        ref_ou = r.referee_result.get('over_under_adj', 0.0)
        if ref_ca != 0 or abs(ref_ou) > 0.005:
            ref_status = f"已应用 ({ref_ca:+d}%)"
        else:
            ref_status = '无显著调整'
    elif r.referee_result and not r.referee_result.get('referee'):
        ref_status = '⚠️ 数据缺失'

    r.signal_matrix = {
        'XLS共识': f"{r.xls_consensus_pct:+.1f}%→{r.xls_consensus_direction}",
        '赔率趋势': f"主{r.odds_home_chg:+.1f}% 平{r.odds_draw_chg:+.1f}% 客{r.odds_away_chg:+.1f}%",
        '冷热': f"{cold:+.0f}",
        '全票通过': f"{'⚠️ '+uni_dir if uni_triggered else '否'}",
        '平赔暴跌': f"{'🔴 '+r.draw_collapse.get('severity','') if dc_triggered else '否'}",
        'XLS-必发背离': f"{'⚠️ 是' if diverge else '否'}",
        '共识污染': '是' if r.betfair_pollution else '否',
        '穿盘率': f"{r.xls_cover_rate:.0f}%",
        '三条件': f"{r.three_conditions.get('passed','?')}/3 {r.three_conditions.get('fail_reason','')}" if r.three_conditions else 'N/A',
        '裁判调整': ref_status,  # 🆕 V3.16
    }

    # ── 辅助函数: 信号调整置信度 ──
    def apply_signals(base_conf, prediction_type):
        """根据信号矩阵调整置信度"""
        adj = 0
        # 全票通过: 与预测同向→加分, 反向→减分
        if uni_triggered:
            # 🆕 V3.6: CLOSE级别全票通过权重加倍 (共识更可靠)
            boost = int(10 * CONF.close_unanimity_boost) if r.gap_level == 'close' else 10
            if (prediction_type == 'bullish' and uni_dir == 'bullish') or \
               (prediction_type == 'bearish' and uni_dir == 'bearish'):
                adj += boost
                note = f'全票通过强化: {uni_dir}'
                if boost != 10:
                    note += f' (CLOSE×{CONF.close_unanimity_boost})'
                r.v26_warnings.append(note)
            else:
                adj -= boost
                note = f'全票通过反向: {uni_dir} → 诱盘嫌疑'
                if boost != 10:
                    note += f' (CLOSE×{CONF.close_unanimity_boost})'
                r.v26_warnings.append(note)
        # XLS-必发背离: 市场分歧→降级
        if diverge:
            adj -= 15; r.v26_warnings.append('XLS-必发背离: 市场分歧→置信度降级')
        # 🆕 V3.15: 平赔暴跌权重提升 — 跌幅越大·平局风险越高
        if dc_triggered:
            dc_severity = r.draw_collapse.get('severity', 'moderate')
            dc_avg = abs(r.draw_collapse.get('avg_change', 0))
            if dc_severity == 'critical' or dc_avg >= 7:
                dc_adj = 20  # 严重暴跌: 强平局信号
                dc_label = '🔴🔴 严重'
            elif dc_severity == 'strong' or dc_avg >= 5:
                dc_adj = 12
                dc_label = '🔴 强'
            else:
                dc_adj = 7
                dc_label = '🟡'
            adj += dc_adj
            r.v26_warnings.append(f'{dc_label} 平赔暴跌: {r.draw_collapse.get("avg_change",0):.1f}% → 平局风险+{dc_adj}%')
        # 共识污染: 必发不可信
        if r.betfair_pollution:
            adj -= 10; r.v26_warnings.append('共识污染: 必发信号可靠性下降')
        # 大单卖出: 反向信号 (V3.6: 分级·config联动)
        if r.betfair_big_sell:
            vol = r.betfair_big_sell_volume
            cnt = r.betfair_big_sell_count
            max_penalty = int(CONF.big_sell_warning * 100)  # 0.15 → 15
            # 四级: 按总金额分级, 封顶max_penalty
            if vol >= 2_000_000 or cnt >= 8:
                penalty = max_penalty; tier = 'IV (巨额)'
            elif vol >= 500_000 or cnt >= 5:
                penalty = int(max_penalty * 0.67); tier = 'III (大额)'
            elif vol >= 200_000 or cnt >= 3:
                penalty = int(max_penalty * 0.47); tier = 'II (中额)'
            else:
                penalty = int(max_penalty * 0.27); tier = 'I (小额)'
            adj -= penalty
            r.v26_warnings.append(f'🔴 大额卖单({tier}): {cnt}笔·共{vol:,.0f} → 置信度-{penalty}')
        # 🆕 V3.6: 冷热时段分析惩罚 (精英强队豁免·临场热钱是理性追强)
        if r._late_surge and r.hot_team_fifa_rank > CONF.elite_team_max_rank:
            surge_penalty = 12
            adj -= surge_penalty
            r.v26_warnings.append(
                f'🌊 冷热飙升(早期{r._late_surge_early:.0f}→晚期{r._late_surge_late:.0f})·非精英热队·临场热钱反向→信-{surge_penalty}')
        elif r._late_surge:
            r.v26_warnings.append(
                f'📈 冷热上升(早期{r._late_surge_early:.0f}→晚期{r._late_surge_late:.0f})·精英强队·理性追强→不降信')
        elif hasattr(r, '_betfair_trend') and r._betfair_trend in (' surging',):
            if r.hot_team_fifa_rank > CONF.elite_team_max_rank:
                surge_penalty = 6
                adj -= surge_penalty
                r.v26_warnings.append(
                    f'📈 冷热上升(早期{r._late_surge_early:.0f}→晚期{r._late_surge_late:.0f})·趋势走热→信-{surge_penalty}')
            else:
                r.v26_warnings.append(
                    f'📈 冷热上升(早期{r._late_surge_early:.0f}→晚期{r._late_surge_late:.0f})·精英强队→不降信')
        return max(5, min(95, base_conf + adj))

    # ── V3.0 乘法调整链 (P1#5: 加法→乘法·防触顶) ──
    def apply_v29_adjustments(base_conf):
        """V3.0乘法链: 各因子相乘而非相加, 防止10因子叠加触顶"""
        multiplier = 1.0

        # 1. 天气影响 (±4%) → ×(0.96~1.04)
        if r.weather_impact and r.weather_impact.score != 0:
            multiplier *= (1.0 + r.weather_impact.score * 0.008)
            for w in r.weather_impact.warnings[:2]:
                if '理想' not in w:
                    r.v26_warnings.append(f'🌡️ {w}')

        # 2. 战意差 (±10%, V2.13增强) → ×(0.90~1.10)
        if r.match_motivation:
            mot = r.match_motivation
            hm = mot.home_motivation
            am = mot.away_motivation
            if mot.confidence_adjustment != 0:
                multiplier *= (1.0 + mot.confidence_adjustment / 100)
                if abs(mot.differential) >= 3:
                    r.v26_warnings.append(
                        f'⚔️ 战意差{mot.differential:+.0f}/10: '
                        f'{hm.team}({hm.motivation_score:.0f}) vs {am.team}({am.motivation_score:.0f}) → {mot.prediction_bias}'
                    )
            rot_risk = max(hm.rotation_risk, am.rotation_risk)
            if rot_risk > 0.3:
                multiplier *= 0.95
                risk_team = hm.team if hm.rotation_risk > 0.3 else am.team
                r.v26_warnings.append(f'🔄 {risk_team}可能轮换→×0.95')
            if mot.tournament_note and '淘汰赛路径' in mot.tournament_note:
                # 🆕 V3.34: 明确标注哪一方有更优路径·战意方向
                if hm.alt_path_better and not am.alt_path_better:
                    r.v26_warnings.append(f'🔀 {hm.team}当前路径{hm.knockout_opponent}·争第一可获更优淘汰赛路径·战意↑')
                elif am.alt_path_better and not hm.alt_path_better:
                    r.v26_warnings.append(f'🔀 {am.team}当前路径{am.knockout_opponent}·争第一可获更优淘汰赛路径·战意↑')
                else:
                    r.v26_warnings.append(f'🔀 双方淘汰赛路径均非最优·争胜动力均增强')

        # 3. 首发阵容 (仅-15~0%) → ×(0.85~1.00)
        if r.lineup_impact and r.lineup_impact.confidence_adj != 0:
            multiplier *= (1.0 + r.lineup_impact.confidence_adj / 100)
            for a in r.lineup_impact.home_adjustments + r.lineup_impact.away_adjustments:
                r.v26_warnings.append(f'👥 {a}')

        # 3b. 🆕 V3.30→V4.5.1: 伤病影响 (双向差分·方向保护·复用检查阈值)
        if r._injury_impact:
            _inj = r._injury_impact
            _hl = _inj['home']['loss']; _al = _inj['away']['loss']
            if r.betfair_hot_side == 'home':
                _hot_loss, _weak_loss = _hl, _al
            else:
                _hot_loss, _weak_loss = _al, _hl

            _hot_wins = '热门不胜' not in (r.v26_prediction or '')

            # 热方受损→负向 (阈值与 check_injuries() 严格对应)
            if _hot_loss >= 5.0:       _hp = -20
            elif _hot_loss >= 3.0:     _hp = -12
            elif _hot_loss >= 1.5:     _hp = -8
            elif _hot_loss >= 0.5:     _hp = -3
            else:                       _hp = 0

            # 弱方受损→正向补偿 (热门不胜时归零)
            _wb = 0
            if _hot_wins:
                if _weak_loss >= 3.0:      _wb = +5
                elif _weak_loss >= 1.5:    _wb = +3
                elif _weak_loss >= 0.5:    _wb = +1

            _adj = max(-20, min(+8, _hp + _wb))
            # 同步 trace (覆盖 step1 旧值·反映实际 hot_wins)
            _inj['trace'] = {
                'hot_loss': _hot_loss, 'weak_loss': _weak_loss,
                'hot_penalty': _hp, 'weak_bonus': _wb,
                'hot_wins': _hot_wins, 'final_adj': _adj,
            }
            if _adj != 0:
                multiplier *= (1.0 + _adj / 100)
                _ps = f'{_hp:+d}%' if _hp != 0 else '—'
                if _hot_wins:
                    _bs = f'{_wb:+d}%' if _wb != 0 else '—'
                else:
                    _bs = '归零(热门不胜)' if _weak_loss >= 0.5 else '—'
                r.v26_warnings.append(
                    f'🏥 伤病: 热方损{_hot_loss:.1f}({_ps}) + '
                    f'弱方损{_weak_loss:.1f}({_bs}) → 净{_adj:+d}%'
                )

        # 4. 战术优势 (±5%) → ×(0.95~1.05)
        if r.tactical_edge != 0:
            multiplier *= (1.0 + r.tactical_edge * 0.005)
            if abs(r.tactical_edge) >= 4:
                r.v26_warnings.append(
                    f'🎯 战术克制: {r.tactical_edge:+.0f}/10 '
                    f'({r.style_clash_note[:40] if r.style_clash_note else ""})'
                )

        # 5. 教练差距 (±3%) → ×(0.97~1.03)
        if r.coach_impact != 0:
            multiplier *= (1.0 + r.coach_impact / 100)
            if abs(r.coach_impact) >= 2:
                r.v26_warnings.append(f'📋 教练经验差距: ×{1+r.coach_impact/100:.2f}')

        # 6. 比赛时间影响 (±3%) → ×(0.97~1.03)
        if r.time_impact and r.time_impact.overall_adjustment != 0:
            multiplier *= (1.0 + r.time_impact.overall_adjustment / 100)
            for rec in r.time_impact.recommendations[:1]:
                r.v26_warnings.append(f'🕐 {rec}')

        # 7. 🆕 V2.10 近期状态差距 (±6%) → ×(0.94~1.06)
        if r.form_diff and r.form_diff.get('confidence_adj', 0) != 0:
            multiplier *= (1.0 + r.form_diff['confidence_adj'] / 100)
            if abs(r.form_diff.get('confidence_adj', 0)) >= 3:
                note_text = r.form_diff.get('note', '')
                r.v26_warnings.append(f'📈 {note_text}')

        # 8. 🆕 V2.10 历史恩怨 (-3% to +2%) → ×(0.97~1.02)
        if r.h2h_result and r.h2h_result.get('confidence_adj', 0) != 0:
            multiplier *= (1.0 + r.h2h_result['confidence_adj'] / 100)
            for note in r.h2h_result.get('notes', [])[:2]:
                if '上次' not in note:
                    r.v26_warnings.append(f'⚔️ {note[:60]}')

        # 9. 🆕 V2.10 裁判因素 (-2% to +1%) → ×(0.98~1.01)
        if r.referee_result and r.referee_result.get('confidence_adj', 0) != 0:
            multiplier *= (1.0 + r.referee_result['confidence_adj'] / 100)
            notes = r.referee_result.get('notes', [])
            if notes:
                r.v26_warnings.append(f'🟨 {notes[0][:60]}')

        # 10. 🆕 V2.11 市场心理周期 (0~-10%) → ×(1.00~0.90)
        cold_streak = get_cold_streak_factor()
        r.market_psychology = cold_streak
        if cold_streak['cold_chasing']:
            multiplier *= (1.0 + cold_streak['confidence_adj'] / 100)
            r.v26_warnings.append(cold_streak['discount_note'])

        # 11. 🆕 V2.15 XLS跨版本历史趋势 (-5% to +5%) → ×(0.95~1.05)
        if r.xls_trend and r.xls_trend.analyzed:
            # 🆕 V3.34: 共识急剧翻转(>50pp+方向反转)→惩罚而非奖励
            # 乌拉圭: +56→+15→-75(132pp翻转)·赛前误导·实际2-2平局
            cons_change = abs(r.xls_trend.consensus_last - r.xls_trend.consensus_first)
            cons_flipped = (r.xls_trend.consensus_first > 0) != (r.xls_trend.consensus_last > 0)
            if cons_change > 50 and cons_flipped:
                r.v26_warnings.append(
                    f'⚠️ 共识急剧翻转({r.xls_trend.consensus_first:+.0f}→{r.xls_trend.consensus_last:+.0f}·'
                    f'{cons_change:.0f}pp)·信号不可靠→置信度-8')
                multiplier *= 0.92
            elif r.xls_trend.confidence_adjustment != 0:
                multiplier *= (1.0 + r.xls_trend.confidence_adjustment / 100)
            for sig in r.xls_trend.signals:
                r.v26_warnings.append(f'📊 {sig}')

        # 12. 🆕 V3.0 替补深度 (-5% to +5%) → ×(0.95~1.05)
        if analyze_sub_depth and r.team_group_home:
            try:
                sub = analyze_sub_depth(home_team, away_team,
                    r.match_motivation.home_motivation.rotation_risk if r.match_motivation else 0,
                    r.match_motivation.away_motivation.rotation_risk if r.match_motivation else 0)
                if sub.confidence_adj != 0:
                    multiplier *= (1.0 + sub.confidence_adj / 100)
                    for n in sub.notes[:2]:
                        r.v26_warnings.append(f'🔄 {n}')
            except Exception:
                pass

        # 13. 🆕 V3.0 定位球量化 (-3% to +3%) → ×(0.97~1.03)
        if analyze_setpiece:
            try:
                sp = analyze_setpiece(home_team, away_team, r.weather.condition if r.weather else 'clear')
                if sp.confidence_adj != 0:
                    multiplier *= (1.0 + sp.confidence_adj / 100)
                    for n in sp.notes[:1]:
                        r.v26_warnings.append(f'🎯 {n}')
            except Exception:
                pass

        # 14. 🆕 V3.0 超巨里程碑 (0% to +10%) → ×(1.00~1.10)
        if detect_milestones:
            try:
                hm_ms = detect_milestones(home_team, r.match_name)
                am_ms = detect_milestones(away_team, r.match_name)
                ms_boost = hm_ms.get('boost', 0) - am_ms.get('boost', 0)
                if ms_boost != 0:
                    multiplier *= (1.0 + ms_boost / 100)
                    for p in hm_ms.get('players', []) + am_ms.get('players', []):
                        r.v26_warnings.append(f'⭐ {p}')
            except Exception:
                pass

        # 16. 🆕 V3.2→V3.3 中场实力对比 (CLOSE±5%·MOD±3%·BIG±1.5%)
        if gap in ('close', 'moderate', 'big'):
            try:
                from midfield_quality import compare_midfield
                h_cn = r.match_name.split('VS')[0].strip()
                a_cn = r.match_name.split('VS')[-1].strip() if 'VS' in r.match_name else ''
                mf = compare_midfield(h_cn, a_cn)
                r.midfield_comparison = mf
                if mf['confidence_adj'] != 0:
                    # 🆕 V4.2 P1: 差距级权重已移至 team_ratings.GAP_WEIGHTS
                    # 此处不再二次折扣 (消除中场双重调整)
                    weight = 1.0
                    adj = mf['confidence_adj'] * weight
                    multiplier *= (1.0 + adj / 100)
                    hmr = mf['home_rating']
                    amr = mf['away_rating']
                    mf_note = mf['note']
                    level_tag = {'close': '[CLOSE]', 'moderate': '[MOD]', 'big': '[BIG]'}.get(gap, '')
                    r.v26_warnings.append(
                        f'🎮 中场{level_tag}: {h_cn}({hmr:.1f}) vs {a_cn}({amr:.1f}) → {mf_note} '
                        f'(调整{adj:+.1f}%·差距权重已由GAP_WEIGHTS统一处理)'
                    )
            except Exception:
                pass

        # 16b. 🆕 V3.3 Fix#1: dimension12 庄家盈亏结构 → ×(0.92~1.03)
        if r.books_structure:
            try:
                pnl_conf = r.books_structure.get('pnl_confidence', 0)
                if pnl_conf > 0:
                    # 盈亏结构清晰→小幅增强信心; 盈亏结构混乱→小幅减弱
                    pnl_factor = 1.0 + (pnl_conf - 0.5) * 0.06  # ±3%
                    multiplier *= pnl_factor
                if r.books_structure.get('draw_signal'):
                    multiplier *= 0.97  # 平局信号→增加不确定性
                    _ctrace(r, 'dimension12→平局信号·×0.97', None)
            except Exception:
                pass

        # 17. 🆕 V3.3 P2-8: 淘汰赛特殊规则 (平局倾向+15%·进球衰减15%)
        try:
            from knockout_motivation import calculate_knockout_motivation
            ko = calculate_knockout_motivation(r.match_name)
            if ko['is_knockout']:
                multiplier *= 0.95  # 淘汰赛不确定性增加→置信度-5%
                for note in ko['notes']:
                    r.v26_warnings.append(note)
        except Exception:
            pass

        # 18. 🆕 V3.3 P2-9: 纪律风险 (红黄牌风险→增加不确定性)
        try:
            from discipline_risk import analyze_discipline_risk
            dr = analyze_discipline_risk(r.match_name, home_team, away_team)
            if dr.confidence_adj != 0:
                multiplier *= (1.0 + dr.confidence_adj / 100)
                for note in dr.notes[:2]:
                    r.v26_warnings.append(note)
        except Exception:
            pass

        # 19. 🆕 V3.41: 诱盘检测 (-15% to +5%)
        if r.trap_odds and r.trap_odds.confidence_adj != 0:
            multiplier *= (1.0 + r.trap_odds.confidence_adj / 100)

        # V3.0 乘法链最终输出
        result = base_conf * multiplier
        return max(int(CONF.confidence_floor), min(int(CONF.confidence_ceiling), int(result)))

    # ── 比分预测 (V2.8: 集成gap_level) ──
    def predict_score(is_home_strong, cover_rate, totals_line, gap_level='moderate'):
        """基于穿盘率+大小球+实力差距预测比分"""
        if not totals_line:
            totals_line = 2.5
        goals = round(totals_line)
        # 基础margin
        if cover_rate < 30:
            margin = 1
        elif cover_rate < 50:
            margin = 1 if goals <= 2 else 2
        else:
            margin = 2 if goals >= 3 else 1
        # 🆕 V2.8: gap_level调节margin
        if gap_level == 'extreme':
            margin += 2
        elif gap_level == 'big':
            margin += 1
        elif gap_level == 'close':
            margin = max(1, margin - 1)  # CLOSE比赛差距小
        if is_home_strong:
            if margin >= 3:
                return f'{margin}-0 / {margin+1}-0'
            return f'{margin}-0 / {margin+1}-0' if goals <= 2 else f'{margin+1}-0 / {margin+1}-1'
        else:
            if margin >= 3:
                return f'0-{margin} / 1-{margin+1}'
            return f'0-{margin} / 1-{margin+1}' if goals <= 2 else f'1-{margin} / 1-{margin+1}'

    # ══════════════════════════════════════════
    #  V2.7 核心规则
    # ══════════════════════════════════════════

    # ── 无必发数据降级 ──
    if not has_bf:
        if gap in ('extreme', 'big'):
            r.v26_rule = f'{gap.upper()} + 无必发 → 跳过预测'
            r.v26_prediction = '⚠️ 不预测 (缺少必发数据)'
            r.v26_confidence = 0
            r.v26_warnings.append('无必发数据: BIG/EXTREME风险过高·强制跳过')
            _build_structured(r); return
        else:
            r.v26_warnings.append('无必发数据: 置信度-15%')

    # ── EXTREME ──
    if gap == 'extreme':
        # 🆕 V3.42: 碾压指数三级体系 — 真碾压(≥0.85)/准碾压(0.80-0.85)/真EXTREME(≥1.0)
        try:
            from v24_optimization import classify_strength_gap
            _rg = abs(getattr(r, 'fifa_rank_gap', 60))
            _vr = getattr(r, 'squad_value_ratio', 20)
            _oi = (_rg / 60.0 * 0.6) + (_vr / 25.0 * 0.4)
        except Exception:
            _oi = 0.9
        if _oi < 1.0:
            if _oi >= CONF.crush_true_threshold:
                # 🆕 V3.42: 真碾压(0.85-1.0) → 跳过泊松·实力碾压
                r.v26_rule = 'EXTREME + 碾压指数 → 实力碾压·强队胜'
                r.v26_prediction = '热门胜 (实力碾压·真EXTREME)'
                r.v26_confidence = 70
                _ctrace(r, '真碾压·直设70%')
                r.gap_level = 'extreme'
                r.v26_warnings.append(f'⚡ 碾压指数{_oi:.2f}≥{CONF.crush_true_threshold}→真碾压·跳过泊松直接预测')
                _predict_totals(r); _build_structured(r); return
            else:
                # 🆕 V3.42: 准EXTREME带(0.80-0.85) → 不跳过泊松·走BIG路径+强制熔断
                r.v26_warnings.append(
                    f'🆕 碾压指数{_oi:.2f}∈[{CONF.crush_near_lower},{CONF.crush_near_upper})→'
                    f'准EXTREME·不跳过泊松·走BIG路径+熔断检测'
                )
                gap = 'big'  # 降级为BIG处理·不return·继续走下方BIG路径
                # 标记准EXTREME以便BIG路径识别
                r._near_extreme = True
        else:
            r.v26_rule = 'EXTREME → 强制回避·不预测'
            r.v26_prediction = '⚠️ 不预测 (EXTREME: 0-0↔7-1随机)'
            r.v26_confidence = 0
            r.v26_warnings.append('EXTREME gap: 所有信号降权至0%·结果完全随机')
            _predict_totals(r); _build_structured(r); return

    # 🆕 V3.2: 大小球预测 (所有非EXTREME比赛)
    _predict_totals(r)

    # ── CLOSE ──
    if gap == 'close':
        if is_real_hot:
            # 🆕 V3.3 P1-4: CLOSE精英例外 — 顶级强队温和过热→实力碾压
            if r.hot_team_fifa_rank <= CONF.close_elite_rank_threshold and abs(cold) < CONF.close_elite_cold_max:
                r.v26_rule = 'CLOSE + 真过热 + 精英队 → 实力碾压(精英例外)'
                r.v26_prediction = '热门胜 (实力碾压·精英例外)'
                base_conf = 70
                r.v26_warnings.append(
                    f'精英队(FIFA#{r.hot_team_fifa_rank}≤{CONF.close_elite_rank_threshold})·'
                    f'温和过热(|cold|={abs(cold):.0f}<{CONF.close_elite_cold_max:.0f})→'
                    f'CLOSE精英例外·实力碾压覆盖'
                )
            else:
                # 🆕 V3.7: CLOSE级别实力阈值豁免
                strength_override_close = False
                try:
                    from midfield_quality import MIDFIELD_RATING as _MR2
                    _mpc = r.match_name.split('VS')
                    hot_tc = _mpc[0].strip() if r.betfair_hot_side == 'home' else _mpc[-1].strip()
                    opp_tc = _mpc[-1].strip() if r.betfair_hot_side == 'home' else _mpc[0].strip()
                    mf_hot_c = _MR2.get(hot_tc, 5.0); mf_opp_c = _MR2.get(opp_tc, 5.0)
                    mf_gap_c = abs(mf_hot_c - mf_opp_c)
                    from opponent_db import _count_defensive_strength
                    hot_def_c = _count_defensive_strength(hot_tc)
                    opp_def_c = _count_defensive_strength(opp_tc)
                    def_gap_c = hot_def_c - opp_def_c
                    import opponent_db as _odb2
                    _, _, atk_hot_c, _, _ = _odb2._count_attacking_threat(hot_tc, 'close')
                    _, _, atk_opp_c, _, _ = _odb2._count_attacking_threat(opp_tc, 'close')
                    atk_gap_c = atk_hot_c - atk_opp_c
                    if (mf_gap_c > 3.0 and def_gap_c > 4.0) or (atk_gap_c > 4.0 and def_gap_c >= 3.0):
                        strength_override_close = True
                        r.v26_rule = 'CLOSE + 真过热 + 实力阈值豁免 → 热门仍赢'
                        r.v26_prediction = '热门胜 (实力碾压·过热为理性热度)'
                        base_conf = 72
                        r.v26_warnings.append(f'🏆 实力豁免: 中场{mf_gap_c:.1f}/攻击{atk_gap_c:.1f}/防线{def_gap_c:.1f}→推翻默认热门不胜')
                except Exception:
                    pass
                if not strength_override_close:
                    # 🆕 V3.43: 概率偏移替代硬切
                    r._heat_shift = _apply_heat_probability_shift(r, 'close', cold, True)
                    shift_fav = r._heat_shift['favorite']  # 负数
                    # 基础热门胜率 ≈ 100-85=15%(热门不胜)→偏移后判断
                    # 仅极端热度(|cold|≥50)或大偏移(>12pp)才翻转方向
                    if abs(cold) >= 50 or abs(shift_fav) > 12:
                        r.v26_rule = 'CLOSE + 真过热(极端) → 热门不胜'
                        r.v26_prediction = '⚠️ 热门不胜 (极端热度)'
                        base_conf = 65
                    else:
                        r.v26_rule = 'CLOSE + 真过热(温和) → 热门胜·热度调整'
                        r.v26_prediction = '热门胜 (热度调整·CLOSE)'
                        base_conf = 60 + int(shift_fav)  # 下调置信度
            # 🆕 V3.4: CLOSE防线检查
            try:
                home_t = r.match_name.split('VS')[0].strip()
                away_t = r.match_name.split('VS')[-1].strip() if 'VS' in r.match_name else ''
                hot_t = home_t if r.betfair_hot_side == 'home' else away_t
                opp_t = away_t if r.betfair_hot_side == 'home' else home_t
                from opponent_db import _count_defensive_strength
                hot_def = _count_defensive_strength(hot_t)
                opp_def = _count_defensive_strength(opp_t)
                if hot_def < 1.0 and opp_def >= 2.0:
                    base_conf -= 8
                    r.v26_warnings.append(f'🛡️ 热方防线薄弱(def={hot_def:.1f})vs对手防线强(def={opp_def:.1f})·降信')
                elif hot_def >= 3.0 and opp_def < 1.0:
                    base_conf += 5
                    r.v26_warnings.append(f'🛡️ 热方防线稳固(def={hot_def:.1f})·对手防线弱(def={opp_def:.1f})·升信')
            except Exception:
                pass
            r.score_prediction = predict_score_from_report(r)
            r.v26_score_predictions = [format_score_output_compact(r.score_prediction)]
        else:
            r.v26_rule = 'CLOSE: 按共识方向预测'
            is_home = r.xls_consensus_direction == 'bullish'
            r.v26_prediction = '主胜' if is_home else ('客胜' if r.xls_consensus_direction == 'bearish' else '平局倾向')
            base_conf = 75
            # 🆕 V3.3 P1-5: CLOSE无过热也生成比分预测
            r.score_prediction = predict_score_from_report(r)
            r.v26_score_predictions = [format_score_output_compact(r.score_prediction)]
        # V2.8: 东道主因子调整置信度
        # 关键: 判断模型预测是否看衰东道主
        if is_host_match and host_side == 'home' and host_faded:
            host_mult = host_discount.get('consensus_mult', 1.0)
            # 判断模型预测方向: 看衰东道主(预测主队不胜/客胜) vs 看好东道主(预测主胜)
            pred_fades_host = ('热门不胜' in r.v26_prediction or '客胜' in r.v26_prediction or '主场不胜' in r.v26_prediction)
            pred_backs_host = ('热门胜' in r.v26_prediction or '主胜' in r.v26_prediction or '热门仍赢' in r.v26_prediction)
            if pred_fades_host:
                # 模型跟随市场看衰东道主 → 历史东道主常超预期，降置信度
                base_conf = int(base_conf * host_mult)
                r.v26_warnings.append(f'🏠 东道主看衰折扣: 市场+模型一致看衰·但东道主常超预期·置信度×{host_mult:.0%}')
            elif pred_backs_host:
                # 模型逆市看好东道主 → 东道主溢价强化信号
                boost = 1.0 + (1.0 - host_mult) * 0.5  # half the discount as boost
                base_conf = min(95, int(base_conf * boost))
                r.v26_warnings.append(f'🏠 东道主逆市信号: 市场看衰但模型看好→东道主溢价+{int((boost-1)*100)}%')
        _ctrace(r, '基础值', base_conf)
        base_conf = apply_v29_adjustments(base_conf)
        _ctrace(r, '乘法链后', base_conf)
        raw_conf = apply_signals(base_conf, r.xls_consensus_direction)
        _ctrace(r, '信号调整后', raw_conf)
        r.v26_confidence, cal_note = calibrate_confidence(raw_conf)
        _ctrace(r, 'Bayes校准后')
        if '📐' in cal_note:
            r.v26_warnings.append(cal_note)
        _apply_high_confidence_penalty(r)
        # 🆕 V3.13: 金三角约束 — 置信度>75%需三信号齐备
        _uni_triggered = r.unanimity.get('triggered', False) if r.unanimity else False
        if r.v26_confidence > 75 and not (_uni_triggered and abs(cold) <= 35 and r.xls_cover_rate >= 50):
            r.v26_confidence = 75
            r.v26_warnings.append('🔺 金三角约束: 缺全票通过/低冷热/高穿盘→置信度上限75%')
        # 🆕 V3.19: 冷热模糊带惩罚 — 临界值(18-22)降信10%
        if getattr(r, '_near_threshold', False):
            r.v26_confidence = max(5, r.v26_confidence - 10)
        # 🆕 V3.3 P0-2: 无必发数据置信度限制
        if betfair_weak and r.v26_confidence > CONF.no_betfair_confidence_cap:
            r.v26_confidence = int(CONF.no_betfair_confidence_cap)
            r.v26_warnings.append('⚠️ 无必发数据·置信度受限(上限65%)')
        _build_structured(r); return

    # ── MODERATE ──
    if gap == 'moderate':
        # 🆕 V3.2: 顶级强队 + 温和过热 → 精英例外覆盖 (市场理性定价)
        if is_real_hot and r.hot_team_fifa_rank <= CONF.elite_team_max_rank and abs(cold) < CONF.elite_moderate_cold_max:
            r.v26_rule = 'MOD + 真过热 → 默认热门不胜 | ⚠️ FIFA精英例外覆盖 → 热门胜'
            r.v26_prediction = '热门胜 (精英例外·过热覆盖)'
            base_conf = 70
            r.v26_warnings.append(f'顶级强队(FIFA#{r.hot_team_fifa_rank})·温和过热(|cold|={abs(cold):.0f}<{CONF.elite_moderate_cold_max:.0f})→实力碾压覆盖')
        elif is_real_hot and r.moderate_threat:
            if r.moderate_threat.get('has_goal_threat'):
                # 🆕 V3.9: 实力优先 — 攻击差>4+防线差>2.5时冷热惩罚减半
                mod_flip = False
                try:
                    from opponent_db import _count_attacking_threat as _catv39, _count_defensive_strength as _defv39
                    _mp39 = r.match_name.split('VS')
                    _ht39 = _mp39[0].strip() if r.betfair_hot_side == 'home' else _mp39[-1].strip()
                    _ot39 = _mp39[-1].strip() if r.betfair_hot_side == 'home' else _mp39[0].strip()
                    _, _, _atk_h, _, _ = _catv39(_ht39, 'moderate')
                    _, _, _atk_o, _, _ = _catv39(_ot39, 'moderate')
                    _atk_gap = _atk_h - _atk_o
                    _def_gap = _defv39(_ht39) - _defv39(_ot39)
                    if _atk_gap >= 3.5 and _def_gap >= 2.0 and _atk_o >= 3.5:
                        # V3.11: 软化阈值(>4.0→≥3.5·>2.5→≥2.0)降低边界脆弱性
                        # 仅当对手也有真实攻击力(thr≥3.5)时才豁免冷热惩罚
                        mod_flip = True
                        r.v26_rule = 'MOD + 实力优先 → 热门仍赢 (冷热折扣减半)'
                        r.v26_prediction = '热门胜 (实力优先·过热折扣减半)'
                        base_conf = 68
                        r.v26_warnings.append(f'⚡ 实力优先: 攻击差{_atk_gap:.1f}>4.0+防线差{_def_gap:.1f}>2.5→冷热惩罚减半·推翻默认热门不胜')
                except Exception:
                    pass
                if not mod_flip:
                    # 🆕 V3.43: 概率偏移替代硬切
                    r._heat_shift = _apply_heat_probability_shift(r, 'moderate', cold, True)
                    shift_fav = r._heat_shift['favorite']
                    if abs(cold) >= 50 or abs(shift_fav) > 14:
                        r.v26_rule = 'MOD + 真过热(极端) + 顶级攻击手 → 热门不胜'
                        r.v26_prediction = '⚠️ 热门不胜 (极端热度)'
                        base_conf = 55
                    else:
                        r.v26_rule = 'MOD + 真过热(温和) + 顶级攻击手 → 热门胜·热度调整'
                        r.v26_prediction = '热门胜 (热度调整·MOD)'
                        base_conf = 58 + int(shift_fav)
                r.v26_warnings.append(f"对手: {', '.join(r.moderate_threat.get('top_players', []))}")
            else:
                # 🆕 V3.5: 防线-攻击对比·对手防守强时翻转预测
                try:
                    home_t = r.match_name.split('VS')[0].strip()
                    away_t = r.match_name.split('VS')[-1].strip() if 'VS' in r.match_name else ''
                    hot_t = home_t if r.betfair_hot_side == 'home' else away_t
                    opp_t = away_t if r.betfair_hot_side == 'home' else home_t
                    from opponent_db import _count_attacking_threat, _count_defensive_strength
                    hfw, hmf, hthreat, _, _ = _count_attacking_threat(hot_t, r.gap_level)
                    hot_def = _count_defensive_strength(hot_t)
                    opp_def = _count_defensive_strength(opp_t)
                    # V3.6: 防线翻盘检测 (ratio≥0.78 + 无prime-age精英FW)
                    ratio = opp_def / hthreat if hthreat > 0 else 0
                    # 检测热门是否有prime-age精英FW (>22岁·≥25M·top5)
                    from opponent_db import opponent_quality as _oq
                    _hot_data = _oq(hot_t)
                    has_prime_fw = False
                    for p in _hot_data.get('players', []):
                        if (isinstance(p, dict) and p.get('top5') and p.get('pos') == 'FW'
                            and p.get('value_m', 0) >= 35
                            and (p.get('age') or 99) > 22):
                            has_prime_fw = True
                            break
                    # 触发: 防线接近攻击(ratio≥0.78) + 无prime精英FW + 非极端(<1.2)
                    def_upset = (ratio >= 0.78 and ratio < 1.4 and not has_prime_fw
                                 and 2.5 <= hthreat < 5.0)
                except Exception:
                    hthreat = 5.0; opp_def = 0; def_upset = False; ratio = 0

                if def_upset:
                    r.v26_rule = 'MOD + 真过热 + 对手防线强 + 热方无prime精英 → 热门不胜'
                    r.v26_prediction = '⚠️ 热门不胜'
                    base_conf = 55
                    r.v26_warnings.append(f'🛡️ 对手防线(def={opp_def:.1f})接近热方攻击(thr={hthreat:.1f}·ratio={ratio:.2f})·热方无prime精英FW→翻盘风险')
                else:
                    r.v26_rule = 'MOD + 真过热 + 无进攻威胁 → 热门仍赢'
                    r.v26_prediction = '热门胜'
                    base_conf = 65
                # V3.4: 热方攻击+防线检查
                try:
                    if hthreat < 1.5:
                        base_conf -= 10
                        r.v26_warnings.append(f'热方攻击不足(threat={hthreat:.1f})·降信')
                    elif hfw < 1:
                        base_conf -= 5
                        r.v26_warnings.append(f'热方无正印前锋(FW={hfw})·降信')
                    if hot_def < 1.0 and opp_def >= 2.0:
                        base_conf -= 5
                        r.v26_warnings.append(f'🛡️ 热方防线薄弱(def={hot_def:.1f})vs对手防线强(def={opp_def:.1f})')
                    elif hot_def >= 3.0 and opp_def < 1.0:
                        base_conf += 3
                        r.v26_warnings.append(f'🛡️ 热方防线稳固(def={hot_def:.1f})·升信')
                except Exception:
                    pass
                # 🆕 V4.5 P1: 穿盘率判断 — 标注来源(竞彩让球指数)
                if r.xls_cover_rate > 0 and r.xls_cover_rate < 30:  # V3.4: 35→30
                    r.v26_prediction += '·不穿盘(竞彩)'
                    r.v26_warnings.append(f'竞彩穿盘率仅{r.xls_cover_rate:.0f}%(让1.0球·需赢2球) → 大概率不穿盘')
                elif r.xls_cover_rate >= 50:
                    r.v26_prediction += '·可能穿盘(竞彩)'
        elif is_real_hot:
            r.v26_rule = 'MOD + 真过热(温和) → 热门胜·热度调整'
            r._heat_shift = _apply_heat_probability_shift(r, 'moderate', cold, True)
            r.v26_prediction = '热门胜 (热度调整·MOD)'
            base_conf = 55 + int(r._heat_shift['favorite'])
        else:
            # 🆕 V4.6.1: 共识-基本面交叉矩阵
            # 共识幅度
            cons_pct = abs(getattr(r, 'xls_consensus_pct', 0) or 0)
            if cons_pct >= CONF.consensus_strong_threshold:
                cons_strength = 'strong'
            elif cons_pct >= CONF.consensus_weak_threshold:
                cons_strength = 'moderate'
            else:
                cons_strength = 'weak'

            # 基本面强度 = (市场隐含 + 市场隐含) / 2 (赛前无泊松·用市场隐含代理)
            # 🆕 从XLS欧赔估算市场隐含胜率
            try:
                s = getattr(r, 'xls_summary', {}) or {}
                h_odds = float(s.get('home_avg', 0) or 0)
                d_odds = float(s.get('draw_avg', 0) or 0)
                a_odds = float(s.get('away_avg', 0) or 0)
                if h_odds > 1 and d_odds > 1 and a_odds > 1:
                    total_inv = 1/h_odds + 1/d_odds + 1/a_odds
                    market_implied = (1/h_odds) / total_inv * 100  # 主胜隐含概率%
                    # 客胜倾向场景: 取较强一方的概率
                    away_implied = (1/a_odds) / total_inv * 100
                    fundamental_strength = max(market_implied, away_implied)
                else:
                    fundamental_strength = 50  # fallback
            except Exception:
                fundamental_strength = 50

            if fundamental_strength >= CONF.fundamental_strong_threshold:
                fund_strength = 'strong'
            elif fundamental_strength >= CONF.fundamental_weak_threshold:
                fund_strength = 'moderate'
            else:
                fund_strength = 'weak'

            # 交叉矩阵
            if cons_strength == 'weak':
                # weak共识 → 回归实力
                r.v26_rule = f'MOD: 弱共识({cons_pct:.0f}%)→回归实力'
                r.v26_prediction = '热门胜'
                base_conf = 65
            elif cons_strength == 'moderate' and fund_strength == 'strong':
                # 基本面碾压 → 覆盖共识
                r.v26_rule = f'MOD: 共识({cons_pct:.0f}%)弱于基本面({fundamental_strength:.0f}%)→回归实力'
                r.v26_prediction = '热门胜'
                base_conf = 60
            elif cons_strength == 'strong' and fund_strength == 'strong':
                # 三方分歧
                r.v26_rule = f'MOD: 强共识({cons_pct:.0f}%)vs强基本面({fundamental_strength:.0f}%)→无明确方向'
                r.v26_prediction = '热门胜 (三方分歧·低信)'
                base_conf = 45
            elif cons_strength == 'strong' and fund_strength == 'weak':
                # 共识主导
                r.v26_rule = f'MOD: 强共识({cons_pct:.0f}%)→按共识'
                r.v26_prediction = '热门胜' if r.xls_consensus_direction in ('bullish', 'neutral') else '客胜倾向'
                base_conf = 65
            else:
                # moderate+moderate / strong+moderate → 按共识·降信
                conf_penalty = -10 if cons_strength == 'moderate' else -5
                r.v26_rule = f'MOD: 共识({cons_pct:.0f}%)·基本面({fundamental_strength:.0f}%)→按共识{conf_penalty:+d}'
                r.v26_prediction = '热门胜' if r.xls_consensus_direction in ('bullish', 'neutral') else '客胜倾向'
                base_conf = 70 + conf_penalty
                r.v26_warnings.append(
                    f'📊 共识质量: {cons_strength}共识+{fund_strength}基本面→按共识方向·降信{conf_penalty:+d}%'
                )

            rule_brief = r.v26_rule.split(':')[-1].strip() if ':' in r.v26_rule else r.v26_rule
            r.v26_warnings.append(
                f'📊 共识({cons_pct:.0f}%·{cons_strength})×基本面({fundamental_strength:.0f}%·{fund_strength}) → {rule_brief}'
            )
        # V2.8: 东道主因子调整置信度
        if is_host_match and host_side == 'home' and host_faded:
            host_mult = host_discount.get('consensus_mult', 1.0)
            pred_fades_host = ('热门不胜' in r.v26_prediction or '客胜' in r.v26_prediction)
            pred_backs_host = ('热门胜' in r.v26_prediction or '主胜' in r.v26_prediction or '热门仍赢' in r.v26_prediction)
            if pred_fades_host:
                base_conf = int(base_conf * host_mult)
                r.v26_warnings.append(f'🏠 东道主看衰折扣: 市场+模型一致看衰·置信度×{host_mult:.0%}')
            elif pred_backs_host:
                boost = 1.0 + (1.0 - host_mult) * 0.5
                base_conf = min(95, int(base_conf * boost))
                r.v26_warnings.append(f'🏠 东道主逆市信号: 市场看衰但模型看好→东道主溢价+{int((boost-1)*100)}%')
        _ctrace(r, '基础值', base_conf)
        base_conf = apply_v29_adjustments(base_conf)
        _ctrace(r, '乘法链后', base_conf)
        raw_conf = apply_signals(base_conf, r.xls_consensus_direction)
        _ctrace(r, '信号调整后', raw_conf)
        r.v26_confidence, cal_note = calibrate_confidence(raw_conf)
        _ctrace(r, 'Bayes校准后')
        if '📐' in cal_note:
            r.v26_warnings.append(cal_note)
        _apply_high_confidence_penalty(r)
        # 🆕 V3.13: 金三角约束 — 置信度>75%需三信号齐备
        _uni_triggered = r.unanimity.get('triggered', False) if r.unanimity else False
        if r.v26_confidence > 75 and not (_uni_triggered and abs(cold) <= 35 and r.xls_cover_rate >= 50):
            r.v26_confidence = 75
            r.v26_warnings.append('🔺 金三角约束: 缺全票通过/低冷热/高穿盘→置信度上限75%')
        # 🆕 V3.19: 冷热模糊带惩罚 — 临界值(18-22)降信10%
        if getattr(r, '_near_threshold', False):
            r.v26_confidence = max(5, r.v26_confidence - 10)
        # 🆕 V3.3 P0-2: 无必发数据置信度限制
        if betfair_weak and r.v26_confidence > CONF.no_betfair_confidence_cap:
            r.v26_confidence = int(CONF.no_betfair_confidence_cap)
            r.v26_warnings.append('⚠️ 无必发数据·置信度受限(上限65%)')
        r.score_prediction = predict_score_from_report(r)
        r.v26_score_predictions = [format_score_output_compact(r.score_prediction)]
        _build_structured(r); return

    # ── BIG ──
    if gap == 'big':
        hot_side = r.betfair_hot_side
        rank_gap = r.fifa_rank_gap

        # 🆕 V3.32fix: BIG差距dimension12否定betfair过热 → 实力碾压
        # dimension12用实际成交量vs概率计算热度, 可能与betfair cold严重背离
        # 当dimension12不确认真过热时, betfair热度虚高→降级处理
        dim12_no_real_hot = (r.books_structure and
                             not r.books_structure.get('is_real_hot', False))
        if dim12_no_real_hot and not is_real_hot:
            r.v26_rule = 'BIG + 庄家结构无过热 → 热度虚高·实力优先'
            r.v26_prediction = '热门胜'
            base_conf = 60
            # 🆕 V3.35: BIG过热分歧降权 — betfair判热 vs d12判冷 → ×0.8+平局预警
            if getattr(r, '_big_divergence_weak', False):
                base_conf = int(base_conf * 0.8)  # 60→48
                r.v26_prediction = '热门胜 (过热分歧·平局风险)'
                r.v26_warnings.append('⚠️ BIG过热分歧: 降权至×0.8·平局风险不可忽视')
                _ctrace(r, 'dimension12分歧→降权×0.8', base_conf)
            else:
                r.v26_warnings.append('📚 庄家结构: betfair热度虚高·dimension12否定→热门胜')
        elif is_real_hot:
            # 🆕 V3.2: 顶级强队 + 温和过热 → 实力碾压 (市场理性定价)
            # V3.5: BIG级别额外检查对手是否有精英攻击手 (防止巴西/比利时过度触发)
            big_elite_ok = True
            if gap == 'big':
                has_elite_attacker = False
                for s in (r.three_conditions.get('scorers', []) if r.three_conditions else []):
                    for part in s.split('/'):
                        if part.startswith('Euro') and 'M' in part:
                            try:
                                v = float(part.replace('Euro','').replace('M','').replace(')','').strip())
                                is_fw = 'FW' in s
                                if is_fw and v >= 35: has_elite_attacker = True  # V3.5: 真正精英FW (>=35M)
                                if not is_fw and v >= 50: has_elite_attacker = True  # V3.5: 精英MF (>=50M)
                            except: pass
                if has_elite_attacker:
                    big_elite_ok = False
                    r.v26_warnings.append(f'BIG精英例外被拦截: 对手有精英攻击手(FW≥20M或MF≥40M)')
            if r.hot_team_fifa_rank <= CONF.elite_team_max_rank and abs(cold) < CONF.elite_moderate_cold_max and big_elite_ok:
                r.v26_rule = 'BIG + 真过热 + 顶级强队 → 实力碾压'
                r.v26_prediction = '热门胜 (实力碾压)'
                base_conf = 70
                r.v26_warnings.append(f'顶级强队(FIFA#{r.hot_team_fifa_rank})·温和过热(|cold|={abs(cold):.0f}<{CONF.elite_moderate_cold_max:.0f})→实力碾压覆盖')
            elif r.three_conditions and r.three_conditions.get('all_pass'):
                # 🆕 V3.3: 非精英热队+三条件全过 → 降级 (伊朗36>35降级·墨西哥15/苏格兰35保留)
                if r.hot_team_fifa_rank > 35:
                    # V3.6: 非精英降级前检查攻击力 (苏格兰#42·thr=3.9应保留)
                    _parts = r.match_name.split('VS')
                    _hot_t = _parts[0].strip() if r.betfair_hot_side == 'home' else _parts[-1].strip()
                    from opponent_db import _count_attacking_threat
                    hfw2, hmf2, hthreat2, _, _ = _count_attacking_threat(_hot_t, 'big')
                    is_hot_host2 = (r.betfair_hot_side == 'home' and home_host) or \
                                   (r.betfair_hot_side == 'away' and away_host)
                    if is_hot_host2 or hthreat2 >= 3.5:
                        # 东道主 或 攻击充分 → 不降级
                        r.v26_rule = 'BIG + 真过热 → 三条件全满足·热门仍赢'
                        r.v26_prediction = '热门仍赢 (三条件全满足)'
                        base_conf = 65
                        r.v26_warnings.append(
                            f'热方FIFA#{r.hot_team_fifa_rank}>35但攻击充分(thr={hthreat2:.1f})→不降级'
                        )
                    elif hthreat2 < 1.5:
                        r.v26_rule = 'BIG + 真过热 + 三条件全满足 + 热队非精英 → 降级'
                        r.v26_prediction = '⚠️ 攻击枯竭·冷门预警 (三条件全过+非精英)'
                        base_conf = 40
                        r.v26_warnings.append(f'热方攻击枯竭(thr={hthreat2:.1f}<1.5)·破门无望→冷门高危')
                    else:
                        r.v26_rule = 'BIG + 真过热 + 三条件全满足 + 热队非精英 → 降级'
                        r.v26_prediction = '⚠️ 热门可能不胜 (三条件全过但热队非精英)'
                        base_conf = 55
                        r.v26_warnings.append(
                            f'三条件全满足但热方FIFA#{r.hot_team_fifa_rank}>35非精英→降级为\"热门可能不胜\"'
                        )
                else:
                    # V3.5: 热门攻击力检查 — 即使三条件全过，攻击太弱也无法稳赢
                    _parts = r.match_name.split('VS')
                    _hot_t = _parts[0].strip() if r.betfair_hot_side == 'home' else _parts[-1].strip()
                    from opponent_db import _count_attacking_threat
                    hfw, hmf, hthreat, _, _ = _count_attacking_threat(_hot_t, 'big')
                    if hthreat <= 3.5:  # V3.6: 攻击不足·但热门精英攻击手豁免
                        # 检查热门自身是否有FW≥25M或MF≥40M(如哥伦比亚Diaz€70M)
                        _parts = r.match_name.split('VS')
                        _hot_t2 = _parts[0].strip() if r.betfair_hot_side == 'home' else _parts[-1].strip()
                        hfw2, hmf2, hthreat2, hscorers, _ = _count_attacking_threat(_hot_t2, 'big')
                        has_elite = False
                        for s in hscorers:
                            if 'FW' in s and 'ex-5' not in s:  # only top5 FW, not ex-5 (Nunez in Saudi)
                                for part in s.split('/'):
                                    if part.startswith('Euro') and 'M' in part:
                                        try:
                                            v = float(part.replace('Euro','').replace('M','').replace(')','').strip())
                                            if v >= 25: has_elite = True
                                        except: pass
                        # V3.6: 东道主豁免 (墨西哥主场·纸面攻击弱但主场优势)
                        is_hot_host = (r.betfair_hot_side == 'home' and home_host) or \
                                      (r.betfair_hot_side == 'away' and away_host)
                        if is_hot_host:
                            r.v26_rule = 'BIG + 真过热 → 三条件全满足·热门仍赢 (东道主)'
                            r.v26_prediction = '热门仍赢 (三条件全满足·东道主)'
                            base_conf = 65
                            r.v26_warnings.append(f'🏟️ 东道主豁免: 攻击纸面弱(thr={hthreat:.1f})但主场优势')
                        elif not has_elite:
                            r.v26_rule = 'BIG + 真过热 + 三条件全满足 + 热方攻击不足 → 平局风险'
                            r.v26_prediction = '⚠️ 攻击不足·平局风险 (三条件全过)'
                            base_conf = 50
                            r.v26_warnings.append(f'热方攻击不足(thr={hthreat:.1f}≤3.5)·无精英攻击手→平局/冷门')
                        else:
                            r.v26_rule = 'BIG + 真过热 → 三条件全满足·热门仍赢'
                            r.v26_prediction = '热门仍赢 (三条件全满足)'
                            base_conf = 65
                            r.v26_warnings.append(f'热方攻击偏弱(thr={hthreat:.1f})但精英坐镇→仍可信')
                    else:
                        r.v26_rule = 'BIG + 真过热 → 三条件全满足·热门仍赢'
                        r.v26_prediction = '热门仍赢 (三条件全满足)'
                        base_conf = 65
                        r.v26_warnings.append('三条件全满足: 唯一例外')
            else:
                # 🆕 V3.7: 实力阈值豁免 — 中场+防线双碾压时市场热度可能是理性的
                strength_override = False
                try:
                    from midfield_quality import MIDFIELD_RATING as _MR
                    _mp3 = r.match_name.split('VS')
                    hot_t3 = _mp3[0].strip() if r.betfair_hot_side == 'home' else _mp3[-1].strip()
                    opp_t3 = _mp3[-1].strip() if r.betfair_hot_side == 'home' else _mp3[0].strip()
                    mf_hot = _MR.get(hot_t3, 5.0); mf_opp = _MR.get(opp_t3, 5.0)
                    mf_gap = abs(mf_hot - mf_opp)
                    from opponent_db import _count_defensive_strength
                    hot_def2 = _count_defensive_strength(hot_t3)
                    opp_def2 = _count_defensive_strength(opp_t3)
                    def_gap = hot_def2 - opp_def2
                    # V3.7: (中场>3+防线>4) OR (攻击>4+防线≥3)
                    import opponent_db as _odb
                    _, _, atk_thr_hot, _, _ = _odb._count_attacking_threat(hot_t3, 'big')
                    _, _, atk_thr_opp, _, _ = _odb._count_attacking_threat(opp_t3, 'big')
                    atk_gap2 = atk_thr_hot - atk_thr_opp
                    if (mf_gap > 3.0 and def_gap > 4.0) or (atk_gap2 > 4.0 and def_gap >= 3.0):
                        # 🆕 V3.29: 对手有精英攻击手时·实力豁免不可靠
                        if has_elite_attacker:
                            r.v26_warnings.append(
                                '🛡️ 精英拦截: 对手有精英攻击手·实力豁免不生效→回退默认热门不胜'
                            )
                        else:
                            strength_override = True
                            r.v26_rule = 'BIG + 真过热 + 实力阈值豁免 → 热门仍赢'
                            r.v26_prediction = '热门胜 (实力碾压·过热为理性热度)'
                            base_conf = 65
                            r.v26_warnings.append(f'🏆 实力豁免: 中场{mf_gap:.1f}/攻击{atk_gap2:.1f}/防线{def_gap:.1f}→推翻默认热门不胜')
                except Exception as e2:
                    r.v26_warnings.append(f'[V3.7豁免异常: {e2}]')
                if not strength_override:
                    # 🆕 V3.43: 概率偏移替代硬切·BIG级别仅极端热度才翻转
                    r._heat_shift = _apply_heat_probability_shift(r, 'big', cold, True)
                    shift_fav = r._heat_shift['favorite']
                    if abs(cold) >= 55 or abs(shift_fav) > 10:
                        r.v26_rule = 'BIG + 真过热(极端) → 热门不胜'
                        r.v26_prediction = '⚠️ 热门不胜 (极端热度)'
                        base_conf = 55
                    else:
                        r.v26_rule = 'BIG + 真过热(温和) → 热门胜·热度调整'
                        r.v26_prediction = '热门胜 (热度调整·BIG)'
                        base_conf = 50 + int(shift_fav)
                # 🆕 V3.2: BIG客队热时置信度折扣 (客队往往是真正强队)
                if hot_side == 'away':
                    base_conf -= CONF.big_away_hot_conf_discount
                    r.v26_warnings.append(f'⚠️ 客队为真正强队(排名差{rank_gap})·热门不胜信号可靠性下降(-{CONF.big_away_hot_conf_discount}%)')
                if r.three_conditions:
                    r.v26_warnings.append(f"三条件缺{3-r.three_conditions.get('passed',0)}: {r.three_conditions.get('fail_reason','')}")
        elif r.big_weak_overheat:
            # 🆕 V3.3: BIG弱过热 (冷热20-29) → 方向信号保留·权重降低
            cond_pass = r.three_conditions.get('passed', 0) if r.three_conditions else 0
            if cond_pass >= 3:
                r.v26_rule = 'BIG + 弱过热 → 三条件全满足·热门仍赢倾向'
                r.v26_prediction = '热门仍赢·弱信号 (三条件全满足)'
                base_conf = 55
                r.v26_warnings.append('⚠️ 弱过热: 信号保留但权重降低·三条件全满足·倾向热门')
            else:
                r.v26_rule = 'BIG + 弱过热 → 热门不胜倾向'
                r.v26_prediction = '⚠️ 热门不胜·弱信号'
                base_conf = 50
                r.v26_warnings.append('⚠️ 弱过热: 信号保留但权重降低·三条件不足·倾向冷门')
                if r.three_conditions:
                    r.v26_warnings.append(f"三条件缺{3-cond_pass}: {r.three_conditions.get('fail_reason','')}")
        else:
            r.v26_rule = 'BIG + 无过热 → 模糊·需额外信号'
            # V3.6: 提前计算热方攻击力(供后续判断)
            try:
                _mp = r.match_name.split('VS')
                _ht = _mp[0].strip() if hot_side == 'home' else _mp[-1].strip()
                from opponent_db import _count_attacking_threat
                _hfw, _hmf, _hthr, _, _ = _count_attacking_threat(_ht, 'big')
            except Exception:
                _hthr = 0
            # 🆕 V3.2: 客队热+排名差距大→客队实力碾压
            if hot_side == 'away' and rank_gap >= CONF.big_no_overheat_rank_gap:
                r.v26_prediction = '客胜倾向 (实力优势)'
                base_conf = 60
                r.v26_warnings.append(f'客队实力优势·排名差{rank_gap}≥{CONF.big_no_overheat_rank_gap}')
            elif uni_triggered and uni_dir == 'bullish':
                r.v26_prediction = '热门胜 (全票看好)'
                base_conf = 65
            elif r.xls_consensus_direction == 'bearish' and abs(r.xls_consensus_pct) > 50:
                # V3.6: XLS强力看衰·但热方攻击充分且有精英FW时不受影响
                _has_elite_fw2 = False
                try:
                    from opponent_db import opponent_quality as _oq2
                    _hd2 = _oq2(_ht)
                    for _pp in _hd2.get('players', []):
                        if (isinstance(_pp, dict) and _pp.get('top5') and _pp.get('pos') == 'FW'
                            and _pp.get('value_m', 0) >= 50):
                            _has_elite_fw2 = True; break
                except: pass
                if _hthr > 5.0 and _has_elite_fw2:
                    r.v26_prediction = '热门胜 (攻击碾压·无视XLS看衰)'
                    base_conf = 60
                    r.v26_warnings.append(f'热方攻击强(thr={_hthr:.1f}>5.0)+精英FW≥50M·XLS看衰可能误判')
                else:
                    r.v26_prediction = '⚠️ 热门可能不胜 (XLS强力看衰)'
                    base_conf = 55
            else:
                # 🆕 V3.19: 理性热度检查 — 市场极度看好+冷热正常→理性热度
                _rational_heat = False
                try:
                    _bf_odds = r._bf_raw_odds if hasattr(r, '_bf_raw_odds') else {}
                    _home_odds = _bf_odds.get('home', 0) or 0
                    _away_odds = _bf_odds.get('away', 0) or 0
                    _hot_odds = _home_odds if hot_side == 'home' else _away_odds
                    if 1.0 < _hot_odds < 1.35 and abs(cold) < 18:
                        _rational_heat = True
                except Exception:
                    pass
                if _rational_heat:
                    r.v26_prediction = '热门胜 (理性热度·市场定价合理)'
                    base_conf = 62
                    r.v26_warnings.append(f'💡 理性热度: 赔率{_hot_odds:.2f}(隐含>85%)+冷热{abs(cold):.0f}<20→市场理性定价·无过热陷阱')
                else:
                    r.v26_prediction = '信号不足·偏向热门'
                    base_conf = 55
        # V2.8: 东道主因子调整置信度 (BIG级别)
        if is_host_match and host_side == 'home' and host_faded:
            host_mult = host_discount.get('consensus_mult', 1.0)
            pred_fades_host = ('热门不胜' in r.v26_prediction or '客胜' in r.v26_prediction)
            pred_backs_host = ('热门胜' in r.v26_prediction or '主胜' in r.v26_prediction or '热门仍赢' in r.v26_prediction)
            if pred_fades_host:
                base_conf = int(base_conf * host_mult)
                r.v26_warnings.append(f'🏠 东道主看衰折扣(BIG): 置信度×{host_mult:.0%}')
            elif pred_backs_host:
                boost = 1.0 + (1.0 - host_mult) * 0.6
                base_conf = min(95, int(base_conf * boost))
                r.v26_warnings.append(f'🏠 东道主逆市信号(BIG): 严重看衰·东道主溢价+{int((boost-1)*100)}%')
        # 🆕 V3.33 P0: BIG真过热降信 (乌拉圭type: betfair PnL真实亏损+dim12确认)
        # 区别于西班牙type假过热(虚高冷热值,d12 hot<15)
        if getattr(r, '_big_real_hot_warning', False):
            base_conf = max(25, int(base_conf * 0.70))
            r.v26_warnings.append('🔺 BIG真过热·实力碾压: 置信度-30% (市场实际过热·回测警示)')
        if getattr(r, '_iran_travel_boost', False):
            base_conf = min(95, int(base_conf * 1.08))
        _ctrace(r, '基础值', base_conf)
        base_conf = apply_v29_adjustments(base_conf)
        _ctrace(r, '乘法链后', base_conf)
        raw_conf = apply_signals(base_conf, r.xls_consensus_direction)
        _ctrace(r, '信号调整后', raw_conf)
        r.v26_confidence, cal_note = calibrate_confidence(raw_conf)
        _ctrace(r, 'Bayes校准后')
        if '📐' in cal_note:
            r.v26_warnings.append(cal_note)
        _apply_high_confidence_penalty(r)
        # 🆕 V3.13: 金三角约束 — 置信度>75%需三信号齐备
        _uni_triggered = r.unanimity.get('triggered', False) if r.unanimity else False
        if r.v26_confidence > 75 and not (_uni_triggered and abs(cold) <= 35 and r.xls_cover_rate >= 50):
            r.v26_confidence = 75
            r.v26_warnings.append('🔺 金三角约束: 缺全票通过/低冷热/高穿盘→置信度上限75%')
        # 🆕 V3.19: 冷热模糊带惩罚 — 临界值(18-22)降信10%
        if getattr(r, '_near_threshold', False):
            r.v26_confidence = max(5, r.v26_confidence - 10)
        # 🆕 V3.3 P0-2: 无必发数据置信度限制
        if betfair_weak and r.v26_confidence > CONF.no_betfair_confidence_cap:
            r.v26_confidence = int(CONF.no_betfair_confidence_cap)
            r.v26_warnings.append('⚠️ 无必发数据·置信度受限(上限65%)')
        r.score_prediction = predict_score_from_report(r)
        r.v26_score_predictions = [format_score_output_compact(r.score_prediction)]
        _build_structured(r); return

    r.v26_rule = '无法判定'
    r.v26_confidence = 40

    # 🆕 V3.0 结构化输出 (P0#3 + P3#16)
    _build_structured(r)


def _predict_totals(r: PreMatchReport):
    """
    V3.4 大小球优化预测 (MD2复盘: 新增大球方向3项防护)

    基础信号: XLS大小球盘口趋势 (升盘→大球, 降盘→小球)
    修正因子 (双向对称):
      1. 双方进攻火力: 两队都有射手+场均≥1.5球 → 小球风险-15 / 大球支撑+10
      2. 精英队火力: 热方rank≤5 → 小球风险-10
      3. 热方进攻力: 热方场均≥2.0球 → 小球风险-10 / 大球支撑+8
      4. 弱势方爆冷基因: 巨人杀手 → 小球风险-10
      5. 低盘口风险: 开盘<2.0 → 小球风险-15
      6. 东道主加成: → 小球风险-5
      🆕 7. 双方进攻疲软: 两队场均<1.3 → 大球风险-10
      🆕 8. BIG差距+弱队死守: 弱队场均<1.0 → 大球风险-7
      🆕 9. 低盘口升盘不可靠: 盘口<2.5+升盘 → 大球风险-7
    翻转阈值: conf_delta ≤ -20
    """
    from opponent_db import opponent_quality

    trend = getattr(r, 'xls_totals', 'stable')
    line = getattr(r, '_totals_line', 2.5) or 2.5
    gap = r.gap_level
    cold = abs(r.betfair_cold)

    adjustments = []
    conf_delta = 0
    both_dangerous = False

    # 🆕 V4.2: EXTREME穿盘率-大小球联动 (不再全跳过)
    if gap == 'extreme':
        spread_rate = getattr(r, 'xls_cover_rate', 0) or 0
        if spread_rate >= 60:
            base_dir = 'over'; base_conf = 55
            adjustments.append(f'EXTREME+高穿盘({spread_rate:.0f}%)→弱队防线崩溃·倾向大球')
            over_support_signals.add('weak_defense')
        elif spread_rate < 40:
            base_dir = 'under'; base_conf = 55
            adjustments.append(f'EXTREME+低穿盘({spread_rate:.0f}%)→强队无需大胜·倾向小球')
        else:
            r._totals_prediction = {
                'direction': 'neutral', 'confidence': 0, 'line': line, 'trend': trend,
                'adjustments': [f'EXTREME+穿盘{spread_rate:.0f}%∈[40,60)→无明确信号·跳过'],
                'flipped': False, 'flip_note': '', 'both_dangerous': False,
            }
            return
        # 不return — 继续走修正因子管道

    # 🆕 V4.8: 退盘分级修正 (替代V3.38线变百分比分级)
    # 96场趋势分析P0-1: 微退小球率78.1% > 中度退盘66.7%·非单调
    init_line = getattr(r, '_totals_line_init', line) or line
    line_move_abs = line - init_line  # 负值=退盘
    line_move_pct = abs(line_move_abs) / max(init_line, 2.0) if init_line > 0.5 else 0.0
    is_downgrade = line < init_line

    # 查V4.8退盘配置表
    totals_dd_cfg = CONF.totals_drawdown_v48
    if is_downgrade:
        if line_move_abs >= -0.10:
            downgrade_cfg = totals_dd_cfg['micro']
        elif line_move_abs >= -0.25:
            downgrade_cfg = totals_dd_cfg['moderate']
        else:
            downgrade_cfg = totals_dd_cfg['severe']
    else:
        downgrade_cfg = None

    if trend == 'up':
        base_dir = 'over'; base_conf = 65
    elif trend == 'down':
        base_dir = 'under'
        if downgrade_cfg:
            downgrade_weight = downgrade_cfg['weight']
            downgrade_level = downgrade_cfg['desc']
            if downgrade_weight > 0:
                base_conf = 63 + downgrade_weight  # 微退+8→71, 等
            elif downgrade_weight == 0:
                base_conf = 60  # 中性基值 (中度退盘/严重退盘)
            else:
                base_conf = 63  # fallback
        else:
            downgrade_level = 'none'; base_conf = 60
    else:
        base_dir = 'neutral'; base_conf = 50

    # 获取两队数据
    home_cn = r.match_name.split('VS')[0].strip()
    away_cn = r.match_name.split('VS')[-1].strip() if 'VS' in r.match_name else ''
    home_data = opponent_quality(home_cn)
    away_data = opponent_quality(away_cn)

    # 确定热方/弱势方数据
    if r.betfair_hot_side == 'home':
        hot_data, underdog_data = home_data, away_data
    else:
        hot_data, underdog_data = away_data, home_data

    hot_goals = hot_data.get('pre_goals_per_game', 1.0)
    underdog_gk = underdog_data.get('giant_killings', [])

    # 🆕 V4.2: 信号标签集合 (供翻转验证使用)
    over_support_signals = set()

    # ── 修正1: 双方进攻火力 ──
    home_attack = len(home_data.get('top5_players', [])) > 0 and home_data.get('pre_goals_per_game', 0) >= 1.5
    away_attack = len(away_data.get('top5_players', [])) > 0 and away_data.get('pre_goals_per_game', 0) >= 1.5

    if home_attack and away_attack:
        both_dangerous = True
        if base_dir == 'under':
            conf_delta += CONF.totals_factor_both_attack_under
            adjustments.append('双方均有进攻火力→小球风险')
        elif base_dir == 'over':
            conf_delta += CONF.totals_factor_both_attack_over
            adjustments.append('双方均有进攻火力→大球支撑')
            over_support_signals.add('both_attack')

    # ── 修正2: 精英队火力 ──
    if r.hot_team_fifa_rank <= 5 and cold < 50:
        if base_dir == 'under':
            conf_delta += CONF.totals_factor_elite_attack_under
            adjustments.append(f'精英队(FIFA#{r.hot_team_fifa_rank})火力强劲→小球风险')

    # ── 修正3: 热方进攻力 ──
    if hot_goals >= 2.0:
        if base_dir == 'under':
            conf_delta += CONF.totals_factor_hot_goals_under
            adjustments.append(f'热方场均{hot_goals:.1f}球(≥2.0)→大球倾向')
        elif base_dir == 'over':
            conf_delta += CONF.totals_factor_hot_goals_over
            adjustments.append(f'热方场均{hot_goals:.1f}球(≥2.0)→大球支撑')
            over_support_signals.add('hot_goals')

    # ── 修正4: 弱势方爆冷基因 ──
    if len(underdog_gk) > 0 and base_dir == 'under':
        conf_delta += CONF.totals_factor_giant_killer_under
        adjustments.append(f'弱势方巨人杀手血统→双方进球风险')

    # ── 修正5: 低盘口风险 ──
    if line < 2.0 and base_dir == 'under':
        conf_delta += CONF.totals_factor_low_line_under
        adjustments.append(f'开盘{line:.1f}球过低→易被击穿')

    # ── 修正6: 东道主加成 ──
    host_side = 'home' if home_cn in ('加拿大', '美国', '墨西哥') else None
    if host_side and base_dir == 'under':
        conf_delta += CONF.totals_factor_host_under
        adjustments.append('东道主比赛→倾向大球')

    # 🆕 V3.4: 大球方向对称防护 (MD2捷克1-1复盘)
    home_gpg = home_data.get('pre_goals_per_game', 1.0) or 1.0
    away_gpg = away_data.get('pre_goals_per_game', 1.0) or 1.0
    underdog_gpg = underdog_data.get('pre_goals_per_game', 1.0) or 1.0

    # ── 修正7: 双方进攻疲软 → 大球风险 ──
    combined_gpg = home_gpg + away_gpg
    if base_dir == 'over' and combined_gpg < line:
        conf_delta += CONF.totals_factor_tired_attack_over
        adjustments.append(f'双方进攻疲软(合计{combined_gpg:.1f}球<盘口{line:.1f})→大球风险')

    # ── 修正8: BIG差距+弱队死守 → 大球风险 ──
    if base_dir == 'over' and gap == 'big' and underdog_gpg < 1.0:
        conf_delta += CONF.totals_factor_big_bus_over
        adjustments.append(f'BIG差距+弱队场均仅{underdog_gpg:.1f}球→大巴战术·大球风险')

    # ── 修正9: 低盘口升盘信号不可靠 → 大球风险 ──
    if base_dir == 'over' and line < 2.5:
        conf_delta += CONF.totals_factor_low_line_up_over
        adjustments.append(f'低盘口({line:.1f}<2.5)升盘信号弱→大球风险')

    # ── 🆕 V3.36: 泊松xG背离检测与仲裁 ──
    diverge_level = 'none'
    diverge_conf_penalty = 0  # 单独追踪·不影响方向翻转判定
    try:
        from score_prediction import _calc_pure_xg
        if hasattr(r, '_bf_raw_odds') and r._bf_raw_odds:
            bf_odds = r._bf_raw_odds
            raw_home_prob = 1.0 / max(bf_odds.get('home', 2.0), 1.01)
            raw_away_prob = 1.0 / max(bf_odds.get('away', 3.0), 1.01)
        else:
            raw_home_prob = 0.40; raw_away_prob = 0.30
        pure_home_xg, pure_away_xg = _calc_pure_xg(
            home_cn, away_cn, raw_home_prob, raw_away_prob, gap
        )
        raw_total = pure_home_xg + pure_away_xg

        if line > 0.5:
            divergence = abs(raw_total - line) / line
        else:
            divergence = 0.0
        xg_direction = 'over' if raw_total > line else 'under'

        # 🆕 硬拒绝红线: >50%
        if divergence > CONF.totals_xg_divergence_hard_reject:
            diverge_level = 'hard_reject'
            adjustments.append(
                f'🚫 极端背离{divergence*100:.0f}%(xG{raw_total:.1f} vs 盘口{line:.1f})→放弃预测'
            )
            r._totals_prediction = {
                'direction': 'skip', 'confidence': 0, 'line': line, 'trend': trend,
                'adjustments': adjustments,
                'flipped': False, 'flip_note': '🚫 大小球与泊松极端背离·无法判断',
                'both_dangerous': both_dangerous, 'low_confidence': True,
                'diverge_level': diverge_level,
            }
            return
        elif divergence > CONF.totals_xg_divergence_critical:
            diverge_level = 'critical'
            # 🆕 V3.38: 退盘优先规则 — 中度以上退盘+严重背离 → 信任市场
            if is_downgrade and downgrade_level in ('severe', 'moderate'):
                diverge_conf_penalty = CONF.totals_xg_diverge_conf_penalty_critical // 2
                adjustments.append(
                    f'🔴 严重背离{divergence*100:.0f}%但中度以上退盘({line_move_pct*100:.0f}%)→退盘优先·降信减半至{diverge_conf_penalty}'
                )
            else:
                diverge_conf_penalty = CONF.totals_xg_diverge_conf_penalty_critical
                adjustments.append(
                    f'🔴 泊松xG({raw_total:.1f}球)与盘口({line:.1f}球)严重背离{divergence*100:.0f}%→降信{diverge_conf_penalty}'
                )
            if xg_direction != base_dir:
                try:
                    line_move = abs(line - (getattr(r, '_totals_line_init', line) or line)) / max(line, 0.5)
                except Exception:
                    line_move = 0.0
                if line_move > CONF.totals_line_move_significant:
                    base_conf = min(base_conf, CONF.totals_xg_diverge_conf_ceiling)
                    adjustments.append(f'盘口变动{line_move*100:.0f}%>阈值→信市场·上限{CONF.totals_xg_diverge_conf_ceiling}%')
                else:
                    base_conf = max(base_conf, 55)
                    adjustments.append(f'盘口稳定但xG大幅偏离→微幅偏向实力')
        elif divergence > CONF.totals_xg_divergence_moderate:
            diverge_level = 'moderate'
            diverge_conf_penalty = CONF.totals_xg_diverge_conf_penalty_moderate
            adjustments.append(
                f'🟡 泊松xG({raw_total:.1f}球)与盘口({line:.1f}球)中度背离{divergence*100:.0f}%→降信{diverge_conf_penalty}'
            )
    except Exception as e:
        adjustments.append(f'⚠️ 背离检测异常: {str(e)[:80]}')

    # 🆕 V3.38: 一致性加成 — 退盘方向与xG方向对齐时额外奖励
    if is_downgrade and downgrade_level != 'none':
        try:
            xg_dir_local = 'over' if raw_total > line else 'under'
        except Exception:
            xg_dir_local = 'neutral'
        if xg_dir_local == 'under':
            bonus_map = {'severe': 8, 'moderate': 5, 'mild': 3}
            consistency_bonus = bonus_map.get(downgrade_level, 0)
            conf_delta += consistency_bonus
            adjustments.append(
                f'🟢 退盘({downgrade_level})与xG看小一致→一致性加成+{consistency_bonus}'
            )
        elif xg_dir_local == 'over':
            adjustments.append('🟡 退盘与xG看大背离→不追加退盘权重')

    # 计算最终 (背离罚分在翻转判定后应用)
    final_conf = max(25, min(90, base_conf + conf_delta))

    # 🆕 V3.12: 低置信度标记 — <40%的预测标注"仅供参考"
    low_confidence = final_conf < 40

    # 🆕 V4.2: 方向翻转检测 — 双阈值 + 翻转验证
    STRONG = CONF.totals_flip_threshold_strong   # -25
    WEAK   = CONF.totals_flip_threshold_weak     # -15
    # 🆕 V4.2 Phase 3: MODERATE弱翻转阈值收紧至-18 (边际预测准确率低)
    if gap == 'moderate':
        WEAK = -18

    if base_dir == 'under' and conf_delta <= STRONG:
        # 强翻转: 需大球方向独立验证
        if over_support_signals:
            final_dir = 'over'; flip_note = '⚠️ 强翻转·降盘信号被多项因子削弱→预测大球'
        else:
            final_dir = 'neutral'; final_conf = 45
            flip_note = '⚠️ 降盘信号削弱但无大球独立支撑→降级neutral'
            adjustments.append('🟡 翻转验证失败: 无大球方向独立信号·降级neutral')
    elif base_dir == 'under' and conf_delta <= WEAK:
        # 弱翻转: 降信但不一定翻转
        if over_support_signals:
            final_dir = 'over'; final_conf = int(final_conf * 0.75)
            flip_note = f'⚠️ 弱翻转·降盘信号被削弱(conf_delta={conf_delta})·降信至{final_conf}%'
            adjustments.append(f'🟡 弱翻转(conf_delta={conf_delta}∈[{WEAK},{STRONG}])·降信×0.75')
        else:
            final_dir = base_dir; final_conf = int(final_conf * 0.80)
            flip_note = f'⚠️ 边际削弱(conf_delta={conf_delta})·无大球支撑·维持原方向·降信至{final_conf}%'
    elif base_dir == 'over' and conf_delta <= STRONG:
        final_dir = 'under'; flip_note = '⚠️ 强翻转·升盘信号被多项因子削弱→预测小球'
    elif base_dir == 'over' and conf_delta <= WEAK:
        final_dir = 'under'; final_conf = int(final_conf * 0.75)
        flip_note = f'⚠️ 弱翻转·升盘信号被削弱(conf_delta={conf_delta})·降信至{final_conf}%'
        adjustments.append(f'🟡 弱翻转(conf_delta={conf_delta}∈[{WEAK},{STRONG}])·降信×0.75')
    else:
        final_dir = base_dir; flip_note = ''

    # 🆕 V3.12: 低置信度翻转增加警告
    if low_confidence and flip_note:
        flip_note += f' [低置信度{final_conf:.0f}%·仅供参考]'

    # V4.7.1 P2-5: 理论大小球盘口 — 独立基准(近期进球·非xG)
    try:
        home_gpg = r.home_recent_form.get('avg_goals_scored', 1.5) or 1.5
        away_gpg = r.away_recent_form.get('avg_goals_scored', 1.5) or 1.5
        home_gc = r.home_recent_form.get('avg_goals_conceded', 1.0) or 1.0
        away_gc = r.away_recent_form.get('avg_goals_conceded', 1.0) or 1.0
        home_opp_q = r.home_recent_form.get('opponent_quality_avg', 40) or 40
        away_opp_q = r.away_recent_form.get('opponent_quality_avg', 40) or 40
        quality_diff = abs(home_opp_q - away_opp_q)
        quality_adj = max(0.0, min(0.5, (quality_diff - 5) / 30))  # 连续映射·5-35排名差→0-0.5调整
        theoretical_total = (home_gpg + away_gpg + home_gc + away_gc) / 2 + quality_adj
        theoretical_line = round(theoretical_total * 4) / 4
        if theoretical_line > 0:
            gap_theory = r._totals_line - theoretical_line
            # V4.7.1修复: 低盘口用相对偏差(>15%)·大盘口用绝对偏差(>0.5球)
            gap_pct = abs(gap_theory) / max(theoretical_line, 0.01)
            if abs(gap_theory) > 0.5 or gap_pct > 0.12:
                label = '浅盘' if gap_theory < 0 else '深盘'
                adjustments.append(f'📐 理论盘口{theoretical_line}(实际{r._totals_line})·{label}(差{abs(gap_theory):.2f}球/{gap_pct*100:.0f}%)')
    except Exception:
        pass

    # 🆕 V3.36: 背离罚分在方向确定后应用 (不影响翻转判定)
    if diverge_conf_penalty > 0:
        final_conf = max(25, final_conf - diverge_conf_penalty)

    r._totals_prediction = {
        'direction': final_dir, 'confidence': final_conf, 'line': line, 'trend': trend,
        'adjustments': adjustments, 'flipped': final_dir != base_dir,
        'flip_note': flip_note, 'both_dangerous': both_dangerous,
        'low_confidence': low_confidence,  # 🆕 V3.12
        'diverge_level': diverge_level,     # 🆕 V3.36
        'over_support_signals': list(over_support_signals),  # 🆕 V4.2
    }


def _apply_high_confidence_penalty(r: PreMatchReport):
    """
    🆕 V3.39: 分段线性插值高信惩罚 — 替代粗暴×0.80

    锚点: 80%→×1.00, 90%→×0.82, 100%→×0.75
    调制: 交叉验证通过→+0.05(减轻) / 风险信号→-0.05(加重)
    """
    x = r.v26_confidence
    if x <= 80:
        return

    # 1. 分段线性插值
    if x <= 90:
        factor = 1.0 - (x - 80) * 0.018   # 80%→1.00, 90%→0.82
    else:
        factor = 0.82 - (x - 90) * 0.007  # 90%→0.82, 100%→0.75

    # 2. 调制: 交叉验证通过 → 减轻惩罚
    try:
        sp = r.score_prediction
        poisson_fav = max(getattr(sp, 'home_win_prob', 0) or 0,
                        getattr(sp, 'away_win_prob', 0) or 0)
        market_imp = 0
        bf = getattr(r, '_bf_raw_odds', {}) or {}
        if bf:
            bf_h = bf.get('home', 0) or 0; bf_a = bf.get('away', 0) or 0
            if bf_h > 1.0 and bf_a > 1.0:
                # V3.43: 归一化热门方隐含概率
                imp_h = 1/bf_h; imp_a = 1/bf_away if bf_a > 1.0 else 0.01
                market_imp = max(imp_h, imp_a) / (imp_h + imp_a) * 100
        if poisson_fav >= 50 and market_imp >= 50:
            factor = min(factor + 0.05, 1.0)
            r.v26_warnings.append('✅ 交叉验证支撑→高信惩罚减轻+0.05')
    except Exception:
        pass

    # 3. 调制: 多重风险信号 → 加重惩罚
    risk_count = 0
    if getattr(r, '_draw_risk', 'none') in ('critical', 'high'):
        risk_count += 1
    if getattr(r, 'betfair_is_real_hot', False):
        risk_count += 1
    tp = getattr(r, '_totals_prediction', {}) or {}
    if tp.get('diverge_level', 'none') == 'critical':
        risk_count += 1
    if risk_count >= 2:
        factor = max(factor - 0.05, 0.65)
        r.v26_warnings.append(f'⚠️ 多重风险信号({risk_count}项)→高信惩罚加重-0.05')

    # 应用
    old_conf = x
    r.v26_confidence = max(55, min(95, int(x * factor)))
    r.v26_warnings.append(
        f'📐 高信惩罚: {old_conf}%→{r.v26_confidence}% '
        f'(线性插值×{factor:.3f})'
    )
    _ctrace(r, f'高信惩罚(×{factor:.3f})')


def _assess_draw_risk(r: PreMatchReport):
    """
    🆕 V3.37: 独立平局风险评估

    两级结构:
      硬约束: 任一触发 → draw_risk='critical'·置信度上限≤55%
      加权评分: 累积触发 → draw_risk='high'(≥30)→上限60% / 'moderate'(≥15)→上限70%

    最终作用: 裁剪v26_confidence·强制插入平局概率(泊松×1.5重新归一化)
    """
    score = 0
    hard_triggers = []
    soft_factors = []
    draw_risk = 'none'

    # ═══ 硬约束检查 ═══
    # 1. 双方平局即同时出线
    try:
        home_mot = r.match_motivation.home_motivation
        away_mot = r.match_motivation.away_motivation
        home_ok = '平局即可出线' in str(getattr(home_mot, 'scenario_detail', ''))
        away_ok = '平局即可出线' in str(getattr(away_mot, 'scenario_detail', ''))
        if home_ok and away_ok:
            # 🆕 V4.3: 竞争性传导 — 至少一方战意≥8.5→平局非双方均衡
            home_mot_score = getattr(home_mot, 'motivation_score', 5)
            away_mot_score = getattr(away_mot, 'motivation_score', 5)
            max_mot = max(home_mot_score, away_mot_score)
            if max_mot >= 8.5:
                soft_factors.append(f'竞争性传导: max战意={max_mot:.1f}→平局非均衡')
                score += 15  # moderate (降级·上限70%)
            else:
                hard_triggers.append('双方平局即同时出线')
                score += 30  # critical (上限50%)
    except Exception:
        pass

    # 2. 双方均无出线希望 (荣誉战)
    try:
        home_elim = '濒临淘汰' in str(getattr(home_mot, 'scenario_detail', ''))
        away_elim = '濒临淘汰' in str(getattr(away_mot, 'scenario_detail', ''))
        # 双方都已淘汰且本场不影响任何出线 → 可能都无出线希望
        home_pts = getattr(home_mot, 'pts', 99)
        away_pts = getattr(away_mot, 'pts', 99)
        if home_elim and away_elim and home_pts == 0 and away_pts == 0:
            hard_triggers.append('双方均出线无望·荣誉战')
            score += 25
    except Exception:
        pass

    # 3. 赔率平赔48h内下降>5% (真金白银押平局)
    if getattr(r, 'odds_draw_chg', 0) < -5.0:
        hard_triggers.append(f'平赔48h下降{r.odds_draw_chg:.1f}%')
        score += 20

    # ═══ 加权评分 ═══
    # 双方攻击疲软
    try:
        home_gpg = r.home_recent_form.get('avg_goals_scored', 1.5) or 1.5
        away_gpg = r.away_recent_form.get('avg_goals_scored', 1.5) or 1.5
        if home_gpg + away_gpg < 2.5:
            soft_factors.append(f'双方攻击疲软(合计{home_gpg+away_gpg:.1f}球)')
            score += 15
    except Exception:
        pass

    # 淘汰赛路径无差异
    try:
        home_path = getattr(home_mot, 'alt_path_better', None)
        away_path = getattr(away_mot, 'alt_path_better', None)
        if home_path is False and away_path is False:
            soft_factors.append('淘汰赛路径无差异·输赢不影响对手')
            score += 12
    except Exception:
        pass

    # 差距级别≤MODERATE (实力接近)
    if r.gap_level in ('close', 'moderate'):
        soft_factors.append(f'{r.gap_level}级别·实力接近')
        score += 10

    # 必发热度分歧 (过热+分歧→不确定性低→平局可能)
    if r.betfair_is_real_hot and r.books_structure.get('is_real_hot') != r.books_structure.get('is_false_hot'):
        soft_factors.append('必发热度分歧·市场方向不明确')
        score += 8

    # 平赔在XLS趋势中上升 (机构主动调高平赔=反指放平)
    if getattr(r, 'odds_draw_chg', 0) > 5.0:
        soft_factors.append('平赔上升·机构看淡平局')
        score -= 5

    # V4.7.1 P0-2: 韦德平赔异常检测
    try:
        bookmakers = getattr(r, '_euro_bookmakers', []) or []
        if bookmakers:
            weide_result = _check_weide_draw_anomaly(r, bookmakers)
            if weide_result['draw_risk_adj'] != 0:
                score += weide_result['draw_risk_adj']
                for w in weide_result['warnings']:
                    soft_factors.append(w)
    except Exception:
        pass

    # ═══ 风险定级 ═══
    if hard_triggers or score >= 45:
        draw_risk = 'critical'
        max_conf = 50
    elif score >= 30:
        draw_risk = 'high'
        max_conf = 60
    elif score >= 15:
        draw_risk = 'moderate'
        max_conf = 70
    else:
        max_conf = 100  # 无限制

    # 应用置信度上限
    if draw_risk != 'none':
        r.v26_confidence = min(r.v26_confidence, max_conf)
        reasons = '; '.join(hard_triggers + soft_factors[:3])
        r.v26_warnings.append(
            f'🎯 平局风险评估: {draw_risk}(分{score})·置信度上限{max_conf}% [{reasons}]'
        )

        # 🆕 critical: 强行提升泊松平局概率
        if draw_risk == 'critical' and r.score_prediction:
            try:
                sp = r.score_prediction
                old_draw = sp.draw_prob
                old_home = sp.home_win_prob
                old_away = sp.away_win_prob
                # 平局概率×1.5后重新归一化
                new_draw = old_draw * 1.5
                total = old_home + new_draw + old_away
                sp.home_win_prob = old_home / total * 100
                sp.draw_prob = new_draw / total * 100
                sp.away_win_prob = old_away / total * 100
                r.v26_warnings.append(
                    f'🎯 平局critical→泊松平局概率{old_draw:.0f}%→{sp.draw_prob:.0f}% (×1.5归一化)'
                )
            except Exception:
                pass

    r._draw_risk = draw_risk
    r._draw_risk_score = score


def _cross_validate_score_vs_rules(r: PreMatchReport):
    """
    🆕 V3.4: 比分预测 ↔ V2.6规则 交叉验证

    两个独立模型的方向一致性检测:
    - V2.6规则模型: 基于过热/三条件/共识 → 预测方向
    - 泊松比分模型: 基于赔率隐含λ → 胜负概率

    一致 → 信号互相印证 → 置信度+3~5%
    矛盾 → 信号冲突 → 置信度-5~10% + 警告

    矛盾场景恰恰是模型"逆市场"的核心预测, 调整幅度更大以提示风险
    """
    sp = r.score_prediction
    if not sp:
        return  # 无泊松模型输出, 跳过

    # 🆕 V3.35: 使用赔率热门(低赔方)而非资金热方做交叉验证
    fav = r.odds_favorite or r.betfair_hot_side
    if not fav:
        return

    v26 = r.v26_prediction or ''
    conf = r.v26_confidence

    # 确定V2.6对赔率热门的判断
    v26_fav_wins = any(w in v26 for w in ['热门胜', '热门仍赢', '实力碾压'])
    v26_fav_loses = any(w in v26 for w in ['热门不胜', '热门可能不胜'])

    if not v26_fav_wins and not v26_fav_loses:
        return  # 信号不足/模糊, 不验证

    # 获取赔率热门方的队伍名
    fav_team = (r._home_team if fav == 'home' else r._away_team) if hasattr(r, '_home_team') else ''
    if not fav_team:
        # 从match_name解析
        parts = r.match_name.replace('vs', 'VS').replace('Vs', 'VS').split('VS')
        if len(parts) == 2:
            fav_team = parts[0].strip() if fav == 'home' else parts[1].strip()

    # 泊松赔率热门方胜率
    if fav == 'home':
        poisson_fav_win = sp.home_win_prob
        poisson_opp_win = sp.away_win_prob
    else:
        poisson_fav_win = sp.away_win_prob
        poisson_opp_win = sp.home_win_prob

    # 🆕 V3.35: 术语声明 — 当赔率热门≠资金热方时提醒
    odds_vs_bf_note = ''
    if r.betfair_hot_side and r.betfair_hot_side != fav:
        odds_vs_bf_note = f' (注: 赔率热门≠资金热方·资金涌向{ "客队" if r.betfair_hot_side == "away" else "主队"})'

    # ── 一致性判定 ──
    if v26_fav_wins:
        # V2.6说赔率热门赢 → 泊松热门方胜率应偏高
        if poisson_fav_win >= 50:
            boost = 3
            r.v26_warnings.append(
                f'🔗 交叉验证✅: 泊松赔率热门({fav_team})胜率{poisson_fav_win:.0f}%≥50%·两模型一致→置信度+{boost}{odds_vs_bf_note}')
            r.v26_confidence = min(92, conf + boost)
            _ctrace(r, f'交叉验证✅+{boost}')
        elif poisson_fav_win >= 38:
            r.v26_warnings.append(
                f'🔗 交叉验证🟡: 泊松赔率热门({fav_team})胜率{poisson_fav_win:.0f}%∈[38,50)%·市场未完全定价{odds_vs_bf_note}')
        else:
            r.v26_warnings.append(
                f'🔗 交叉验证⚠️: 泊松赔率热门({fav_team})胜率仅{poisson_fav_win:.0f}%<38%·市场看衰·V2.6逆势·注意风险{odds_vs_bf_note}')

    elif v26_fav_loses:
        # V2.6说赔率热门不胜 → 泊松热门方胜率应偏低
        if poisson_fav_win <= 38:
            boost = 5
            r.v26_warnings.append(
                f'🔗 交叉验证✅: 泊松赔率热门({fav_team})胜率仅{poisson_fav_win:.0f}%≤38%·两模型一致→置信度+{boost}{odds_vs_bf_note}')
            r.v26_confidence = min(92, conf + boost)
        elif poisson_fav_win <= 50:
            r.v26_warnings.append(
                f'🔗 交叉验证⚠️: 泊松赔率热门({fav_team})胜率{poisson_fav_win:.0f}%∈(38,50]%·市场仍倾向→V2.6逆势{odds_vs_bf_note}')
        else:
            r.v26_warnings.append(
                f'🔗 交叉验证⚠️: 泊松赔率热门({fav_team})胜率{poisson_fav_win:.0f}%>50%·市场强烈看好→V2.6逆势·高风险{odds_vs_bf_note}')


def _cross_validate_cover_rate(r: PreMatchReport):
    """
    🆕 V3.4: 穿盘率 ↔ V2.6预测 交叉验证

    检查预测方向与穿盘率是否一致:
    - 热门胜 + 穿盘率低 → 自然一致（小胜不穿盘）
    - 热门胜 + 穿盘率高 → 自然一致（大胜穿盘）
    - 热门不胜 → 跳过（热队输球无所谓穿盘）
    矛盾: 预测说热门不胜但穿盘率极高 → 信号冲突
    """
    cr = r.xls_cover_rate
    if not cr or cr <= 0:
        return

    pred = r.v26_prediction or ''
    hot_wins = any(w in pred for w in ['热门胜', '热门仍赢', '实力碾压'])
    hot_loses = any(w in pred for w in ['热门不胜', '热门可能不胜'])

    if hot_wins:
        # 热门赢 + 小盘口强制边缘 → 正常跳过
        if getattr(r, '_cover_depth_forced', False):
            return
        # 🆕 V3.34: 赢球输盘风险 (先于穿盘交叉检查·用原始值避免动态遮蔽)
        raw_cr = getattr(r, 'xls_cover_rate_raw', cr) or cr
        sp = r.score_prediction
        win_pct = 0
        if sp:
            win_pct = max(sp.home_win_prob or 0, sp.away_win_prob or 0)
        if win_pct > 60 and raw_cr < 45:
            r.v26_warnings.append(
                f'⚠️ 赢球输盘风险: 胜率{win_pct:.0f}%但原始穿盘仅{raw_cr:.0f}%→'
                f'约{100-win_pct+raw_cr:.0f}%概率赢球输盘·慎追让球盘·大额卖单狙击')
        # 热门赢 + 穿盘率≥50% → 穿盘信号强 → 一致
        if cr >= 50:
            r.v26_warnings.append(
                f'🔗 穿盘交叉✅: 热门胜+穿盘率{cr:.0f}%≥50%→一致·大胜预期')
        # 热门赢 + 穿盘率<30% → 不穿盘信号强 → 一致（小胜）
        elif cr < 30:
            r.v26_warnings.append(
                f'🔗 穿盘交叉✅: 热门胜+穿盘率{cr:.0f}%<30%→一致·小胜预期')
    elif hot_loses:
        # 🆕 V3.15: 方向-穿盘率一致性校验
        # 热门不胜 + 穿盘率>40% → 数学矛盾 (P(穿盘) = P(净胜≥2|赢) × P(赢))
        if cr > 40:
            # V3.32fix: 仅高置信度(≥65%)时下调穿盘率, 低置信度保留独立信号
            # 避免预测方向错误时循环污染穿盘率 (西班牙VS沙特: 33%→49%→实际穿盘)
            if r.v26_confidence >= 65:
                original_cr = cr
                cr = cr * 0.70  # 强制下调
                r.xls_cover_rate = cr
                r.v26_warnings.append(
                    f'🔗 方向-穿盘冲突: 热门不胜(信{r.v26_confidence:.0f}%≥65%)+穿盘率{original_cr:.0f}%>40%→强制下调至{cr:.0f}%')
            else:
                r.v26_warnings.append(
                    f'🔗 方向-穿盘存疑: 热门不胜(信仅{r.v26_confidence:.0f}%)+穿盘率{cr:.0f}%>40%→低信不调·保留穿盘信号')
        # V3.7: 双轨输出 — 欧指和亚指是不同维度，不强制对立
        if cr >= 60:
            r.v26_warnings.append(
                f'🔗 双轨: 欧指→热门不胜 | 亚指→穿盘率{cr:.0f}%高→可能赢球输盘 (如1-0小胜既正路又输盘)')

    # 🆕 V3.33 P1: 穿盘率-泊松矛盾检测
    # 预测热门胜+穿盘率<40%+泊松xG>3.0 → 逻辑矛盾 (比利时VS伊朗type)
    if hot_wins and cr < 40:
        try:
            sp = r.score_prediction
            strong_xg = max(getattr(sp, 'expected_goals_home', 0) or 0,
                           getattr(sp, 'expected_goals_away', 0) or 0)
            if strong_xg > 3.0:
                r.v26_warnings.append(
                    f'🔗 穿盘-泊松矛盾: 穿盘率仅{cr:.0f}%<40%但泊松xG={strong_xg:.1f}>3.0→'
                    f'预测大胜与低穿盘矛盾·可能不胜·置信度-10')
                r.v26_confidence = max(25, r.v26_confidence - 10)
        except Exception:
            pass




# ═══ V4.7.1: 博彩公司分歧检测 ═══

def _check_anchor_divergence(r, bookmakers, consensus_direction):
    """P0-1: 立博/威廉希尔分歧检测 · 比较变化方向而非绝对值"""
    result = {'conf_adj': 0, 'warnings': []}
    lad = _find_bookmaker(bookmakers, 'ladbrokes')
    wil = _find_bookmaker(bookmakers, 'william_hill')
    if not lad or not wil:
        return result

    l_chg = abs(lad['win_change']); w_chg = abs(wil['win_change'])
    l_dir = 'down' if lad['win_change'] < -0.5 else ('up' if lad['win_change'] > 0.5 else 'flat')
    w_dir = 'down' if wil['win_change'] < -0.5 else ('up' if wil['win_change'] > 0.5 else 'flat')
    same_dir = (l_dir == w_dir)

    both_match_consensus = (
        (consensus_direction == 'bullish' and l_dir == 'down' and w_dir == 'down') or
        (consensus_direction == 'bearish' and l_dir == 'up' and w_dir == 'up')
    )

    if same_dir and both_match_consensus:
        if l_chg < 1.0 and w_chg > 3.0:
            result['conf_adj'] = -3
            result['warnings'].append(f'📐 立博谨慎(变{l_chg:.1f}%)·威廉激进(变{w_chg:.1f}%)→共识信号存疑-3')
        else:
            result['conf_adj'] = +5
            result['warnings'].append(f'📐 立博+威廉同向验证→共识信号可靠+5')
    elif not same_dir:
        if l_dir == 'flat' and w_dir != 'flat':
            result['conf_adj'] = -8
            result['warnings'].append(f'📐 立博未跟随(变{l_chg:.1f}%)·威廉主动(变{w_chg:.1f}%)→强分歧-8')
        else:
            result['conf_adj'] = -5
            result['warnings'].append(f'📐 立博({l_dir})与威廉({w_dir})反向→共识不可靠-5')
    elif same_dir and not both_match_consensus:
        result['conf_adj'] = -8
        result['warnings'].append(f'📐 立博+威廉同向但与共识背离→强反对-8')

    return result


def _check_weide_draw_anomaly(r, bookmakers):
    """P0-2: 韦德平赔异常检测 · 用变化幅度比较"""
    result = {'draw_risk_adj': 0, 'warnings': []}
    weide = _find_bookmaker(bookmakers, 'weide')
    wil = _find_bookmaker(bookmakers, 'william_hill')
    lad = _find_bookmaker(bookmakers, 'ladbrokes')
    if not weide or not wil:
        return result

    wd_draw_chg = weide['draw_change']
    wh_draw_chg = wil['draw_change']
    lad_draw_chg = lad['draw_change'] if lad else 0

    weide_more_bearish = (wd_draw_chg < wh_draw_chg - 2.0)
    draw_changes = [b['draw_change'] for b in bookmakers if abs(b['draw_change']) < 50]
    if len(draw_changes) < 3:
        return result
    market_mean = sum(draw_changes) / len(draw_changes)
    market_std = (sum((x - market_mean) ** 2 for x in draw_changes) / len(draw_changes)) ** 0.5
    lad_not_following = abs(lad_draw_chg) < 1.0

    if weide_more_bearish and market_std < 3.0 and lad_not_following:
        try:
            weide_init = float(weide.get('init_draw', 99))
            wil_init = float(wil.get('init_draw', 99))
            if weide_init < wil_init - 0.15:
                result['draw_risk_adj'] = 8
                result['warnings'].append(f'📐 韦德平赔降{abs(wd_draw_chg):.1f}%·初盘已偏低→诱盘嫌疑·平局风险+8')
            else:
                result['draw_risk_adj'] = 15
                result['warnings'].append(f'📐 韦德独降平赔{abs(wd_draw_chg):.1f}%·威廉仅{abs(wh_draw_chg):.1f}%→平局信号+15')
        except (ValueError, TypeError):
            result['draw_risk_adj'] = 15
            result['warnings'].append(f'📐 韦德独降平赔{abs(wd_draw_chg):.1f}%→平局信号+15')

    return result


def _check_exact_odds_match(bookmakers, consensus_direction):
    """P1-3: 赔率交叉一致检测 · ≥3家公司完全一致(精度0.01)+含锚定公司"""
    result = {'conf_adj': 0, 'warnings': []}
    if consensus_direction == 'bullish':
        key = 'now_win'
    elif consensus_direction == 'bearish':
        key = 'now_lose'
    else:
        return result

    from collections import Counter
    odds_values = []
    for b in bookmakers:
        try:
            val = float(b[key])
            if 1.1 < val < 50:
                odds_values.append((b['name'], round(val, 2)))
        except (ValueError, TypeError):
            pass

    rounded = [v for _, v in odds_values]
    counter = Counter(rounded)
    for value, count in counter.items():
        if count >= 5:
            matching_names = [n for n, v in odds_values if v == value]
            # 仅当锚定公司参与一致时才触发
            anchor_matching = [n for n in matching_names
                              if _find_bookmaker([{'name': n}], 'ladbrokes')
                              or _find_bookmaker([{'name': n}], 'william_hill')
                              or _find_bookmaker([{'name': n}], 'weide')]
            if len(anchor_matching) >= 3 and count >= 8:  # ≥3家锚定+≥8家总·过滤正常收敛
                result['conf_adj'] = -4
                result['warnings'].append(
                    f'📐 {len(anchor_matching)}家锚定公司+{count-len(anchor_matching)}家其他赔率完全一致({value})→集体炒作-4')
                break
    return result


def _check_aocai_divergence(r, bookmakers):
    """P1-4: 澳彩赔率盘口脱节检测"""
    result = {'conf_adj': 0, 'warnings': []}
    aocai = _find_bookmaker(bookmakers, 'aocai')
    if not aocai:
        return result
    try:
        home_odds = float(aocai['now_win'])
        odds_implied = 1 / home_odds
    except (ValueError, ZeroDivisionError):
        return result

    asian_implied_map = {
        -1.0: 0.28, -0.75: 0.35, -0.5: 0.42, -0.25: 0.45,
        0.0: 0.50, 0.25: 0.55, 0.5: 0.58, 0.75: 0.62, 1.0: 0.67,
        1.25: 0.72, 1.5: 0.76, 1.75: 0.80, 2.0: 0.84,
    }
    # V4.7.1fix: 从XLS数据提取盘口(而非不存在的xls_handicap_line)
    handicap = 0
    try:
        from xls_reader_xlrd import read_all_xls
        xls = read_all_xls(r.match_name)
        la = xls.get('asian', {}).get('line_analysis', {})
        raw_line = la.get('instant_line') or la.get('init_line')
        if raw_line is not None:
            handicap = abs(float(raw_line))
    except Exception:
        pass
    if handicap == 0:
        return result  # 无盘口数据·跳过
    handicap_key = round(handicap * 4) / 4
    asian_implied = asian_implied_map.get(handicap_key, 0.50)

    gap = abs(odds_implied - asian_implied)
    if gap > 0.12:  # V4.7.1: 放宽阈值(0.08→0.12·映射表离散误差)
        result['conf_adj'] = -5
        result['warnings'].append(
            f'📐 澳彩欧赔({odds_implied:.0%})与亚盘({asian_implied:.0%})脱节{gap:.0%}→矛盾信号-5')
    return result


def _apply_v471_bookmaker_checks(r) -> dict:
    """V4.7.1: 统一执行博彩公司分歧检测·带总调整上限"""
    MAX_ADJ = 12
    result = {'conf_adj': 0, 'warnings': [], 'draw_risk_adj': 0}
    bookmakers = getattr(r, '_euro_bookmakers', []) or []
    if not bookmakers or len(bookmakers) < 3:
        return result

    consensus_dir = getattr(r, 'xls_consensus_direction', 'neutral') or 'neutral'
    total = 0

    # P0-1: 锚定公司分歧
    p01 = _check_anchor_divergence(r, bookmakers, consensus_dir)
    if abs(total + p01['conf_adj']) <= MAX_ADJ:
        result['conf_adj'] += p01['conf_adj']; total += abs(p01['conf_adj'])
        result['warnings'].extend(p01['warnings'])

    # P0-2: 韦德平赔异常 (走draw_risk框架·不占conf_adj上限)
    p02 = _check_weide_draw_anomaly(r, bookmakers)
    result['draw_risk_adj'] = p02['draw_risk_adj']
    result['warnings'].extend(p02['warnings'])

    # P1-3: 赔率交叉一致
    p13 = _check_exact_odds_match(bookmakers, consensus_dir)
    if abs(total + p13['conf_adj']) <= MAX_ADJ:
        result['conf_adj'] += p13['conf_adj']; total += abs(p13['conf_adj'])
        result['warnings'].extend(p13['warnings'])

    # P1-4: 澳彩脱节
    p14 = _check_aocai_divergence(r, bookmakers)
    if abs(total + p14['conf_adj']) <= MAX_ADJ:
        result['conf_adj'] += p14['conf_adj']; total += abs(p14['conf_adj'])
        result['warnings'].extend(p14['warnings'])

    return result


def _build_structured(r: PreMatchReport):
    """V3.0: 生成结构化的预测输出"""
    # 🆕 V3.37: 平局风险评估 (必须在交叉验证前执行)
    _assess_draw_risk(r)

    # 🆕 V3.4: 交叉验证 (必须在structured构建前执行)
    _cross_validate_score_vs_rules(r)
    _cross_validate_cover_rate(r)

    # 🆕 V3.37: BIG级别动态置信度上限
    if r.gap_level == 'big':
        big_ceiling = 55  # 基础上限
        # 向上修正: 交叉验证支撑
        try:
            sp = r.score_prediction
            poisson_fav = max(getattr(sp, 'home_win_prob', 0) or 0,
                            getattr(sp, 'away_win_prob', 0) or 0)
            market_imp = 0
            bf = getattr(r, '_bf_raw_odds', {}) or {}
            if bf:
                bf_h = bf.get('home', 0) or 0
                bf_a = bf.get('away', 0) or 0
                if bf_h > 1.0 and bf_a > 1.0:
                    imp_h = 1/bf_h; imp_a2 = 1/bf_a
                    market_imp = max(imp_h, imp_a2) / (imp_h + imp_a2) * 100
            if poisson_fav >= 75 and market_imp >= 80:
                big_ceiling += 10  # → 65%
                r.v26_warnings.append(f'📈 BIG动态上限: 泊松{poisson_fav:.0f}%+市场{market_imp:.0f}%双支撑→上限+10')
        except Exception:
            pass
        # 向下修正: 过热/分歧/信号冲突
        if getattr(r, 'betfair_is_real_hot', False):
            # 🆕 V4.3: d12假过热豁免 — d12高信判假过热时跳过大BIG上限惩罚
            bs = getattr(r, 'books_structure', {}) or {}
            d12_hot = abs(bs.get('hot_index', 99) if isinstance(bs, dict) else getattr(bs, 'hot_index', 99))
            d12_pnl_conf = bs.get('pnl_confidence', 0) if isinstance(bs, dict) else getattr(bs, 'pnl_confidence', 0)
            if d12_hot < 15 and d12_pnl_conf > 0.8:
                r.v26_warnings.append(f'📚 d12假过热豁免: 热指{d12_hot:.0f}<15·PnL信{d12_pnl_conf:.1f}>0.8·跳过上限-10')
            else:
                big_ceiling -= 10
                r.v26_warnings.append(f'📉 BIG真过热→上限-10')
        if getattr(r, '_draw_risk', 'none') in ('critical', 'high'):
            big_ceiling -= 10
            r.v26_warnings.append(f'📉 平局风险{r._draw_risk}→上限-10')
        # 应用
        if r.v26_confidence > big_ceiling:
            r.v26_warnings.append(f'🔒 BIG上限裁剪: {r.v26_confidence}%→{big_ceiling}%')
            r.v26_confidence = max(25, big_ceiling)

    # 🆕 V3.7: 三行置信度输出 (模型信号·泊松胜率·市场隐含)
    try:
        poisson_win = 0
        home_wp = 0; away_wp = 0
        if r.score_prediction:
            home_wp = getattr(r.score_prediction, 'home_win_prob', 0) or 0
            away_wp = getattr(r.score_prediction, 'away_win_prob', 0) or 0
        bf = r._bf_raw_odds if hasattr(r, '_bf_raw_odds') else {}
        bf_home = bf.get('home', 0) or 0; bf_away = bf.get('away', 0) or 0
        bf_draw = bf.get('draw', 0) or 0
        # 🆕 V4.5: 兜底 — 500.com临场缺字段时从prob反推(prob始终有值)
        if (bf_draw <= 1.0 or bf_away <= 1.0) and hasattr(r, '_betfair_snapshots') and r._betfair_snapshots:
            last = r._betfair_snapshots[-1].get('betfair', {})
            dp = last.get('draw_prob', 0) or 0
            ap = last.get('away_prob', 0) or 0
            if dp > 0 and bf_draw <= 1.0: bf_draw = 1.0 / dp
            if ap > 0 and bf_away <= 1.0: bf_away = 1.0 / ap

        # V3.32fix: 确定预测赢家(按预测方向+赔率), 而非热方
        # 热方≠预测赢家 (西班牙VS沙特: 热方=沙特, 预测=热门胜=西班牙)
        pred = r.v26_prediction or ''
        hot_wins = any(w in pred for w in ['热门胜', '热门仍赢', '实力碾压'])
        hot_loses = any(w in pred for w in ['热门不胜', '热门可能不胜'])
        home_is_fav = (bf_home > 1.0 and bf_away > 1.0 and bf_home < bf_away)

        if hot_wins:
            # 预测热门胜 → 赢家=赔率低的强队(通常=热方, 但热方≠强队时例外)
            predicted_side = 'home' if home_is_fav else 'away'
        elif hot_loses:
            # 预测热门不胜 → 赢家=赔率高的弱队
            predicted_side = 'away' if home_is_fav else 'home'
        else:
            # 模糊预测 → 回退到热方
            predicted_side = r.betfair_hot_side if r.betfair_hot_side else 'home'

        poisson_win = home_wp if predicted_side == 'home' else away_wp

        if bf_home > 1.0 and bf_away > 1.0 and bf_draw > 1.0:
            # 🆕 V3.43fix: 市场隐含概率始终基于热门方(赔率低者)计算
            # 旧逻辑在hot_loses时取弱队概率(1/8.20=12%)→制造虚假背离
            imp_h = 1/bf_home; imp_a = 1/bf_away
            fav_imp = (imp_h / (imp_h + imp_a) * 100) if home_is_fav else (imp_a / (imp_h + imp_a) * 100)
            # fav_imp = 热门方赢球的市场隐含概率
            if hot_wins:
                market_imp = fav_imp        # 热门胜 → 热门方赢球概率
            elif hot_loses:
                market_imp = 100 - fav_imp  # 热门不胜 → 热门方不赢的概率(1-赢球概率)
            else:
                market_imp = max(fav_imp, 100 - fav_imp)  # 模糊→取较大值
        else:
            market_imp = 0
        # V4.7.1: 博彩公司分歧检测 — 锚定公司/韦德平赔/交叉一致/澳彩脱节
        v471 = _apply_v471_bookmaker_checks(r)
        if v471['conf_adj'] != 0:
            r.v26_confidence = max(15, r.v26_confidence + v471['conf_adj'])
            for w in v471['warnings']:
                if w not in r.v26_warnings:
                    r.v26_warnings.append(w)

        # 🆕 V3.8→V3.43: 市场锚定熔断 — 仅模型过于乐观时触发

        melt_applied = False
        if market_imp > 0 and poisson_win > 0 and r.v26_confidence > 0:
            divergence = abs(r.v26_confidence - market_imp)
            original_conf = r.v26_confidence
            # 🆕 V3.43: hot_loses场景下模型在看衰热门→不是"乐观"→不触发熔断
            if hot_loses:
                melt_note_label = '模型看衰热门·跳过熔断'
            elif market_imp > original_conf:
                # ── 🆕 V3.40: 市场比模型乐观 → 熔断=刹车·不跟庄·禁止向上修正 ──
                if divergence >= 25:
                    r.v26_confidence = original_conf
                    melt_note_label = '市场过热·模型拒绝跟庄'
                    r.v26_warnings.append(
                        f'🚨 市场隐含{market_imp:.0f}%显著高于模型{original_conf:.0f}%({divergence:.0f}点)'
                        f'→ 市场可能存在过度乐观/跟风泡沫'
                    )
                elif divergence >= 15:
                    r.v26_confidence = original_conf
                    melt_note_label = '市场过度乐观·模型维持原值'
                else:
                    melt_note_label = '市场略乐观·分歧在容忍范围'
                # 低信+市场极端 → 冷门预警
                if original_conf < 50 and market_imp > 85 and divergence > 30:
                    r._meltdown_caution = True
                    r.v26_warnings.append(
                        f'⚠️ 熔断保护: 模型低信({original_conf}%)+市场极端({market_imp:.0f}%)→冷门风险'
                    )
            elif original_conf > market_imp:
                # ── 模型比市场乐观 → 向市场靠拢(合理下调) ──
                if divergence >= 25:
                    r.v26_confidence = int((original_conf + market_imp) / 2)
                    melt_note_label = '模型乐观·向市场靠拢'
                elif divergence >= 15:
                    r.v26_confidence = int(original_conf * 0.7 + market_imp * 0.3)
                    melt_note_label = '中度分歧·偏向市场'
                else:
                    melt_note_label = ''
            else:
                melt_note_label = ''

            if melt_note_label:
                melt_applied = True
                _ctrace(r, f'熔断({original_conf}%→{r.v26_confidence}%)')
                r.v26_warnings.insert(0,
                    f'🌊 市场熔断: 模型{original_conf}%↔市场{market_imp:.0f}%背离{divergence:.0f}点→'
                    f'{melt_note_label}→锁定{r.v26_confidence}%')
        # 🆕 V3.15: 泊松-市场背离熔断 — 赔率市场定价扭曲检测
        poisson_melt = False
        if market_imp > 0 and poisson_win > 0:
            poisson_divergence = abs(poisson_win - market_imp)
            if poisson_divergence > 35:
                # 泊松与市场严重背离 → 市场可能扭曲(明星效应/恐慌投注)
                if not melt_applied:  # 避免双重熔断
                    original_conf = r.v26_confidence
                    r.v26_confidence = min(r.v26_confidence, 50)  # 强制定墙上限
                    r.v26_warnings.insert(0,
                        f'🌊🌊 泊松-市场熔断: 泊松胜率{poisson_win:.0f}%与市场{market_imp:.0f}%背离{poisson_divergence:.0f}点>35→置信度强制≤50%')
                poisson_melt = True
        if r.v26_confidence > 0:
            melt_note = ' [熔断]' if melt_applied else ''
            poisson_note = ' [收敛]' if poisson_melt else ''
            r.v26_warnings.insert(0,
                f'📊 三行置信: 模型信号{r.v26_confidence:.0f}%{melt_note} | 泊松胜率{poisson_win:.0f}%{poisson_note} | 市场隐含{market_imp:.0f}%')
            # 🆕 V3.35 P2-7: 置信度计算履历
            if r._confidence_trace:
                trace_parts = []
                for reason, val in r._confidence_trace:
                    trace_parts.append(f'{reason}={val}%')
                r.v26_warnings.insert(1, '📐 置信履历: ' + ' → '.join(trace_parts))
    except Exception:
        pass

    # 🆕 V3.10: 方向-概率对齐 — 热门胜但对手不败率更高时追加警告
    try:
        is_hot_win = any(w in (r.v26_prediction or '') for w in ['热门胜', '热门仍赢', '实力碾压']) and '⚠️' not in (r.v26_prediction or '')
        if is_hot_win and poisson_win > 0:
            underdog_no_lose = 100 - poisson_win
            if underdog_no_lose > poisson_win + 10:
                r.v26_warnings.insert(1,
                    f'⚠️ 方向-概率偏差: 预测热门胜但对手不败率≈{underdog_no_lose:.0f}%>{poisson_win:.0f}%·考虑热门不败')
    except Exception:
        pass

    # 🆕 V3.17: 方向-泊松背离检测
    direction_poisson_divergence = False
    if r.score_prediction and r.v26_prediction:
        sp = r.score_prediction
        hot_wins_v17 = any(w in r.v26_prediction for w in ['热门胜', '热门仍赢', '实力碾压'])
        if hot_wins_v17 and '⚠️' not in r.v26_prediction:
            # V3.32fix: 使用赔率判定预测赢家, 而非热方
            # 变量来自上方三行置信度try块 (Python函数作用域)
            try:
                _is_home_pred = home_is_fav if (bf_home > 0 and bf_away > 0) else (r.betfair_hot_side == 'home')
            except Exception:
                _is_home_pred = (r.betfair_hot_side == 'home')
            if _is_home_pred and sp.away_win_prob > sp.home_win_prob + 5:
                direction_poisson_divergence = True
                r.v26_warnings.insert(0,
                    f'⚠️⚠️ 方向-泊松冲突: 预测热门胜但泊松客胜{sp.away_win_prob:.0f}%>主胜{sp.home_win_prob:.0f}%→降级处理')
            elif not _is_home_pred and sp.home_win_prob > sp.away_win_prob + 5:
                direction_poisson_divergence = True
                r.v26_warnings.insert(0,
                    f'⚠️⚠️ 方向-泊松冲突: 预测热门胜但泊松主胜{sp.home_win_prob:.0f}%>客胜{sp.away_win_prob:.0f}%→降级处理')
        if direction_poisson_divergence:
            r.v26_confidence = min(r.v26_confidence, 50)
            r.v26_warnings.insert(1, '🔺 方向分歧·置信度强制≤50%·建议观望')

    # ══════════════════════════════════════════════════════════
    # 🆕 V4.4: 高信平局二次校验 — 高置信度时平局信号未充分扣分
    # ══════════════════════════════════════════════════════════
    if r.v26_confidence >= 70 and '⚠️ 不预测' not in r.v26_prediction:
        draw_risk = getattr(r, '_draw_risk', 'none')
        draw_score = getattr(r, '_draw_risk_score', 0)
        dc_pct = abs(r.draw_collapse.get('avg_change', 0)) if r.draw_collapse else 0
        if draw_risk in ('critical', 'high') or draw_score >= 30 or dc_pct >= 5:
            penalty = 10 if draw_risk == 'critical' else 5
            r.v26_confidence = max(50, r.v26_confidence - penalty)
            r.v26_warnings.append(
                f'🔵 高信平局校验: 平局风险{draw_risk}(分{draw_score})→置信度-{penalty}%'
            )

    # ══════════════════════════════════════════════════════════
    # 🆕 V4.6: 诱平前置过滤 — 平局升级前拦截
    # ══════════════════════════════════════════════════════════
    _draw_trap = None
    _draw_upgrade_blocked = False
    if r.draw_collapse and r.draw_collapse.get('severity') == 'critical':
        try:
            from trap_odds_detection import detect_draw_trap

            # 构建上下文
            _dt_context = {
                'is_ko': True,  # 淘汰赛默认
                'is_host': getattr(r, '_is_host', False),
                'form_strong': False,
                'midfield_gap': 0,
            }
            # 东道主检测
            if hasattr(r, 'venue') and r.venue:
                _dt_context['is_host'] = ('墨西哥' in str(r.venue) or '美国' in str(r.venue))
            # 状态强势
            if hasattr(r, 'form_diff') and r.form_diff is not None and isinstance(r.form_diff, dict):
                _dt_context['form_strong'] = abs(r.form_diff.get('form_edge', 0)) >= 2.0
            # 中场差距
            if hasattr(r, 'midfield_rating_home') and hasattr(r, 'midfield_rating_away'):
                _dt_context['midfield_gap'] = r.midfield_rating_home - r.midfield_rating_away

            # 大小球趋势
            _totals_trend = 'stable'
            if hasattr(r, '_totals_prediction') and r._totals_prediction:
                _totals_trend = r._totals_prediction.get('trend', 'stable')

            # 伤病时效
            _injury_ctx = {}
            if hasattr(r, '_injury_impact') and r._injury_impact:
                _injury_ctx = {
                    'last_updated_home': r._injury_impact.get('last_updated_home', ''),
                    'last_updated_away': r._injury_impact.get('last_updated_away', ''),
                }

            _draw_trap = detect_draw_trap(
                draw_collapse=r.draw_collapse,
                xls_consensus_direction=getattr(r, 'xls_consensus_direction', 'neutral'),
                betfair_cold=getattr(r, 'betfair_cold', 0) or 0,
                hot_side=getattr(r, 'betfair_hot_side', 'home') or 'home',
                gap_level=getattr(r, 'gap_level', 'moderate') or 'moderate',
                match_context=_dt_context,
                totals_trend=_totals_trend,
                injury_impact=_injury_ctx,
            )

            if _draw_trap['action'] == 'abstain':
                # severe → 不触发平局升级·输出回避
                _draw_upgrade_blocked = True
                _draw_trap_warning = '⚠️ 诱平嫌疑·无建议: ' + _draw_trap.get('warning', '')
                r.v26_warnings.append(_draw_trap_warning)
            elif _draw_trap['action'] == 'downgrade':
                # mild → 平局升级降级·保留风险标记
                _draw_upgrade_blocked = True
                r.v26_warnings.append(
                    '🟡 平局信号被诱平过滤·建议观望: ' + _draw_trap.get('warning', '')
                )
                if '平局' not in r.v26_prediction:
                    r.v26_prediction += ' (平局风险·诱平过滤)'
        except ImportError:
            pass

    # 🆕 V4.4: 平局独立升级 — 三触发条件
    # ══════════════════════════════════════════════════════════
    _draw_upgraded = False
    if r.score_prediction and '⚠️ 不预测' not in r.v26_prediction and not _draw_upgrade_blocked:
        sp = r.score_prediction
        draw_prob = getattr(sp, 'draw_prob', 0) or 0
        home_prob = getattr(sp, 'home_win_prob', 0) or 0
        away_prob = getattr(sp, 'away_win_prob', 0) or 0

        # 触发A: 泊松平局≥30% + 平赔暴跌critical
        dc_severity = r.draw_collapse.get('severity', '') if r.draw_collapse else ''
        trigger_a = draw_prob >= 30 and dc_severity == 'critical'

        # 触发B: 泊松平局同时>主胜+8pp 且 >客胜+8pp (V4.4: +5→+8 收紧防误杀)
        trigger_b = draw_prob > home_prob + 8 and draw_prob > away_prob + 8

        # EXTREME排除: EXTREME差距过大·平局升级不可靠
        is_extreme = r.gap_level == 'extreme'

        # 触发C: 双方平局即可出线
        trigger_c = getattr(r, '_both_draw_qualified', False)

        if (trigger_a or trigger_b or trigger_c) and not is_extreme:
            old_pred = r.v26_prediction
            r.v26_prediction = '⚠️ 平局倾向'
            triggers = []
            if trigger_b: triggers.append('泊松平局{:.0f}%为最可能'.format(draw_prob))
            if trigger_a: triggers.append('平赔暴跌critical')
            if trigger_c: triggers.append('双方平局即出线')
            r.v26_rule = '平局升级: ' + ' + '.join(triggers)

            # 🆕 V4.4: 分级置信度上限
            if trigger_b:
                draw_ceiling = 60  # 概率驱动·信号最强
            elif trigger_a:
                draw_ceiling = 55  # 概率+市场双确认
            else:
                draw_ceiling = 50  # 赛制驱动
            r.v26_confidence = min(r.v26_confidence, draw_ceiling)
            r.v26_warnings.append(
                f'🔵 平局升级: {r.v26_rule}→置信度上限{draw_ceiling}%'
            )
            _draw_upgraded = True

    # ══════════════════════════════════════════════════════════
    # 🆕 V4.4: 灰色区间标记 (40-50%·准确率仅44%)
    # ══════════════════════════════════════════════════════════
    if not _draw_upgraded and 40 <= r.v26_confidence < 50 and '⚠️ 不预测' not in r.v26_prediction:
        r.v26_warnings.append(
            f'🟡 灰色区间({r.v26_confidence:.0f}%): 信号矛盾·建议视为平局倾向或观望'
        )
        if '平局' not in r.v26_prediction:
            r.v26_prediction += ' (平局风险·灰区)'

    # Determine winner
    winner = None
    if '⚠️ 平局倾向' in r.v26_prediction:
        winner = 'draw'
    elif '热门胜' in r.v26_prediction and '⚠️' not in r.v26_prediction and not direction_poisson_divergence:
        winner = r.betfair_hot_side if r.betfair_hot_side else 'home'
    elif direction_poisson_divergence:
        winner = 'direction_divergence'  # 🆕 V3.17: 方向分歧
    elif '⚠️ 热门不胜' in r.v26_prediction:
        winner = 'draw_or_underdog'
    elif '客胜' in r.v26_prediction:
        winner = 'away'

    # Cover assessment
    cover = None
    if r.xls_cover_rate > 0:
        if getattr(r, '_cover_depth_forced', False):
            cover = 'borderline'  # 🆕 V3.4: 小盘口强制边缘 (回测88%)
        elif r.xls_cover_rate >= 50:
            cover = 'likely_cover'
        elif r.xls_cover_rate >= 30:  # V3.4: 35→30 收紧不穿盘阈值
            cover = 'borderline'
        else:
            cover = 'unlikely_cover'

    score_data = None
    if r.score_prediction:
        sp = r.score_prediction
        score_data = {
            'expected_goals': {'home': sp.expected_goals_home, 'away': sp.expected_goals_away, 'total': sp.total_goals_expected},
            'win_probs': {'home': sp.home_win_prob, 'draw': sp.draw_prob, 'away': sp.away_win_prob},
            'most_likely': sp.most_likely,
            'most_likely_prob': sp.most_likely_prob,
            'top_scores': [{'score': s, 'prob': round(p * 100, 1)} for s, p in sp.top_scores[:6]],
            'cover_risk': sp.cover_risk,           # 🆕 V4.2 P1
            'cover_risk_prob': sp.cover_risk_prob,  # 🆕 V4.2 P1
        }

    # 🆕 V3.42: 大额卖单硬限制 — 单方向>1M卖单→置信度上限60%
    # 无论什么路径·只要检测到大额卖单就触发
    if getattr(r, 'betfair_big_sell', False) and getattr(r, 'betfair_big_sell_volume', 0) >= CONF.big_sell_hard_cap:
        if r.v26_confidence > CONF.big_sell_confidence_ceiling:
            r.v26_warnings.append(
                f'🔴 大额卖单{r.betfair_big_sell_volume/1e6:.1f}M检测'
                f'→置信度上限{CONF.big_sell_confidence_ceiling}%'
                f'(原{r.v26_confidence}%→{CONF.big_sell_confidence_ceiling}%)'
            )
            r.v26_confidence = CONF.big_sell_confidence_ceiling

    r.structured = {
        'winner': winner or 'unknown',
        'confidence': r.v26_confidence,
        'cover_rate': r.xls_cover_rate,
        'cover_assessment': cover,
        'score_predictions': r.v26_score_predictions,
        'score_probabilities': score_data,  # 🆕 V3.3
        'gap_level': r.gap_level,
        'rule': r.v26_rule,
        'signals': dict(r.signal_matrix),
        'warnings': list(r.v26_warnings),
        'xls_trend_alert': r.xls_trend.alert_level if r.xls_trend else 'none',
    }


def _extract_home(match_name: str) -> str:
    """从中文比赛名提取主队英文名 (仅搜索VS前面的部分)"""
    home_part = match_name.split('VS')[0].strip()

    mapping = {
        '法国': 'France', '塞内加尔': 'Senegal',
        '伊拉克': 'Iraq', '挪威': 'Norway',
        '阿根廷': 'Argentina', '阿尔及利亚': 'Algeria',
        '奥地利': 'Austria', '约旦': 'Jordan',
        '西班牙': 'Spain', '佛得角': 'Cape Verde',
        '比利时': 'Belgium', '埃及': 'Egypt',
        '沙特': 'Saudi Arabia', '乌拉圭': 'Uruguay',
        '伊朗': 'Iran', '新西兰': 'New Zealand',
        '巴西': 'Brazil', '摩洛哥': 'Morocco',
        '海地': 'Haiti', '苏格兰': 'Scotland',
        '澳大利亚': 'Australia', '土耳其': 'Turkey',
        '卡塔尔': 'Qatar', '瑞士': 'Switzerland',
        '加拿大': 'Canada', '波黑': 'Bosnia & Herzegovina',
        '美国': 'USA', '巴拉圭': 'Paraguay',
        '荷兰': 'Netherlands', '日本': 'Japan',
        '德国': 'Germany', '库拉索': 'Curaçao',
        '科特迪瓦': "Ivory Coast", '厄瓜多尔': 'Ecuador',
        '瑞典': 'Sweden', '突尼斯': 'Tunisia',
        '墨西哥': 'Mexico', '南非': 'South Africa',
        '韩国': 'South Korea', '捷克': 'Czech Republic',
        '葡萄牙': 'Portugal', '民主刚果': 'DR Congo',
        '英格兰': 'England', '克罗地亚': 'Croatia',
        '加纳': 'Ghana', '巴拿马': 'Panama',
        '乌兹别克斯坦': 'Uzbekistan', '哥伦比亚': 'Colombia',
    }
    for cn, en in mapping.items():
        if cn in home_part:
            return en
    return home_part


def _extract_away(match_name: str) -> str:
    """从中文比赛名提取客队英文名 (仅搜索VS后面的部分)"""
    parts = match_name.split('VS')
    away_part = parts[-1].strip() if len(parts) > 1 else match_name

    mapping = {
        '塞内加尔': 'Senegal', '挪威': 'Norway',
        '阿尔及利亚': 'Algeria', '约旦': 'Jordan',
        '佛得角': 'Cape Verde', '埃及': 'Egypt',
        '乌拉圭': 'Uruguay', '新西兰': 'New Zealand',
        '摩洛哥': 'Morocco', '苏格兰': 'Scotland',
        '土耳其': 'Turkey', '瑞士': 'Switzerland',
        '波黑': 'Bosnia & Herzegovina', '巴拉圭': 'Paraguay',
        '日本': 'Japan', '库拉索': 'Curaçao',
        '厄瓜多尔': 'Ecuador', '突尼斯': 'Tunisia',
        '南非': 'South Africa', '捷克': 'Czech Republic',
        '民主刚果': 'DR Congo', '克罗地亚': 'Croatia',
        '巴拿马': 'Panama', '哥伦比亚': 'Colombia',
    }
    for cn, en in mapping.items():
        if cn in away_part:
            return en
    return away_part


def format_report(r: PreMatchReport) -> str:
    """格式化输出报告"""
    lines = [
        f"{'='*60}",
        f"  📊 {r.match_name} · V2.10赛前报告",
        f"  生成时间: {r.generated_at}",
        f"{'='*60}",
        "",
        "── 实力差距 ──",
        f"  级别: {r.gap_level.upper() or '(未计算·需手动输入FIFA排名)'}",
    ]
    if r.fifa_rank_gap:
        lines.append(f"  排名差: {r.fifa_rank_gap} · 身价比: {r.squad_value_ratio:.1f}x")

    lines += [
        "",
        "── XLS数据 ──",
        f"  {r.xls_summary or '(无XLS数据)'}",
        f"  共识: {r.xls_consensus_direction} {r.xls_consensus_pct:+.1f}% [{r.xls_consensus_source}/{r.xls_consensus_confidence}]",
        f"  博彩公司: {r.xls_bookmakers}家",
    ]
    # 🆕 V3.34: 竞彩赔率栏 (与百家欧赔并列)
    jh = getattr(r, 'jingcai_handicap_odds', {}) or {}
    if jh.get('win'):
        lines.append(f"  🎫 竞彩让球({jh.get('line','?')}): W{jh['win']:.2f}/D{jh['draw']:.2f}/L{jh['lose']:.2f} ({jh.get('source','')})")
    lines += [
        "",
        "── 赔率趋势 (20家) ──",
        f"  主: {r.odds_home_chg:+.2f}%  平: {r.odds_draw_chg:+.2f}%  客: {r.odds_away_chg:+.2f}%",
    ]

    if r.odds_signals:
        for s in r.odds_signals:
            lines.append(f"  ⚡ {s}")

    # 🆕 V3.34: 竞彩总进球赔率 (手动配置)
    _totals_json = Path(r'C:\Users\A\PyCharmMiscProject\totals_odds_config.json')
    _totals_cfg = {}
    if _totals_json.exists():
        try:
            import json as _json
            with open(_totals_json, 'r', encoding='utf-8') as _f:
                _totals_cfg = _json.load(_f)
        except Exception:
            pass
    _totals_entry = _totals_cfg.get(r.match_name, {})
    if _totals_entry.get('goals'):
        _goals = _totals_entry['goals']
        lines += [
            "",
            "── 竞彩总进球 ──",
            f"  0球:{_goals.get('0','?')} | 1球:{_goals.get('1','?')} | 2球:{_goals.get('2','?')} | 3球:{_goals.get('3','?')}",
            f"  4球:{_goals.get('4','?')} | 5球:{_goals.get('5','?')} | 6球:{_goals.get('6','?')} | 7+:{_goals.get('7+','?')}",
            f"  ({_totals_entry.get('source','竞彩')}·{_totals_entry.get('updated','手动')})",
        ]

    lines += [
        "",
        "── 必发数据 ──",
        f"  冷热: {r.betfair_cold:+.0f}  资金热方: {r.betfair_hot_side}" +
        (f" ⚠️赔率热门为{r.odds_favorite}" if r.odds_favorite and r.odds_favorite != r.betfair_hot_side else ""),
        f"  真过热: {'是' if r.betfair_is_real_hot else '否'}" +
        (f" → dimension12覆盖·假过热" if r.betfair_is_real_hot and r.books_structure and not r.books_structure.get('is_real_hot', True) else ""),
        f"  共识污染: {'⚠️ 是' if r.betfair_pollution else '✅ 否'} (差{r.betfair_pollution_gap:.1f}%)",
    ]
    if r.betfair_big_sell:
        lines.append(f"  🔴 大额卖单: {r.betfair_big_sell_count}笔·共{r.betfair_big_sell_volume:,.0f}")

    # V2.6 新信号
    if r.unanimity.get('triggered'):
        lines.append(f"  🔴 全票通过: {r.unanimity['ratio']:.0%}博彩公司{r.unanimity['direction']}·{r.unanimity['strength']}")
    if r.draw_collapse.get('triggered'):
        lines.append(f"  🔴🔴 平赔暴跌: {r.draw_collapse['avg_change']:.1f}% ({r.draw_collapse['down_count']}家)·{r.draw_collapse['severity']}")
    if r.xls_bf_divergence.get('divergence'):
        lines.append(f"  ⚠️ XLS-必发背离: {r.xls_bf_divergence['detail']}")

    # 三条件检查
    if r.three_conditions:
        tc = r.three_conditions
        # V3.32fix: 区分近期爆冷(阻断c)与历史爆冷(已过期·不阻断)
        c_pass = tc['conditions']['c_no_giant_killing']
        recent = tc.get('recent_killings', [])
        old = tc.get('old_killings', [])
        if recent:
            c_detail = f"❌ 近5年: {', '.join(recent)}"
        elif old:
            c_detail = f"✅ (5年外·已过期: {', '.join(old)})"
        elif tc['data']['giant_killings']:
            c_detail = f"✅ ({', '.join(tc['data']['giant_killings'])})"
        else:
            c_detail = "✅ (无)"
        lines += [
            "",
            "── BIG三条件 (对手质量) ──",
            f"  (a) 排名60+: {'✅' if tc['conditions']['a_rank60plus'] else '❌'} (排名{tc['data']['rank']})",
            f"  (b) 无五大射手: {'✅' if tc['conditions']['b_no_top5_scorer'] else '❌'} ({', '.join(tc.get('scorers', tc['data']['top5_players'])) or '无'})",
            f"  (c) 无爆冷史(3年): {c_detail}",
            f"  结果: {tc['passed']}/3 → {tc['rule']}",
        ]
        if tc['data'].get('notes'):
            lines.append(f"  📝 {tc['data']['notes']}")

    # MOD威胁
    if r.moderate_threat and r.moderate_threat.get('has_goal_threat'):
        mt = r.moderate_threat
        lines.append(f"  ⚠️ MOD进攻威胁: {', '.join(mt['top_players'])} (场均{mt['goals_per_game']}球) → {mt['rule']}")

    # 🆕 V3.2 大小球预测
    tp = r._totals_prediction
    if tp:
        if tp['confidence'] < 50:
            dir_label = '⚠️ 信号不足'
            flip_mark = ''
            _tc = tp['confidence']
            low_conf_mark = f' (信{_tc}%<50%)'
        else:
            dir_label = '大球' if tp['direction'] == 'over' else ('小球' if tp['direction'] == 'under' else '均衡')
            flip_mark = '⚠️翻转' if tp.get('flipped') else ''
            low_conf_mark = ' 🔍仅供参考' if tp.get('low_confidence') else ''
        # 🆕 V3.16: 附加裁判大小球修正
        ref_ou_mark = ''
        if r.referee_result and r.referee_result.get('referee'):
            ref_ou = r.referee_result.get('over_under_adj', 0.0) or 0.0
            if abs(ref_ou) > 0.005:
                ref_ou_mark = f' | 裁判修正: {ref_ou:+.2f}'
        lines.append(f"  大小球: {dir_label} {flip_mark}{low_conf_mark} (盘口{tp['line']:.1f}|趋势{'📈升' if tp['trend']=='up' else '📉降' if tp['trend']=='down' else '➡️稳'} | 置信度{tp['confidence']}%{ref_ou_mark})")
        if tp.get('adjustments'):
            for adj in tp['adjustments']:
                lines.append(f"    ↳ {adj}")
        if tp.get('flip_note'):
            lines.append(f"    ↳ {tp['flip_note']}")

    # 🆕 V3.3: 比分概率预测 (泊松模型)
    if r.score_prediction:
        lines.append(f"")
        lines.append(format_score_output(r.score_prediction))
    elif r.v26_score_predictions:
        lines.append(f"  比分参考: {', '.join(r.v26_score_predictions)}")

    # 🆕 V4.6: 进球分布 — 泊松模型 (V4.5.1 输出重构·弃用二值建议·展示覆盖场景)
    try:
        sp = r.score_prediction
        if sp and getattr(sp, 'goal_distribution', None):
            gd = sp.goal_distribution
            u0 = gd.get(0, 0); u1 = u0 + gd.get(1, 0)
            u2 = u1 + gd.get(2, 0); u3 = u2 + gd.get(3, 0)
            u4 = u3 + sum(gd.get(k, 0) for k in range(4, 10))
            # 逐球概率
            g0 = round(gd.get(0,0)*100); g1 = round(gd.get(1,0)*100)
            g2 = round(gd.get(2,0)*100); g3 = round(gd.get(3,0)*100)
            g4 = round(gd.get(4,0)*100); g5p = round((1 - u3 - gd.get(4,0))*100)
            # 最可能区间
            if gd.get(2,0) >= gd.get(3,0):
                best = '1-2球'; best_p = round((gd.get(1,0) + gd.get(2,0)) * 100)
            else:
                best = '2-3球'; best_p = round((gd.get(2,0) + gd.get(3,0)) * 100)
            # 覆盖场景概率
            cov_1_3 = round((gd.get(1,0) + gd.get(2,0) + gd.get(3,0)) * 100)
            cov_1_4 = round(cov_1_3 + g4)
            cov_2_3 = round((gd.get(2,0) + gd.get(3,0)) * 100)
            cov_u3 = round(u3 * 100)
            # 大小球参照
            totals_dir = getattr(r, '_totals_prediction', {}) or {}
            td_raw = totals_dir.get('direction', '') or ''
            tc = totals_dir.get('confidence', 0) or 0
            td_cn = {'under': '小球', 'over': '大球', 'neutral': '信号不足'}.get(td_raw, td_raw)
            logic_parts = []
            if getattr(r, '_totals_line', 0) > 0: logic_parts.append(f'盘口{r._totals_line:.1f}')
            logic_parts.append(f'纯净xG总{sp.pure_xg_home + sp.pure_xg_away:.2f}')
            # ── 输出 ──
            lines.append(f'📊 进球分布 (泊松模型·基于赔率隐含λ)')
            lines.append(f'  最可能区间: {best} ({best_p}%)')
            lines.append(f'   | 0球 {g0}% | 1球 {g1}% | 2球 {g2}% | 3球 {g3}% | 4球 {g4}% | 5+球 {g5p}% |')
            lines.append(f'  ⚠️ 泊松模型倾向低估极端值·回测59场准确率55.9%')
            lines.append(f'')
            lines.append(f'📐 覆盖场景 (模型概率·赔率请自行对照)')
            lines.append(f'  覆盖1-3球: {cov_1_3}%  |  覆盖1-4球: {cov_1_4}%  |  覆盖2-3球: {cov_2_3}%  |  ≤3球: {cov_u3}%')
            if td_raw:
                logic_str = '·'.join(logic_parts)
                lines.append(f'  大小球参照: {td_cn} {tc}% · 逻辑: {logic_str}')
            lines.append(f'')
            lines.append(f'💡 模型在进球数维度校准低于赛果维度(75.5% vs 55.9%)·不做二值建议')
    except Exception:
        pass

    lines += [
        "",
        f"── V2.7规则 ──",
        f"  规则: {r.v26_rule}",
        f"  预测: {r.v26_prediction or '(根据额外信号判定)'}",
        f"  置信度: {round(r.v26_confidence)}% (动态·信号加权)",
    ]
    # 🆕 V3.2: 弱信号警告
    if r.v26_confidence < 60 and r.v26_confidence > 0:
        lines.append(f"  ⚠️ 低置信度({r.v26_confidence}%)·信号不足·谨慎参考")
    # 🆕 穿盘率展示
    if r.xls_cover_rate > 0:
        # 🆕 V4.5 P1: 穿盘参照系分离 — 亚盘 vs 竞彩
        try:
            hc_str_v17 = getattr(r, 'xls_handicap', '') or ''
            import re as _re_v17
            hc_m_v17 = _re_v17.search(r'(\d+\.?\d*)', str(hc_str_v17).replace('让-', '').replace('让', ''))
            hc_val_v17 = float(hc_m_v17.group(1)) if hc_m_v17 else 0.75
        except Exception:
            hc_val_v17 = 0.75
        # 竞彩穿盘率 (基于让球指数·需赢X球全赢)
        jc_cover = r.xls_cover_rate
        adj_note = f' (原始{r.xls_cover_rate_raw:.0f}%→动态{jc_cover:.0f}%)' if r.xls_cover_rate_raw > 0 and abs(r.xls_cover_rate_raw - jc_cover) > 1 else ''
        if getattr(r, '_cover_depth_forced', False):
            lines.append(f"  亚盘穿盘: 让{hc_val_v17:.2f}球 → 赢1球赢半·难度较低" + (' (非主盘口)' if hc_val_v17 < 0.75 else ''))
            lines.append(f"  竞彩穿盘率参考: {jc_cover:.0f}%{adj_note} (让1.0球·需赢2球全赢·非亚盘主盘口)")
        else:
            # 亚盘为主盘口时的正常输出
            if jc_cover < 30:
                cover_label = '🔴 大概率不穿盘'
            elif jc_cover < 50:
                cover_label = '🟡 可能不穿盘'
            else:
                cover_label = '🟢 可能穿盘'
            lines.append(f"  亚盘穿盘: 让{hc_val_v17:.2f}球 · 竞彩穿盘率: {jc_cover:.0f}%{adj_note} → {cover_label}")
        # 🆕 V3.34: 竞彩让球赔率
        lines.append(f"    ↳ 基于竞彩让球盘口·与亚盘属不同维度")
        # 🆕 V3.4: 小盘口V2.6方向提示
        if getattr(r, '_cover_depth_forced', False):
            pred = r.v26_prediction or ''
            if any(w in pred for w in ['热门胜', '热门仍赢']):
                lines.append(f"    ↳ 🎲 小盘口·V2.6预测热门胜→倾向穿盘(仅供参考)")
            elif any(w in pred for w in ['热门不胜', '热门可能不胜']):
                lines.append(f"    ↳ 🎲 小盘口·V2.6预测热门不胜→倾向不穿(仅供参考)")

    if r.v26_warnings:
        for w in r.v26_warnings:
            lines.append(f"  ⚠️ {w}")

    # 🆕 V4.5: 初盘评估 — 判断开盘和后续调整是否合理
    _opening_note = ''
    try:
        from xls_reader_xlrd import _find_all_xls_versions
        eu_versions = _find_all_xls_versions(r.match_name, '(世界杯)欧洲数据.xls')
        if len(eu_versions) >= 2:
            import xlrd as _xlrd_op
            wb1 = _xlrd_op.open_workbook(eu_versions[0][0])
            sh1 = wb1.sheet_by_index(0)
            wb2 = _xlrd_op.open_workbook(eu_versions[-1][0])
            sh2 = wb2.sheet_by_index(0)
            first = last = None
            for wb, sh in [(wb1, sh1), (wb2, sh2)]:
                for _row in range(min(sh.nrows, 40)):
                    if str(sh.cell_value(_row, 0) or '').strip() == '平均值' and _row+1 < sh.nrows:
                        odds = (float(sh.cell_value(_row+1,1)), float(sh.cell_value(_row+1,3)))
                        if first is None: first = odds
                        else: last = odds
                        break
            if first and last:
                home_is_fav = first[0] < first[1]  # 开盘时主队是否热门
                fav_first = first[0] if home_is_fav else first[1]
                fav_last = last[0] if home_is_fav else last[1]
                dog_first = first[1] if home_is_fav else first[0]
                dog_last = last[1] if home_is_fav else last[0]
                fav_ch = (fav_last - fav_first) / fav_first * 100
                dog_ch = (dog_last - dog_first) / dog_first * 100
                rank_gap = abs(getattr(r, 'fifa_rank_gap', 30) or 30)
                # 热门或冷门赔率未明显变动→跳过比率判定
                if abs(fav_ch) <= 0.1 or abs(dog_ch) <= 0.1:
                    _opening_note = (f'📐 初盘评估: 赔率变动不显著 '
                                    f'(热门{fav_first:.2f}→{fav_last:.2f}·冷门{dog_first:.2f}→{dog_last:.2f}·'
                                    f'排名差{rank_gap})')
                else:
                    ratio = abs(dog_ch / fav_ch)
                    # 阈值: rank_gap<15→2.5, <30→3.0, ≥30→4.0; 0.7系数为略高线
                    if rank_gap < 15: threshold = 2.5
                    elif rank_gap < 30: threshold = 3.0
                    else: threshold = 4.0
                    if ratio > threshold:
                        judgment = '⚠️过度调整'
                    elif ratio > threshold * 0.7:
                        judgment = '🟡略高'
                    else:
                        judgment = '✅合理'
                    _opening_note = (f'📐 初盘评估: {judgment} (热门{fav_first:.2f}→{fav_last:.2f}·'
                                    f'冷门{dog_first:.2f}→{dog_last:.2f}·比率{ratio:.1f}x·排名差{rank_gap})')
    except Exception:
        pass
    if _opening_note: lines.append(_opening_note)

    lines += [
        "",
        "── 信号矩阵 ──",
    ]
    for k, v in r.signal_matrix.items():
        lines.append(f"  {k}: {v}")

    # 🆕 V4.5 P3: 剔除测试因子排序 — 从warnings中提取调整量, 估算各因子影响力
    _factor_impacts = []
    import re as _re_p3
    _skip_tags = {'穿盘率', '校准', '置信履历', '三行置信', '交叉验证', '📐', '小盘口', '市场熔断', '📚'}
    for w in r.v26_warnings:
        # 跳过内部流程标记和非信号因子
        if any(t in w for t in _skip_tags):
            continue
        # 提取百分比调整: 调整-X% / 净影响-X% / +X% / ×0.X
        pct_matches = _re_p3.findall(r'(?:调整|净影响|→|差)[^\d]*?([+-]?\d+\.?\d*)\s*%', w)
        mult_matches = _re_p3.findall(r'[×x]\s*(0?\.\d+)', w)
        adj_val = 0.0
        if pct_matches:
            adj_val = float(pct_matches[-1])
        elif mult_matches:
            adj_val = (float(mult_matches[-1]) - 1.0) * 100
        if abs(adj_val) > 0.5:
            ablation_delta = abs(r.v26_confidence - r.v26_confidence / (1.0 + adj_val / 100))
            if ablation_delta > 0.3:
                # 提取标签: 跳过emoji/符号·取第一个有意义词
                tag = w.strip()
                for sep in [': ', '：', ' (']:
                    if sep in tag:
                        tag = tag.split(sep, 1)[1] if sep == ': ' or sep == '：' else tag.split(sep, 1)[0]
                        break
                # 去掉前缀emoji/符号
                tag = _re_p3.sub(r'^[^a-zA-Z一-鿿]+', '', tag)
                tag = tag[:20]
                _factor_impacts.append((tag, ablation_delta, adj_val, w[:100]))
    if _factor_impacts:
        _factor_impacts.sort(key=lambda x: x[1], reverse=True)
        lines.append("")
        lines.append("── 信号影响力排序 (剔除测试估算) ──")
        for i, (tag, delta, adj, desc) in enumerate(_factor_impacts[:6], 1):
            arrow = '↘' if adj < 0 else '↗'
            lines.append(f"  {i}. {tag} ({adj:+.1f}%{arrow}) → 剔除后置信度变动 {delta:.0f}pp  |  {desc}")
        if len(_factor_impacts) > 6:
            lines.append(f"  ... 共{len(_factor_impacts)}个因子·仅显示前6")

    # 🆕 V2.15 XLS跨版本趋势
    if r.xls_trend and r.xls_trend.analyzed:
        lines += [
            "",
            f"── XLS历史趋势 ({r.xls_trend.total_versions}版) ──",
            f"  {trend_summary(r.xls_trend)}",
        ]
        if r.xls_trend.cover_rate_trend != 'stable':
            lines.append(f"  穿盘率: {r.xls_trend.cover_rate_first:.1f}%→{r.xls_trend.cover_rate_last:.1f}% ({r.xls_trend.cover_rate_change:+.1f}pp)")
        if r.xls_trend.consensus_trend not in ('stable', ''):
            lines.append(f"  共识: {r.xls_trend.consensus_first:+.1f}%→{r.xls_trend.consensus_last:+.1f}% [{r.xls_trend.consensus_trend}]")
        if r.xls_trend.totals_trend == 'shrinking':
            lines.append(f"  大小球: {r.xls_trend.totals_line_first:.1f}→{r.xls_trend.totals_line_last:.1f}")
        if r.xls_trend.signals:
            for sig in r.xls_trend.signals:
                lines.append(f"  {sig}")

    # 🆕 V4.5 P2: 必发跨版本趋势
    bf_trend = getattr(r, 'betfair_trend', None)
    if bf_trend and bf_trend.versions_analyzed >= 3:
        lines += [
            "",
            f"── 必发趋势 ({bf_trend.versions_analyzed}版) ──",
            f"  冷热: {bf_trend.cold_early:.0f}→{bf_trend.cold_late:.0f} ({bf_trend.cold_trend}) | "
            f"PnL: {bf_trend.pnl_trend} | "
            f"资金方向: {'稳定' if bf_trend.money_side_stable else '⚠️摇摆'} | "
            f"新增卖单: {bf_trend.big_sell_new}笔",
            f"  → {bf_trend.summary}",
        ]

    # ── V2.9 新增维度 ──
    if r.venue:
        venue = r.venue
        indoor_str = '室内' if venue.get('indoor') else '室外'
        lines += [
            "",
            "── 场地信息 ──",
            f"  场馆: {venue['name']} ({venue['city']})",
            f"  海拔: {venue['altitude_m']}m | 草皮: {venue['grass_type']} | {indoor_str}",
        ]
        if r.team_group_home:
            lines.append(f"  {r.team_group_home}组 MD{r.matchday} | 当地时间: {r.time_impact.local_hour}:00" if r.time_impact else f"  {r.team_group_home}组 MD{r.matchday}")

    if r.time_impact:
        lines += [
            "",
            "── 比赛时间 ──",
            f"  当地时间: {r.time_impact.local_hour}:00 ({r.time_impact.time_category})",
            f"  热风险: {r.time_impact.heat_risk:.0%} | 疲劳: {r.time_impact.fatigue_risk:.0%} | 露水: {r.time_impact.dew_risk:.0%} | 海拔: {r.time_impact.altitude_risk:.0%}",
            f"  调整: {r.time_impact.overall_adjustment:+.0f}%",
        ]

    if r.weather_impact and r.weather:
        lines += [
            "",
            "── 天气追踪 ──",
            f"  {r.weather.temperature_c}°C | 湿度{r.weather.humidity_pct}% | 风速{r.weather.wind_speed_kmh}km/h | {r.weather.condition}",
            f"  影响分: {r.weather_impact.score:+.1f} | 大小球修正: {r.weather_impact.over_under_adjustment:+.2f}",
        ]
        for w in r.weather_impact.warnings[:2]:
            if '理想' not in w:
                lines.append(f"  🌤️ {w}")

    if r.match_motivation:
        hm = r.match_motivation.home_motivation
        am = r.match_motivation.away_motivation
        # 🆕 V4.5: 淘汰赛特殊显示
        try:
            from knockout_motivation import is_knockout_match
            _is_ko = is_knockout_match(r.match_name)
        except Exception:
            _is_ko = False
        if _is_ko:
            lines += [
                "",
                "── 淘汰赛阶段 ──",
                f"  🏆 1/16决赛 · 单场淘汰制",
                f"  {hm.team}: 战意{hm.motivation_score:.0f}/10 · {hm.scenario_detail}",
                f"  {am.team}: 战意{am.motivation_score:.0f}/10 · {am.scenario_detail}",
                f"  战意差: {r.match_motivation.differential:+.0f} → {r.match_motivation.prediction_bias}",
                f"  ⚽ 平局→加时+点球 · 进球倾向衰减{(1-CONF.knockout_score_dampen)*100:.0f}%",
            ]
            # 🆕 V4.5: 动态淘汰赛系数双轨输出 (实验性·未启用)
            try:
                from knockout_adjuster import apply_knockout_adjustment, get_stage
                from 赛前高频赔率 import MATCH_SCHEDULE
                _rank_gap = abs(getattr(r, 'fifa_rank_gap', 30) or 30)
                _pure_xg = 2.5  # 兜底值
                try:
                    from score_prediction import _calc_pure_xg
                    parts = r.match_name.replace('vs', 'VS').replace('Vs', 'VS').split('VS')
                    _h_odds = float(getattr(r, '_home_odds', 2.0) or 2.0)
                    _a_odds = float(getattr(r, '_away_odds', 2.0) or 2.0)
                    _mkt_h = (1.0/_h_odds) if _h_odds > 0 else 0.33
                    _mkt_a = (1.0/_a_odds) if _a_odds > 0 else 0.33
                    _tp = _mkt_h + _mkt_a
                    if _tp > 0:
                        _mkt_h /= _tp; _mkt_a /= _tp
                    _px_h, _px_a = _calc_pure_xg(parts[0].strip(), parts[-1].strip(), _mkt_h, _mkt_a, r.gap_level)
                    _pure_xg = round(_px_h + _px_a, 2)
                except Exception:
                    pass
                # 从赛程表推断阶段
                _stage = 1
                for entry in MATCH_SCHEDULE:
                    if f'{entry[4]}VS{entry[5]}' == r.match_name:
                        _stage = get_stage(entry[0], entry[1])
                        break
                _dyn_draw, _dyn_goal = apply_knockout_adjustment(
                    _pure_xg, _rank_gap, _stage, use_dynamic=True
                )
                _fix_draw, _fix_goal = 1.15, 0.85
                lines.append(
                    f'  🧪 系数对比(未启用): 平局 固定{(_fix_draw-1)*100:+.0f}% vs 动态{(_dyn_draw-1)*100:+.1f}%'
                    f' | 进球 固定{(_fix_goal-1)*100:+.0f}% vs 动态{(_dyn_goal-1)*100:+.1f}%'
                )
            except Exception:
                pass
        else:
            lines += [
                "",
                "── 出线形势 ──",
                f"  {hm.team}: {hm.scenario_detail} (战意{hm.motivation_score:.0f}/10)",
                f"  {am.team}: {am.scenario_detail} (战意{am.motivation_score:.0f}/10)",
                f"  战意差: {r.match_motivation.differential:+.0f} → {r.match_motivation.prediction_bias}",
            ]
        # V2.13 新增字段
        if hm.need_goals:
            lines.append(f"  🎯 {hm.team}需要刷净胜球")
        if am.need_goals:
            lines.append(f"  🎯 {am.team}需要刷净胜球")
        if hm.rotation_risk > 0.2:
            lines.append(f"  🔄 {hm.team}轮换风险{hm.rotation_risk:.0%}")
        if am.rotation_risk > 0.2:
            lines.append(f"  🔄 {am.team}轮换风险{am.rotation_risk:.0%}")
        if hm.alt_path_better:
            lines.append(f"  🔀 {hm.team}淘汰赛争胜动力: 当前{hm.knockout_opponent}·争第一可获更优路径")
        if am.alt_path_better:
            lines.append(f"  🔀 {am.team}淘汰赛争胜动力: 当前{am.knockout_opponent}·争第一可获更优路径")
        if r.match_motivation.tournament_note:
            lines.append(f"  📋 {r.match_motivation.tournament_note}")

    # 🆕 V3.41: 诱盘检测结果
    if r.trap_odds and r.trap_odds.trap_level != 'none':
        lines += [
            "",
            "── 诱盘检测 (V3.41) ──",
            f"  综合评分: {r.trap_odds.trap_score:.0f}/100 ({r.trap_odds.trap_level})",
            f"  诱盘方向: {r.trap_odds.trap_direction}",
            f"  置信度调整: {r.trap_odds.confidence_adj:+d}%",
        ]
        active = [(n, s) for n, s in r.trap_odds.signals.items() if s['score'] >= 20]
        active.sort(key=lambda x: x[1]['score'], reverse=True)
        for name, s in active[:5]:
            signal_cn = {
                'jingcai_divergence': '竞彩背离',
                'pnl_contradiction': 'PnL矛盾',
                'volume_odds_divergence': '资金背离',
                'pinnacle_divergence': 'Pinnacle偏离',
                'narrative_divergence': '叙事矛盾',
                'asian_water_contradiction': '水位异常',
            }.get(name, name)
            lines.append(f"  🔍 {signal_cn}({s['score']:.0f}分·权重{s['weight']}%): {s['detail']}")

    if r.lineup_impact and r.lineup_impact.confidence_adj != 0:
        lines += [
            "",
            "── 首发阵容 ──",
            f"  {r.lineup_impact.summary}",
            f"  置信度调整: {r.lineup_impact.confidence_adj:+.0f}%",
        ]
        for a in r.lineup_impact.home_adjustments + r.lineup_impact.away_adjustments:
            lines.append(f"  👥 {a}")

    if r.tactical_edge != 0 or r.coach_impact != 0:
        lines += [
            "",
            "── 战术与教练 ──",
        ]
        if r.tactical_edge != 0:
            lines.append(f"  战术优势: {r.tactical_edge:+.1f}/10 {('('+r.style_clash_note+')') if r.style_clash_note else ''}")
        if r.coach_impact != 0:
            lines.append(f"  教练影响: {int(r.coach_impact):+d}%")

    # ── V2.10 新增维度 ──
    if r.home_recent_form or r.form_diff:
        lines += [
            "",
            "── 近期状态 ──",
        ]
        if r.home_recent_form:
            hf = r.home_recent_form
            lines.append(f"  {hf.get('team','主')}: {hf.get('form_string','?')} | {hf.get('points_last5',0):.1f}/15分 | 状态分{hf.get('form_score',5):.1f}/10")
        if r.away_recent_form:
            af = r.away_recent_form
            lines.append(f"  {af.get('team','客')}: {af.get('form_string','?')} | {af.get('points_last5',0):.1f}/15分 | 状态分{af.get('form_score',5):.1f}/10")
        if r.form_diff:
            lines.append(f"  状态差: {r.form_diff.get('form_edge',0):+.1f} → 调整{r.form_diff.get('confidence_adj',0):+d}%")

    if r.h2h_result and r.h2h_result.get('h2h'):
        h2h = r.h2h_result['h2h']
        lines += [
            "",
            "── 历史交锋 ──",
            f"  {h2h.total_matches}场 | 主{h2h.home_wins}胜/{h2h.draws}平/客{h2h.away_wins}胜",
            f"  上次: {h2h.last_result}",
            f"  恩怨等级: {h2h.rivalry_level} | 心理优势: {h2h.psychological_edge or '无'}",
        ]
        if r.h2h_result.get('notes'):
            for n in r.h2h_result['notes'][:2]:
                lines.append(f"  → {n}")

    if r.referee_result and r.referee_result.get('referee'):
        ref = r.referee_result['referee']
        conf_adj = r.referee_result.get('confidence_adj', 0)
        ou_adj = r.referee_result.get('over_under_adj', 0.0)
        card_risk = r.referee_result.get('card_risk', 'unknown')
        lines += [
            "",
            "── 裁判因素 ──",
            f"  {ref.name} ({ref.nationality}) | 场均黄牌{ref.avg_yellows:.1f}·红牌{ref.avg_reds:.1f}",
            f"  执法风格: {ref.strictness} | 风格: {ref.style_impact[:50]}...",
        ]
        if r.referee_result.get('notes'):
            for n in r.referee_result['notes'][:2]:
                if '执法' in n or '出牌' in n or '裁判' in n:
                    lines.append(f"  → {n}")
        # 🆕 V3.16: 量化调整显式输出
        if conf_adj != 0 or ou_adj != 0:
            adj_parts = []
            if conf_adj != 0:
                adj_parts.append(f"置信度 {conf_adj:+d}%")
            if abs(ou_adj) > 0.005:
                adj_parts.append(f"大小球 {ou_adj:+.2f}")
            lines.append(f"  📐 调整: {' | '.join(adj_parts)} | 已由 V29 应用 ✅")
        else:
            lines.append(f"  📐 调整: 无显著技术/力量差异 | 置信度 0% | 大小球 0.00")
    elif hasattr(r, 'referee_result') and r.referee_result and not r.referee_result.get('referee'):
        lines += [
            "",
            "── 裁判因素 ──",
            f"  ⚠️ 裁判数据未获取 | 使用全球均值 (黄牌3.2)",
            f"  📐 调整: 无特殊调整 (数据缺失)",
        ]

    # 🆕 V2.11 市场心理周期
    if r.market_psychology and r.market_psychology.get('cold_chasing'):
        mp = r.market_psychology
        lines += [
            "",
            "── 市场心理 ──",
            f"  📉 搏冷模式: 近{mp['recent_matches']}场{mp['upsets']}冷({mp['upset_rate']:.0%})",
            f"  → bearish信号可能含公众噪音·置信度{mp['confidence_adj']}%",
        ]

    return '\n'.join(lines)


def batch_report(matches: list, betfair_texts: dict = None) -> str:
    """多场对比视图 — 一键输出所有比赛关键信号对比表"""
    if betfair_texts is None:
        betfair_texts = {}

    reports = []
    for m in matches:
        bf = betfair_texts.get(m, "")
        r = generate_report(m, betfair_text=bf)
        reports.append(r)

    # 构建对比表
    header = f"{'比赛':20s} | {'差距':8s} | {'共识':>6s} | {'冷热':>4s} | {'全票':6s} | {'三条件':5s} | {'V2.6规则':24s} | {'预测':16s} | {'信':>3s} | {'大小球':10s} | {'比分预测':18s}"
    sep = "-" * len(header)
    lines = [sep, header, sep]

    for r in reports:
        uni = '⚠️' if r.unanimity.get('triggered') else '--'
        tc = f"{r.three_conditions.get('passed','?')}/3" if r.three_conditions else 'N/A'
        pred = r.v26_prediction or '(待定)'
        # 🆕 V3.4: 大小球预测列
        tp = r._totals_prediction
        totals_dir = tp.get('direction', '?') if tp else '?'
        totals_label = {'over': '大', 'under': '小', 'neutral': '均'}.get(totals_dir, '?')
        totals_line = f"{tp.get('line', 0):.1f}" if tp else '?'
        totals_conf = f"{tp.get('confidence', 0):.0f}" if tp else '?'
        totals_str = f"{totals_label}{totals_conf}%({totals_line})"
        # 🆕 V3.3 P1-5: 比分预测列
        try:
            from score_prediction import format_score_output_compact
            score_str = format_score_output_compact(r.score_prediction) if r.score_prediction else '—'
        except Exception:
            score_str = '—'

        line = (f"{r.match_name:20s} | {r.gap_level:8s} | "
                f"{r.xls_consensus_pct:+5.0f}% | {r.betfair_cold:+4.0f} | "
                f"{uni:6s} | {tc:5s} | "
                f"{r.v26_rule[:24]:24s} | {pred[:16]:16s} | {r.v26_confidence:>2}% | "
                f"{totals_str:10s} | {score_str[:30]:30s}")
        lines.append(line)

    lines.append(sep)

    # 详细报告
    lines.append("")
    lines.append("=" * 60)
    for r in reports:
        lines.append(format_report(r))
        lines.append("")

    return '\n'.join(lines)


# ── 命令行 ──
if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        print("用法:")
        print("  python pre_match_report.py '法国VS塞内加尔' [betfair.txt]")
        print("  python pre_match_report.py --batch '法国,阿根廷,伊拉克,奥地利'")
        sys.exit(1)

    if sys.argv[1] == '--batch':
        matches = sys.argv[2].split(',')
        print(batch_report(matches))
    else:
        match = sys.argv[1]
        bf_text = ""
        if len(sys.argv) > 2:
            with open(sys.argv[2], 'r', encoding='utf-8') as f:
                bf_text = f.read()
        report = generate_report(match, betfair_text=bf_text)
        print(format_report(report))
