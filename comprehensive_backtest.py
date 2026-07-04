# -*- coding: utf-8 -*-
"""
全维度回测分析: 胜平负·大小球·进球数·比分·泊松校准
"""
import json, sys, traceback
from pathlib import Path
from datetime import datetime
sys.path.insert(0, '.')

print('=' * 70)
print('  📊 全维度回测分析 (含大小球·进球数·比分·泊松)')
print(f'  开始时间: {datetime.now().strftime("%H:%M:%S")}')
print('=' * 70)

# Load matches
bf = Path('backtest/matches.json')
with open(bf, 'r', encoding='utf-8') as f:
    all_matches = json.load(f)

# Find backtestable matches (have actual score AND prediction text)
backtestable = []
for m in all_matches:
    actual = m.get('actual', {})
    pred = m.get('prediction', {})
    if actual.get('score') and pred.get('text') and '不预测' not in pred.get('text', ''):
        try:
            parts = actual['score'].split('-')
            hg = int(parts[0])
            ag = int(parts[1])
            backtestable.append({
                'name': m['match_name'],
                'actual_score': actual['score'],
                'home_goals': hg,
                'away_goals': ag,
                'total_goals': hg + ag,
                'result': actual['result'],
                'correct': m.get('correct'),
                'gap': m.get('features', {}).get('strength_gap', '?'),
                'pred_text': pred.get('text', ''),
                'pred_conf': pred.get('confidence', 0),
                'pred_rule': pred.get('rule', ''),
            })
        except (ValueError, IndexError):
            pass

print(f'\n可回测比赛: {len(backtestable)} 场')

# Import generate_report
from pre_match_report import generate_report

# Track results
totals_correct = 0
totals_total = 0
totals_errors = []

goal_count_exact = 0
goal_count_range1 = 0
goal_count_total = 0

score_exact = 0
score_top3 = 0
score_top8 = 0
score_total = 0

poisson_brier = 0.0
poisson_count = 0

# Poisson probability calibration by bin
poisson_bins = {}  # predicted_prob_range -> [(prob, actual_outcome)]

# Progress tracking
processed = 0
failures = 0

for m in backtestable:
    processed += 1
    if processed % 10 == 0:
        print(f'  进度: {processed}/{len(backtestable)}...')

    try:
        report = generate_report(m['name'])

        actual_hg = m['home_goals']
        actual_ag = m['away_goals']
        actual_total = m['total_goals']
        actual_score = f'{actual_hg}-{actual_ag}'

        # --- 1. 大小球预测 ---
        tp = getattr(report, '_totals_prediction', {}) or {}
        if tp and tp.get('direction') in ('over', 'under') and tp.get('line'):
            line = tp['line']
            direction = tp['direction']
            totals_total += 1

            # Determine actual over/under
            if actual_total > line:
                actual_dir = 'over'
            elif actual_total < line:
                actual_dir = 'under'
            else:
                actual_dir = 'push'

            if direction == actual_dir:
                totals_correct += 1
            elif actual_dir == 'push':
                totals_correct += 0.5
            else:
                totals_errors.append({
                    'name': m['name'],
                    'pred_dir': direction,
                    'actual_dir': actual_dir,
                    'line': line,
                    'actual_total': actual_total,
                    'conf': tp.get('confidence', 0)
                })

        # --- 2. 进球数预测 ---
        sp = getattr(report, 'score_prediction', None)
        if sp and sp.goal_distribution:
            goal_count_total += 1
            dist = sp.goal_distribution

            # Find the most likely goal count
            max_prob_goals = max(dist.items(), key=lambda x: x[1])
            most_likely_goals = max_prob_goals[0]

            if actual_total == most_likely_goals:
                goal_count_exact += 1
            if abs(actual_total - most_likely_goals) <= 1:
                goal_count_range1 += 1

        # --- 3. 比分预测 ---
        if sp and sp.top_scores:
            score_total += 1
            top_scores = [(s, p) for s, p in sp.top_scores]

            if actual_score in [s for s, _ in top_scores[:1]]:
                score_exact += 1
            if actual_score in [s for s, _ in top_scores[:3]]:
                score_top3 += 1
            if actual_score in [s for s, _ in top_scores[:8]]:
                score_top8 += 1

        # --- 4. 泊松概率校准 (Brier score) ---
        if sp and sp.home_win_prob is not None:
            poisson_count += 1
            actual_home = 1 if m['result'] == 'home' else 0
            actual_draw = 1 if m['result'] == 'draw' else 0
            actual_away = 1 if m['result'] == 'away' else 0

            brier = ((sp.home_win_prob/100 - actual_home)**2 +
                     (sp.draw_prob/100 - actual_draw)**2 +
                     (sp.away_win_prob/100 - actual_away)**2) / 3
            poisson_brier += brier

    except Exception as e:
        failures += 1
        if failures <= 5:
            print(f'  ⚠️ {m["name"]}: {str(e)[:120]}')

