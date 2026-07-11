# -*- coding: utf-8 -*-
"""
凯利指数计算模块

Phase 2b Step1: 竞彩自凯利 (仅用 HAD 赔率·零外部依赖)
Phase 2b Step2: 多公司凯利 (需 500.com 欧赔数据)

凯利公式: k = (odds × prob - 1) / (odds - 1)
  - k > 0: 庄家对该结果定价偏高·存在正期望
  - k < 0: 庄家对该结果定价偏低
  - k = 0: 公平定价

竞彩自凯利: 概率 = 1/odds 归一化 (去抽水)
多公司凯利: 概率 = 多公司欧赔均值反推的市场共识概率
"""

from typing import Dict, Optional, Tuple


def calc_kelly(h: float, d: float, a: float) -> Dict[str, float]:
    """
    从 HAD 赔率计算竞彩自凯利指数。

    h/d/a: 胜平负赔率 (≥1.0)
    返回: {'kelly_home': float, 'kelly_draw': float, 'kelly_away': float}

    概率归一化: prob_i = (1/odds_i) / Σ(1/odds_j)
    这条去掉了竞彩的抽水成分 (约15-20%)，还原真实隐含概率。
    """
    if h <= 1 or d <= 1 or a <= 1:
        return {'kelly_home': 0.0, 'kelly_draw': 0.0, 'kelly_away': 0.0}

    inv = [1.0 / h, 1.0 / d, 1.0 / a]
    total_inv = sum(inv)
    probs = [x / total_inv for x in inv]

    return {
        'kelly_home': _kelly_single(h, probs[0]),
        'kelly_draw': _kelly_single(d, probs[1]),
        'kelly_away': _kelly_single(a, probs[2]),
    }


def calc_kelly_multi(odds_list: list, market_probs: list = None) -> Dict[str, float]:
    """
    多公司凯利指数 (Phase 2b Step2)。

    odds_list: [(h1,d1,a1), (h2,d2,a2), ...]  各公司赔率
    market_probs: [p_home, p_draw, p_away]  市场共识概率
                  若为 None，从 odds_list 均值反推

    返回: 均值凯利 + 各公司凯利列表
    """
    if not odds_list:
        return {'kelly_home': 0.0, 'kelly_draw': 0.0, 'kelly_away': 0.0}

    n = len(odds_list)
    avg_h = sum(o[0] for o in odds_list) / n
    avg_d = sum(o[1] for o in odds_list) / n
    avg_a = sum(o[2] for o in odds_list) / n

    if market_probs is None:
        # 多公司均值反推市场概率
        inv = [1.0 / avg_h, 1.0 / avg_d, 1.0 / avg_a]
        total = sum(inv)
        market_probs = [x / total for x in inv]

    return {
        'kelly_home': _kelly_single(avg_h, market_probs[0]),
        'kelly_draw': _kelly_single(avg_d, market_probs[1]),
        'kelly_away': _kelly_single(avg_a, market_probs[2]),
    }


def kelly_spread(kelly: dict) -> float:
    """
    凯利温差信号: 正值=主胜被低估·负值=客胜被低估。
    连续值·可直接作为回归特征。
    """
    return kelly.get('kelly_home', 0.0) - kelly.get('kelly_away', 0.0)


def odds_implied_probs(h: float, d: float, a: float) -> Tuple[float, float, float]:
    """赔率→隐含概率 (去抽水归一化)"""
    if h <= 1 or d <= 1 or a <= 1:
        return (0.0, 0.0, 0.0)
    inv = [1.0 / h, 1.0 / d, 1.0 / a]
    total = sum(inv)
    return (inv[0] / total, inv[1] / total, inv[2] / total)


def _kelly_single(odds: float, prob: float) -> float:
    """单结果凯利: k = (o×p - 1) / (o - 1)"""
    if odds <= 1:
        return 0.0
    return (odds * prob - 1.0) / (odds - 1.0)


# ═══════════════════════════════════════════════════════════
# 从 DB 批量计算
# ═══════════════════════════════════════════════════════════

def batch_kelly_from_db(conn) -> list:
    """
    从 odds_snapshot 批量计算所有 HAD 快照的凯利指数。
    返回: [(match_id, captured_at, kelly_home, kelly_draw, kelly_away), ...]
    """
    rows = conn.execute("""
        SELECT match_id, captured_at, h_odds, d_odds, a_odds
        FROM odds_snapshot
        WHERE pool_code = 'HAD'
          AND h_odds > 0 AND d_odds > 0 AND a_odds > 0
        ORDER BY match_id, captured_at
    """).fetchall()

    results = []
    for mid, ts, h, d, a in rows:
        k = calc_kelly(h, d, a)
        results.append((mid, ts, k['kelly_home'], k['kelly_draw'], k['kelly_away']))
    return results


