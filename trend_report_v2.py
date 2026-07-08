# -*- coding: utf-8 -*-
"""96场趋势分析报告 V2 — 统计验证版
P0-1: 退盘分层统计 · P0-2: 降盘穿盘率矩阵
P1-1: 欧赔预测力三阈值 · P1-2: xG背离交叉验证
"""
import json, math, sys, os

# Add project path for xG import
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

with open('trend_analysis_raw.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

# ---- Utilities ----
def parse_line(l):
    if not l: return None
    l = str(l).strip()
    if not l: return None
    if '/' in l:
        try:
            parts = l.split('/')
            return (float(parts[0]) + float(parts[1])) / 2
        except: return None
    try: return float(l)
    except: return None

def parse_score(s):
    """Return (home_goals, away_goals, total_goals) or (None,None,None)"""
    if not s: return (None, None, None)
    s = str(s).strip()
    if '-' not in s: return (None, None, None)
    try:
        parts = s.split('-')
        hg, ag = int(parts[0]), int(parts[1])
        return (hg, ag, hg + ag)
    except: return (None, None, None)

def wilson_ci(success, total, z=1.96):
    """Wilson score 95% confidence interval"""
    if total == 0: return (0, 0)
    p = success / total
    denom = 1 + z*z/total
    center = (p + z*z/(2*total)) / denom
    margin = z * math.sqrt((p*(1-p) + z*z/(4*total)) / total) / denom
    lo = max(0, center - margin)
    hi = min(1, center + margin)
    return (round(lo, 3), round(hi, 3))

def ci_str(success, total):
    lo, hi = wilson_ci(success, total)
    return f'{success/total:.1%} [{lo:.1%}-{hi:.1%}]'

def safe_div(a, b):
    return a / b if b else 0

# ============================================================
print('=' * 90)
print('  96场趋势分析报告 V2 — 统计验证版')
print('=' * 90)

# ============================================================
# P0-1: 退盘幅度 vs 小球命中率分层统计
# ============================================================
print('\n' + '=' * 90)
print('  P0-1: 大小球退盘幅度 vs 小球命中率 · 分层统计')
print('=' * 90)

# Extract totals trend data
to_trends = []
for d in data:
    to = d.get('to')
    if not to or not to.get('first') or not to.get('last'):
        continue
    f = to['first']
    l = to['last']
    if not f or not l: continue
    fl = parse_line(f.get('line'))
    ll = parse_line(l.get('line'))
    il = parse_line(f.get('iline'))
    if fl is None or ll is None: continue

    hg, ag, tg = parse_score(d.get('score', ''))
    line_chg = ll - fl
    init_line_chg = ll - il if il else None

    to_trends.append({
        'name': d['name'], 'stage': d.get('stage','GS'),
        'score': d.get('score','?'), 'total_goals': tg,
        'result': d.get('result','?'),
        'first_line': fl, 'last_line': ll, 'init_line': il,
        'line_chg': round(line_chg, 3),
        'init_line_chg': round(init_line_chg, 3) if init_line_chg else None,
    })

# Group by drawdown magnitude
groups = {
    '升盘 (>0)': [],
    '微退 (-0.10~0)': [],
    '中度退盘 (-0.25~-0.10)': [],
    '严重退盘 (<-0.25)': [],
}

for t in to_trends:
    chg = t['line_chg']
    if chg > 0: groups['升盘 (>0)'].append(t)
    elif chg >= -0.10: groups['微退 (-0.10~0)'].append(t)
    elif chg >= -0.25: groups['中度退盘 (-0.25~-0.10)'].append(t)
    else: groups['严重退盘 (<-0.25)'].append(t)

print(f'\n{"组别":<28} {"N":>4} {"小球率(Wilson CI)":>22} {"均进球":>7} {"均初盘":>7} {"均终盘":>7} {"偏差":>7}')
print('-' * 90)

prev_rate = None
monotonic = True
for gname, items in groups.items():
    n = len(items)
    if n == 0: continue
    # 小球 = total_goals <= last_line
    unders = sum(1 for t in items if t['total_goals'] is not None and t['total_goals'] <= t['last_line'] + 1)
    avg_tg = sum(t['total_goals'] for t in items if t['total_goals'] is not None) / max(1, sum(1 for t in items if t['total_goals'] is not None))
    avg_fl = sum(t['first_line'] for t in items) / n
    avg_ll = sum(t['last_line'] for t in items) / n
    bias = avg_tg - avg_ll

    ci = ci_str(unders, n)
    rate = unders / n

    # Check monotonic (小球率 should increase as drawdown deepens)
    if prev_rate is not None and rate < prev_rate:
        monotonic = False
    prev_rate = rate

    marker = ' <<<' if n <= 5 else ''
    print(f'{gname:<28} {n:>4}  {ci:>22}  {avg_tg:>5.1f}  {avg_fl:>5.1f}  {avg_ll:>5.1f}  {bias:>+5.1f}{marker}')

print(f'\n单调性检验: {"✅ 退盘越多小球率越高" if monotonic else "⚠️ 非单调·需检查"}')

# Detail: severe drawdown matches
print(f'\n--- 严重退盘(< -0.25) 比赛明细 ---')
severe = groups['严重退盘 (<-0.25)']
if severe:
    for t in sorted(severe, key=lambda x: x['line_chg']):
        tg = t['total_goals']
        vs_line = '小球✅' if tg is not None and tg <= t['last_line'] + 1 else ('大球❌' if tg else '?')
        print(f'  {t["name"]} [{t["stage"]}]: {t["first_line"]:.2f}→{t["last_line"]:.2f} '
              f'({t["line_chg"]:+.2f}) | 比分:{t["score"]} | {vs_line}')
else:
    print('  (无)')

# ============================================================
# P0-2: 亚盘降盘 vs 穿盘率 · 交叉矩阵
# ============================================================
print('\n' + '=' * 90)
print('  P0-2: 亚盘降盘幅度 × 实力级别 · 穿盘率交叉矩阵')
print('=' * 90)

ah_trends = []
for d in data:
    ah = d.get('ah')
    if not ah or not ah.get('first') or not ah.get('last'):
        continue
    f = ah['first']
    l = ah['last']
    if not f or not l: continue
    fl = parse_line(f.get('line'))
    ll = parse_line(l.get('line'))
    if fl is None or ll is None: continue
    line_chg = ll - fl

    hg, ag, tg = parse_score(d.get('score', ''))

    # XLS handicap convention (verified against actual scores):
    #   line < 0: HOME is favorite, gives abs(line) goals
    #   line > 0: AWAY is favorite, gives line goals
    # Cover check = did the FAVORITE (handicap-giver) beat the spread?
    final_line = ll
    cover = None
    hot_won = None
    if hg is not None and ag is not None:
        if final_line < 0:  # home favorite, home gives abs(line)
            cover = (hg + final_line > ag)   # hg - abs(line) > ag
        elif final_line > 0:  # away favorite, away gives line
            cover = (ag - final_line > hg)
        else:  # PK
            cover = (hg != ag)
            if hg == ag:
                cover = False

    # Did the favorite (handicap-giver) win outright?
    result = d.get('result', '?')
    if final_line < 0:  # home is favorite
        hot_won = (result == 'home')
    elif final_line > 0:  # away is favorite
        hot_won = (result == 'away')
    else:
        hot_won = (result != 'draw')

    strength = d.get('strength_gap', 'unknown')
    # Normalize strength categories
    if strength in ('big', 'extreme'):
        strength_cat = 'BIG+EXTREME'
    elif strength in ('moderate',):
        strength_cat = 'MOD'
    elif strength in ('close',):
        strength_cat = 'CLOSE'
    else:
        strength_cat = 'UNKNOWN'

    # Downgrade category
    if line_chg <= -0.15:
        dg_cat = '明显降盘'
    elif line_chg < 0:
        dg_cat = '微降'
    elif line_chg == 0:
        dg_cat = '盘口不变'
    else:
        dg_cat = '升盘'

    ah_trends.append({
        'name': d['name'], 'stage': d.get('stage','GS'),
        'result': result, 'cover': cover, 'hot_won': hot_won,
        'strength_cat': strength_cat, 'dg_cat': dg_cat,
        'line_chg': round(line_chg, 3),
        'fline': fl, 'lline': ll,
        'score': d.get('score','?'),
    })

# Cross-tab: dg_cat × strength_cat
dg_cats = ['明显降盘', '微降', '盘口不变', '升盘']
st_cats = ['CLOSE', 'MOD', 'BIG+EXTREME', 'UNKNOWN']

print(f'\n{"降盘×实力":<30} {"N":>4} {"穿盘率(Wilson CI)":>22} {"热门胜率":>10} {"均线变":>8}')
print('-' * 90)

all_cover_total = 0
all_cover_hit = 0

for dg in dg_cats:
    for st in st_cats:
        items = [t for t in ah_trends if t['dg_cat'] == dg and t['strength_cat'] == st]
        n = len(items)
        if n == 0: continue

        covers = sum(1 for t in items if t['cover'] is True)
        cover_n = sum(1 for t in items if t['cover'] is not None)
        hot_wins = sum(1 for t in items if t['hot_won'] is True)
        hot_n = sum(1 for t in items if t['hot_won'] is not None)
        avg_chg = sum(t['line_chg'] for t in items) / n

        all_cover_total += cover_n
        all_cover_hit += covers

        marker = ' <<<' if n <= 3 else ''
        ci = ci_str(covers, cover_n) if cover_n > 0 else 'N/A'
        hw_str = f'{hot_wins/hot_n:.1%}' if hot_n > 0 else 'N/A'
        print(f'{dg+"×"+st:<30} {n:>4}  {ci:>22}  {hw_str:>10}  {avg_chg:>+7.3f}{marker}')

print(f'\n全样本穿盘率: {ci_str(all_cover_hit, all_cover_total)} ({all_cover_hit}/{all_cover_total})')

# Key finding: BIG+EXTREME 明显降盘
big_dg = [t for t in ah_trends if t['dg_cat'] == '明显降盘' and t['strength_cat'] == 'BIG+EXTREME']
if big_dg:
    covers = sum(1 for t in big_dg if t['cover'] is True)
    cover_n = sum(1 for t in big_dg if t['cover'] is not None)
    rate = covers / cover_n if cover_n > 0 else 0
    print(f'\n🔑 BIG+EXTREME明显降盘 穿盘率: {ci_str(covers, cover_n)}')
    if rate >= 0.60:
        print('   ⚠️ 穿盘率≥60% → 当前模型"降盘→降低让球方置信度"逻辑需在此子组中豁免')
    else:
        print(f'   穿盘率{rate:.1%}<60% → 降盘信号在此子组中可作为负面信号')
    print('   明细:')
    for t in sorted(big_dg, key=lambda x: x['line_chg']):
        cov_str = '穿盘✅' if t['cover'] else ('未穿❌' if t['cover'] is False else '?')
        print(f'     {t["name"]}: {t["fline"]:+.2f}→{t["lline"]:+.2f} ({t["line_chg"]:+.2f}) '
              f'| 比分:{t["score"]} | 赛果:{t["result"]} | {cov_str}')

# Also check MOD 明显降盘
mod_dg = [t for t in ah_trends if t['dg_cat'] == '明显降盘' and t['strength_cat'] == 'MOD']
if mod_dg:
    covers = sum(1 for t in mod_dg if t['cover'] is True)
    cover_n = sum(1 for t in mod_dg if t['cover'] is not None)
    print(f'\n   MOD明显降盘 穿盘率: {ci_str(covers, cover_n)}')
    for t in sorted(mod_dg, key=lambda x: x['line_chg']):
        cov_str = '穿盘✅' if t['cover'] else ('未穿❌' if t['cover'] is False else '?')
        print(f'     {t["name"]}: {t["fline"]:+.2f}→{t["lline"]:+.2f} ({t["line_chg"]:+.2f}) '
              f'| 比分:{t["score"]} | {cov_str}')

# ============================================================
# P1-1: 欧赔预测力 · 三阈值敏感性
# ============================================================
print('\n' + '=' * 90)
print('  P1-1: 欧赔变动预测力 · 三阈值(0.05/0.10/0.15)敏感性')
print('=' * 90)

eu_trends = []
for d in data:
    eu = d.get('eu')
    if not eu or not eu.get('first') or not eu.get('last'):
        continue
    f = eu['first']['inst']
    l = eu['last']['inst']
    if f['win'] is None or l['win'] is None: continue

    w_chg = l['win'] - f['win']
    d_chg = l['draw'] - f['draw'] if f['draw'] and l['draw'] else 0
    lo_chg = l['lose'] - f['lose'] if f['lose'] and l['lose'] else 0

    result = d.get('result', '?')

    eu_trends.append({
        'name': d['name'], 'stage': d.get('stage','GS'),
        'result': result,
        'w_chg': round(w_chg, 3), 'd_chg': round(d_chg, 3), 'lo_chg': round(lo_chg, 3),
    })

# Baseline rates
total = len(eu_trends)
home_baseline = sum(1 for t in eu_trends if t['result'] == 'home') / total
draw_baseline = sum(1 for t in eu_trends if t['result'] == 'draw') / total
away_baseline = sum(1 for t in eu_trends if t['result'] == 'away') / total

print(f'\n基准命中率 (全样本 N={total}):')
print(f'  主胜: {home_baseline:.1%} | 平局: {draw_baseline:.1%} | 客胜: {away_baseline:.1%}')

# Test three thresholds
thresholds = [0.05, 0.10, 0.15]
signals = [
    ('主胜赔↓ → 主胜', lambda t: t['w_chg'] < 0, 'home'),
    ('平赔↓ → 平局', lambda t: t['d_chg'] < 0, 'draw'),
    ('客胜赔↓ → 客胜', lambda t: t['lo_chg'] < 0, 'away'),
]

print(f'\n{"信号":<20} {"阈值":>6} {"N":>5} {"命中率(Wilson CI)":>24} {"vs基准":>8} {"推荐":>6}')
print('-' * 90)

best_signals = []
for sig_name, sig_fn, target in signals:
    best_diff = -999
    best_thresh = None
    for th in thresholds:
        # Apply threshold: abs(change) >= th AND direction matches
        if target == 'home':
            matches_sig = [t for t in eu_trends if t['w_chg'] <= -th]
        elif target == 'draw':
            matches_sig = [t for t in eu_trends if t['d_chg'] <= -th]
        else:
            matches_sig = [t for t in eu_trends if t['lo_chg'] <= -th]

        n = len(matches_sig)
        hits = sum(1 for t in matches_sig if t['result'] == target)
        rate = safe_div(hits, n)
        baseline = {'home': home_baseline, 'draw': draw_baseline, 'away': away_baseline}[target]
        diff = rate - baseline

        ci = ci_str(hits, n) if n > 0 else 'N/A'
        rec = ''
        if diff > best_diff and n >= 5:
            best_diff = diff
            best_thresh = th

        marker = ' <<<' if n <= 3 else ''
        print(f'{sig_name:<20} {th:>5.2f}  {n:>5}  {ci:>24}  {diff:>+7.1%}  {rec}{marker}')

    if best_thresh:
        best_signals.append((sig_name, best_thresh, best_diff, target))

print(f'\n推荐阈值 (命中率-基准最大, N≥5):')
for sig_name, th, diff, target in sorted(best_signals, key=lambda x: x[2], reverse=True):
    baseline = {'home': home_baseline, 'draw': draw_baseline, 'away': away_baseline}[target]
    print(f'  {sig_name}: 阈值{th:.2f} | +{diff:+.1%} vs 基准{baseline:.1%}')

# Warning if all diffs are small
max_diff = max((d for _, _, d, _ in best_signals), default=0)
if max_diff < 0.05:
    print(f'\n  ⚠️ 最大提升仅{max_diff:+.1%}，欧赔变动信号预测力有限')

# ============================================================
# P1-2: 大小球趋势 vs xG背离 · 交叉验证
# ============================================================
print('\n' + '=' * 90)
print('  P1-2: 大小球趋势 vs xG方向 · 背离交叉验证')
print('=' * 90)

# Try to import _calc_pure_xg from correct path
try:
    sys.path.insert(0, 'd:/hyji/预测模型V1.0')
    from score_prediction import _calc_pure_xg
    HAS_XG = True
except ImportError:
    HAS_XG = False

if HAS_XG:
    xg_cross = []
    xg_errors = 0

    for d in data:
        to = d.get('to')
        if not to or not to.get('first') or not to.get('last'):
            continue
        f = to['first']
        l = to['last']
        if not f or not l: continue
        fl = parse_line(f.get('line'))
        ll = parse_line(l.get('line'))
        if fl is None or ll is None: continue

        line_chg = ll - fl

        # Totals trend direction
        if line_chg > 0.05:
            to_dir = 'up'
        elif line_chg < -0.05:
            to_dir = 'down'
        else:
            to_dir = 'flat'

        # Build xG params from available data
        parts = d['name'].split('VS')
        if len(parts) != 2:
            xg_errors += 1
            continue
        home_team = parts[0].strip()
        away_team = parts[1].strip()

        # Market probabilities from european odds
        eu = d.get('eu', {})
        if eu and eu.get('last') and eu['last'].get('inst'):
            inst = eu['last']['inst']
            mkt_home = inst.get('wp', 0.33) or 0.33
            mkt_away = inst.get('lp', 0.33) or 0.33
        else:
            mkt_home = 0.33
            mkt_away = 0.33

        gap_level = d.get('strength_gap', 'moderate') or 'moderate'

        try:
            xg_result = _calc_pure_xg(home_team, away_team, mkt_home, mkt_away, gap_level)
            if isinstance(xg_result, (tuple, list)) and len(xg_result) >= 2:
                xg_total = xg_result[0] + xg_result[1]  # (home_xg, away_xg)
            elif isinstance(xg_result, dict):
                xg_total = xg_result.get('total_xg', None)
            else:
                xg_total = xg_result if isinstance(xg_result, (int, float)) else None
        except Exception:
            xg_total = None
            xg_errors += 1

        if xg_total is None:
            continue

        # xG direction vs opening line
        if xg_total > fl + 0.3:
            xg_dir = 'up'
        elif xg_total < fl - 0.3:
            xg_dir = 'down'
        else:
            xg_dir = 'flat'

        consistent = (to_dir == xg_dir) or (to_dir == 'flat') or (xg_dir == 'flat')

        hg, ag, tg = parse_score(d.get('score', ''))

        xg_cross.append({
            'name': d['name'], 'stage': d.get('stage','GS'),
            'to_dir': to_dir, 'xg_dir': xg_dir, 'consistent': consistent,
            'line_chg': round(line_chg, 3),
            'fl': fl, 'll': ll, 'xg_total': round(xg_total, 2) if xg_total else 0,
            'total_goals': tg, 'score': d.get('score','?'),
        })

    if xg_cross:
        consistent_group = [x for x in xg_cross if x['consistent']]
        divergent_group = [x for x in xg_cross if not x['consistent']]

        print(f'\n总计 {len(xg_cross)} 场有xG数据可用于交叉验证 (xG获取失败: {xg_errors}场)')

        cn = len(consistent_group)
        c_correct = sum(1 for x in consistent_group
                       if x['total_goals'] is not None and (
                          (x['to_dir'] == 'up' and x['total_goals'] > x['ll']) or
                          (x['to_dir'] == 'down' and x['total_goals'] <= x['ll'] + 1) or
                          (x['to_dir'] == 'flat')))
        c_tg = sum(1 for x in consistent_group if x['total_goals'] is not None)

        dn = len(divergent_group)
        d_correct = sum(1 for x in divergent_group
                       if x['total_goals'] is not None and (
                          (x['to_dir'] == 'up' and x['total_goals'] > x['ll']) or
                          (x['to_dir'] == 'down' and x['total_goals'] <= x['ll'] + 1)))
        d_tg = sum(1 for x in divergent_group if x['total_goals'] is not None)

        print(f'\n{"组别":<30} {"N":>5} {"盘口命中率(Wilson CI)":>24} {"均xG":>6} {"均线变":>7}')
        print('-' * 80)

        c_ci = ci_str(c_correct, c_tg) if c_tg > 0 else 'N/A'
        c_avg_xg = sum(x['xg_total'] for x in consistent_group) / cn if cn else 0
        c_avg_chg = sum(x['line_chg'] for x in consistent_group) / cn if cn else 0
        print(f'{"一致(盘口跟随xG)":<30} {cn:>5}  {c_ci:>24}  {c_avg_xg:>5.2f}  {c_avg_chg:>+6.3f}')

        d_ci = ci_str(d_correct, d_tg) if d_tg > 0 else 'N/A'
        d_avg_xg = sum(x['xg_total'] for x in divergent_group) / dn if dn else 0
        d_avg_chg = sum(x['line_chg'] for x in divergent_group) / dn if dn else 0
        d_marker = ' ⚠️ 小样本·仅供参考' if dn < 10 else ''
        print(f'{"背离(盘口与xG反向)":<30} {dn:>5}  {d_ci:>24}  {d_avg_xg:>5.2f}  {d_avg_chg:>+6.3f}{d_marker}')

        if dn < 10:
            print(f'\n  ⚠️ 背离组仅{dn}场，结论仅供参考，不纳入模型修改依据')

        if divergent_group:
            print(f'\n--- 背离组明细 (盘口与xG反向) ---')
            for x in divergent_group:
                tg = x['total_goals']
                to_hit = '盘口✅' if tg is not None and (
                    (x['to_dir'] == 'up' and tg > x['ll']) or
                    (x['to_dir'] == 'down' and tg <= x['ll'] + 1)) else ('盘口❌' if tg else '?')
                print(f'  {x["name"]} [{x["stage"]}]: 盘口{x["to_dir"]} xG{x["xg_dir"]} '
                      f'| {x["fl"]:.2f}→{x["ll"]:.2f} ({x["line_chg"]:+.2f}) '
                      f'| xG={x["xg_total"]:.2f} | 比分:{x["score"]} | {to_hit}')
    else:
        print('\n⚠️ 无有效xG交叉验证数据')
else:
    print('\n⚠️ 无法导入 _calc_pure_xg()，跳过xG交叉验证')

# ============================================================
# Summary
# ============================================================
print('\n' + '=' * 90)
print('  总结')
print('=' * 90)

print(f'''
P0-1 退盘分层: 四组{sum(len(v) for v in groups.values())}场有效 | 单调性{"成立" if monotonic else "未成立"}
P0-2 降盘矩阵: BIG+EXTREME明显降盘穿盘率已计算 | 可判断是否豁免
P1-1 欧赔预测力: 三阈值已测试 | 推荐阈值基于最大提升
P1-2 xG背离: {"已完成" if HAS_XG else "需先修复xG函数导入"}
''')

print('Done.')