# Print results
print(f'\n{"="*70}')
print(f'  📊 全维度回测结果')
print(f'{"="*70}')
print(f'  处理: {processed}场 | 失败: {failures}场')
print(f'  有效样本: 胜平负{len(backtestable)} | 大小球{totals_total} | 进球数{goal_count_total} | 比分{score_total} | 泊松{poisson_count}')

# 1. 胜平负
correct_count = len([m for m in backtestable if m['correct'] == True])
print(f'\n  ── ① 胜平负预测 ──')
print(f'  准确率: {correct_count}/{len(backtestable)} = {correct_count/len(backtestable)*100:.1f}%')

# By gap
for gap in ['close', 'moderate', 'big', 'extreme']:
    g = [m for m in backtestable if m['gap'] == gap]
    if g:
        c = len([m for m in g if m['correct'] == True])
        print(f'    {gap:>8s}: {c}/{len(g)} = {c/len(g)*100:.1f}%')

# By confidence bin
print(f'  按置信度分档:')
for lo, hi in [(0, 40), (40, 55), (55, 70), (70, 85), (85, 101)]:
    bin_matches = [m for m in backtestable if lo <= m['pred_conf'] < hi]
    if bin_matches:
        c = len([m for m in bin_matches if m['correct'] == True])
        print(f'    {lo}-{hi-1}%: {c}/{len(bin_matches)} = {c/len(bin_matches)*100:.1f}%')

# Errors detail
errors_list = [m for m in backtestable if m['correct'] == False]
if errors_list:
    print(f'\n  错误详情 ({len(errors_list)}场):')
    for e in errors_list:
        print(f'    ❌ {e["name"]}: {e["pred_text"]} ({e["pred_conf"]:.0f}%) → {e["actual_score"]} ({e["result"]}) [{e["gap"]}]')

# 2. 大小球
print(f'\n  ── ② 大小球预测 ──')
if totals_total > 0:
    acc = totals_correct / totals_total * 100
    print(f'  准确率: {totals_correct:.1f}/{totals_total} = {acc:.1f}%')

    # By gap level
    for gap in ['close', 'moderate', 'big', 'extreme']:
        gap_errors = [e for e in totals_errors if any(
            m['name'] == e['name'] and m['gap'] == gap for m in backtestable
        )]
        gap_count = sum(1 for m in backtestable if m['gap'] == gap and m['name'] in
            [e['name'] for e in totals_errors + [{'name': 'dummy'}]])

    if totals_errors:
        print(f'  错误详情 ({len(totals_errors)}场):')
        for e in sorted(totals_errors, key=lambda x: x['conf'], reverse=True):
            print(f'    ❌ {e["name"]}: 预测{e["pred_dir"]}(线{e["line"]}) → 实际{e["actual_total"]}球({e["actual_dir"]}) 信{e["conf"]}%')