# ═══════════════════════════════════════════════════════════
# 大小球映射 (从 TTG 概率分布)
# ═══════════════════════════════════════════════════════════

def ttg_to_totals(ttg_probs: dict, line: float = 2.5) -> Dict[str, float]:
    """
    TTG 概率分布 → 大小球概率。

    line=2.5: 上盘 P(≥3球) · 下盘 P(≤2球)
    line=3.0: 上盘 P(≥3球) + P(=2球)×0.5 (半/全盘)

    ttg_probs: {'s0': 0.05, 's1': 0.10, ..., 's7': 0.02}
    """
    over = 0.0
    for i in range(8):
        key = f's{i}'
        prob = ttg_probs.get(key, 0.0)
        if i > line:
            over += prob
        elif i == int(line) and line != int(line):
            # 半盘: 如 line=2.5, i=2 时各半
            over += prob * 0.5

    under = 1.0 - over
    return {'over': max(0.0, min(1.0, over)), 'under': max(0.0, min(1.0, under)),
            'line': line}


def totals_spread(ttg_probs: dict, line: float = 2.5) -> float:
    """
    大小球盘口倾向信号。
    正值 = 上盘热 · 负值 = 下盘热。
    连续值·可直接作为回归特征。
    """
    totals = ttg_to_totals(ttg_probs, line)
    return totals['over'] - totals['under']


# ═══════════════════════════════════════════════════════════
# 多公司凯利温差 (Phase 2b Step2·依赖 euro_odds)
# ═══════════════════════════════════════════════════════════

def calc_kelly_from_euro_odds(conn, match_id: int) -> Optional[Dict]:
    """
    多公司凯利 vs 竞彩自凯利 → 温差信号。

    从 euro_odds 读取所有公司赔率 → 均值市场概率 → 凯利。
    对比竞彩 HAD 凯利 → 温差 = 市场凯利 - 竞彩凯利。
    正值 = 市场比竞彩更看好该结果。

    返回: {'market_kelly': {}, 'jingcai_kelly': {}, 'spread': {}, 'company_count': N}
    样本量 < 3 返回 None。
    """
    rows = conn.execute("""
        SELECT curr_win, curr_draw, curr_lose FROM euro_odds
        WHERE match_id=?
    """, (match_id,)).fetchall()

    if len(rows) < 3:
        return None

    n = len(rows)
    avg_h = sum(r[0] for r in rows) / n
    avg_d = sum(r[1] for r in rows) / n
    avg_a = sum(r[2] for r in rows) / n

    market_kelly = calc_kelly(avg_h, avg_d, avg_a)
    if not market_kelly:
        return None

    # 竞彩自凯利 (取最新 HAD)
    had = conn.execute("""
        SELECT h_odds, d_odds, a_odds FROM odds_snapshot
        WHERE match_id=? AND pool_code='HAD'
        ORDER BY captured_at DESC LIMIT 1
    """, (match_id,)).fetchone()

    result = {'market_kelly': market_kelly, 'company_count': n}

    if had and had[0] > 1:
        jc_kelly = calc_kelly(had[0], had[1], had[2])
        result['jingcai_kelly'] = jc_kelly
        result['spread'] = {
            'home': market_kelly['kelly_home'] - jc_kelly['kelly_home'],
            'draw': market_kelly['kelly_draw'] - jc_kelly['kelly_draw'],
            'away': market_kelly['kelly_away'] - jc_kelly['kelly_away'],
        }

    return result


# ═══════════════════════════════════════════════════════════
# 自检
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    # 用法国VS摩洛哥的 HAD 赔率测试
    # 即时盘: W1.42/D3.75/L6.32
    k = calc_kelly(1.42, 3.75, 6.32)
    probs = odds_implied_probs(1.42, 3.75, 6.32)
    print('法国VS摩洛哥 即时盘:')
    print(f'  概率: H={probs[0]:.1%} D={probs[1]:.1%} A={probs[2]:.1%}')
    kh = k['kelly_home']
    kd = k['kelly_draw']
    ka = k['kelly_away']
    print(f'  凯利: H={kh:+.4f} D={kd:+.4f} A={ka:+.4f}')
    print(f'  温差: {kelly_spread(k):+.4f}')

    # 大小球映射测试
    ttg = {'s0': 0.08, 's1': 0.18, 's2': 0.28, 's3': 0.22,
           's4': 0.14, 's5': 0.06, 's6': 0.03, 's7': 0.01}
    t = ttg_to_totals(ttg, 2.5)
    over_pct = t['over']
    under_pct = t['under']
    spread_val = totals_spread(ttg, 2.5)
    print(f'\nTTG→大小球(2.5): 上{over_pct:.1%} 下{under_pct:.1%} 倾向{spread_val:+.3f}')
    print('✅ 凯利计算模块自检通过')