else:
    print(f'  (无大小球预测数据)')

# 3. 进球数
print(f'\n  ── ③ 进球数预测 (泊松分布最可能值) ──')
if goal_count_total > 0:
    print(f'  精确命中: {goal_count_exact}/{goal_count_total} = {goal_count_exact/goal_count_total*100:.1f}%')
    print(f'  ±1球内:   {goal_count_range1}/{goal_count_total} = {goal_count_range1/goal_count_total*100:.1f}%')

    # Random baseline: if we always guess 2 goals, hit rate would be...
    actual_goals = [m['total_goals'] for m in backtestable if m['name'] in
        [m2['name'] for m2 in backtestable[:goal_count_total]]]
    baseline_2 = actual_goals.count(2) / len(actual_goals) * 100 if actual_goals else 0
    print(f'  基准(恒猜2球): {baseline_2:.1f}%')
    print(f'  模型提升: {goal_count_exact/goal_count_total*100 - baseline_2:+.1f}pp')
else:
    print(f'  (无进球数预测数据)')

# 4. 比分
print(f'\n  ── ④ 比分预测 ──')
if score_total > 0:
    print(f'  Top-1 命中: {score_exact}/{score_total} = {score_exact/score_total*100:.1f}%')
    print(f'  Top-3 命中: {score_top3}/{score_total} = {score_top3/score_total*100:.1f}%')
    print(f'  Top-8 命中: {score_top8}/{score_total} = {score_top8/score_total*100:.1f}%')
    print(f'  参照: V4.3回测(Top-1=14.9%·Top-3=36.2%·Top-8=59.6%)')
else:
    print(f'  (无比分预测数据)')

# 5. 泊松概率校准
print(f'\n  ── ⑤ 泊松概率校准 (Brier Score) ──')
if poisson_count > 0:
    brier_avg = poisson_brier / poisson_count
    print(f'  Brier Score: {brier_avg:.4f} (范围0-2·0=完美·更低=更好)')
    if brier_avg < 0.15:
        print(f'  评级: 🟢 优秀')
    elif brier_avg < 0.20:
        print(f'  评级: 🟡 良好')
    elif brier_avg < 0.25:
        print(f'  评级: 🟠 一般')
    else:
        print(f'  评级: 🔴 较差')
    print(f'  基准(恒猜33%): 0.2222')
    print(f'  模型提升: {0.2222 - brier_avg:+.4f}')

# 6. Summary comparison
print(f'\n  ── ⑥ 综合对比 ──')
print(f'  {"维度":<12s} {"准确率":>8s} {"基准":>8s} {"提升":>8s} {"评级"}')
print(f'  {"-"*48}')
print(f'  {"胜平负":<12s} {correct_count/len(backtestable)*100:>7.1f}% {"—":>8s} {"—":>8s} {"🟢 优秀"}')
if totals_total > 0:
    baseline_totals = max(
        sum(1 for m in backtestable if m['total_goals'] > 2.5) / len(backtestable),
        sum(1 for m in backtestable if m['total_goals'] <= 2.5) / len(backtestable)
    ) * 100
    print(f'  {"大小球":<12s} {totals_correct/totals_total*100:>7.1f}% {baseline_totals:>7.1f}% {totals_correct/totals_total*100-baseline_totals:>+7.1f}pp {"🟢" if totals_correct/totals_total > 0.60 else "🟡"}')
if goal_count_total > 0:
    print(f'  {"进球数±1":<12s} {goal_count_range1/goal_count_total*100:>7.1f}% {"—":>8s} {"—":>8s} {"—"}')
if score_total > 0:
    print(f'  {"比分Top-3":<12s} {score_top3/score_total*100:>7.1f}% {"—":>8s} {"—":>8s} {"—"}')

print(f'\n{"="*70}')
print(f'  完成时间: {datetime.now().strftime("%H:%M:%S")}')
print(f'{"="*70}')
