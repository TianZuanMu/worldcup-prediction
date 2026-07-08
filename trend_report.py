# -*- coding: utf-8 -*-
"""生成96场完赛趋势分析报告"""
import json

with open('trend_analysis_raw.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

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

# ===== SECTION 1: 欧赔趋势 =====
print('=' * 80)
print('一、欧洲赔率趋势（初版→最新版）')
print('=' * 80)

eu_shifts = {'win_down': 0, 'win_up': 0, 'draw_down': 0, 'draw_up': 0,
             'lose_down': 0, 'lose_up': 0, 'stable': 0}
eu_details = []

for d in data:
    eu = d.get('eu')
    if not eu or not eu.get('first') or not eu.get('last'):
        continue
    f = eu['first']['inst']  # Row 7 = 即时值
    l = eu['last']['inst']
    if f['win'] is None or l['win'] is None:
        continue

    w_chg = l['win'] - f['win']
    d_chg = l['draw'] - f['draw'] if f['draw'] and l['draw'] else 0
    lo_chg = l['lose'] - f['lose'] if f['lose'] and l['lose'] else 0

    if w_chg < -0.1: eu_shifts['win_down'] += 1
    elif w_chg > 0.1: eu_shifts['win_up'] += 1
    if d_chg < -0.1: eu_shifts['draw_down'] += 1
    elif d_chg > 0.1: eu_shifts['draw_up'] += 1
    if lo_chg < -0.1: eu_shifts['lose_down'] += 1
    elif lo_chg > 0.1: eu_shifts['lose_up'] += 1

    if abs(w_chg) < 0.05 and abs(lo_chg) < 0.05:
        eu_shifts['stable'] += 1

    if w_chg < -0.1:
        dir_desc = '主胜赔跌(看好主队)'
    elif w_chg > 0.1:
        dir_desc = '主胜赔涨(看衰主队)'
    elif lo_chg < -0.1:
        dir_desc = '客胜赔跌(看好客队)'
    elif lo_chg > 0.1:
        dir_desc = '客胜赔涨(看衰客队)'
    else:
        dir_desc = '稳定'

    eu_details.append({
        'name': d['name'], 'stage': d['stage'], 'result': d['result'],
        'w_chg': round(w_chg, 3), 'd_chg': round(d_chg, 3), 'lo_chg': round(lo_chg, 3),
        'dir': dir_desc,
        'first': '%.2f/%.2f/%.2f' % (f['win'], f['draw'], f['lose']),
        'last': '%.2f/%.2f/%.2f' % (l['win'], l['draw'], l['lose']),
    })

print('')
print('总计 %d 场有效欧赔数据' % len(eu_details))
print('')
print('赔率变动方向分布:')
print('  主胜赔下降(看好主队): %d 场' % eu_shifts['win_down'])
print('  主胜赔上升(看衰主队): %d 场' % eu_shifts['win_up'])
print('  平赔下降: %d 场' % eu_shifts['draw_down'])
print('  平赔上升: %d 场' % eu_shifts['draw_up'])
print('  客胜赔下降(看好客队): %d 场' % eu_shifts['lose_down'])
print('  客胜赔上升(看衰客队): %d 场' % eu_shifts['lose_up'])
print('  稳定不变: %d 场' % eu_shifts['stable'])

print('')
print('--- 主胜赔降幅最大 TOP15（最受看好）---')
for e in sorted(eu_details, key=lambda x: x['w_chg'])[:15]:
    print('  [%s] %s: %s -> %s  主胜%.2f | 赛果:%s' % (
        e['stage'], e['name'], e['first'], e['last'], e['w_chg'], e['result']))

print('')
print('--- 主胜赔升幅最大 TOP15（最被看衰）---')
for e in sorted(eu_details, key=lambda x: x['w_chg'], reverse=True)[:15]:
    print('  [%s] %s: %s -> %s  主胜+%.2f | 赛果:%s' % (
        e['stage'], e['name'], e['first'], e['last'], e['w_chg'], e['result']))

print('')
print('--- 平赔降幅最大 TOP15（平局预期增强）---')
for e in sorted(eu_details, key=lambda x: x['d_chg'])[:15]:
    print('  [%s] %s: %s -> %s  平赔%.2f | 赛果:%s' % (
        e['stage'], e['name'], e['first'], e['last'], e['d_chg'], e['result']))

# ===== SECTION 2: 亚盘趋势 =====
print('')
print('=' * 80)
print('二、亚盘趋势（初版→最新版）')
print('=' * 80)

ah_shifts = {'up': 0, 'down': 0, 'same': 0}
ah_details = []

for d in data:
    ah = d.get('ah')
    if not ah or not ah.get('first') or not ah.get('last'):
        continue
    f = ah['first']
    l = ah['last']
    if not f or not l:
        continue

    fl = parse_line(f.get('line'))
    ll = parse_line(l.get('line'))
    if fl is None or ll is None:
        continue

    line_chg = ll - fl
    if line_chg > 0.1:
        ah_shifts['up'] += 1
        line_dir = '升盘(让球方增强)'
    elif line_chg < -0.1:
        ah_shifts['down'] += 1
        line_dir = '降盘(让球方减弱)'
    else:
        ah_shifts['same'] += 1
        line_dir = '盘口不变'

    hw_chg = l.get('hw', 0) - f.get('hw', 0) if f.get('hw') and l.get('hw') else 0
    aw_chg = l.get('aw', 0) - f.get('aw', 0) if f.get('aw') and l.get('aw') else 0

    ah_details.append({
        'name': d['name'], 'stage': d['stage'], 'result': d['result'],
        'fline': f.get('line', '?'), 'lline': l.get('line', '?'),
        'line_chg': round(line_chg, 2), 'line_dir': line_dir,
        'hw_chg': round(hw_chg, 2) if hw_chg else 0,
        'aw_chg': round(aw_chg, 2) if aw_chg else 0,
    })

print('')
print('总计 %d 场有效亚盘数据' % len(ah_details))
print('')
print('盘口变化分布:')
print('  升盘: %d 场 (%d%%)' % (ah_shifts['up'], ah_shifts['up']*100//len(ah_details)))
print('  降盘: %d 场 (%d%%)' % (ah_shifts['down'], ah_shifts['down']*100//len(ah_details)))
print('  不变: %d 场 (%d%%)' % (ah_shifts['same'], ah_shifts['same']*100//len(ah_details)))

print('')
print('--- 升盘比赛（让球方增强）---')
for e in sorted(ah_details, key=lambda x: x['line_chg'], reverse=True):
    if e['line_chg'] > 0:
        print('  [%s] %s: %s -> %s (+%.2f) | 赛果:%s' % (
            e['stage'], e['name'], e['fline'], e['lline'], e['line_chg'], e['result']))

print('')
print('--- 降盘比赛（让球方减弱）---')
for e in sorted(ah_details, key=lambda x: x['line_chg']):
    if e['line_chg'] < 0:
        print('  [%s] %s: %s -> %s (%.2f) | 赛果:%s' % (
            e['stage'], e['name'], e['fline'], e['lline'], e['line_chg'], e['result']))

print('')
print('--- 盘口不变·水位剧变（>=0.15）---')
for a in ah_details:
    if abs(a['line_chg']) < 0.1 and (abs(a['hw_chg']) >= 0.15 or abs(a['aw_chg']) >= 0.15):
        print('  [%s] %s: 盘口%s不变 | 主水%+.2f 客水%+.2f | 赛果:%s' % (
            a['stage'], a['name'], a['fline'], a['hw_chg'], a['aw_chg'], a['result']))

# ===== SECTION 3: 大小球趋势 =====
print('')
print('=' * 80)
print('三、大小球趋势（初版→最新版）')
print('=' * 80)

to_shifts = {'up': 0, 'down': 0, 'same': 0, 'no_data': 0}
to_details = []

for d in data:
    to = d.get('to')
    if not to or not to.get('first') or not to.get('last'):
        to_shifts['no_data'] += 1
        continue
    f = to['first']
    l = to['last']
    if not f or not l:
        to_shifts['no_data'] += 1
        continue

    fl = parse_line(f.get('line'))
    ll = parse_line(l.get('line'))
    if fl is None or ll is None:
        to_shifts['no_data'] += 1
        continue

    line_chg = ll - fl
    if line_chg > 0.1:
        to_shifts['up'] += 1
        dir_desc = '升盘(预期进球增加)'
    elif line_chg < -0.1:
        to_shifts['down'] += 1
        dir_desc = '降盘(预期进球减少)'
    else:
        to_shifts['same'] += 1
        dir_desc = '盘口不变'

    to_details.append({
        'name': d['name'], 'stage': d['stage'], 'result': d['result'],
        'score': d.get('score', '?'),
        'fline': f.get('line', '?'), 'lline': l.get('line', '?'),
        'line_chg': round(line_chg, 2), 'dir_desc': dir_desc,
    })

print('')
print('总计 %d 场有效大小球数据 (另有 %d 场无数据)' % (len(to_details), to_shifts['no_data']))
print('')
print('大小球盘口变化分布:')
print('  升盘(预期进球增加): %d 场 (%d%%)' % (to_shifts['up'], to_shifts['up']*100//max(1,len(to_details))))
print('  降盘(预期进球减少): %d 场 (%d%%)' % (to_shifts['down'], to_shifts['down']*100//max(1,len(to_details))))
print('  不变: %d 场 (%d%%)' % (to_shifts['same'], to_shifts['same']*100//max(1,len(to_details))))

print('')
print('--- 大小球降盘比赛（退盘·预期小球）---')
for e in sorted(to_details, key=lambda x: x['line_chg']):
    if e['line_chg'] < 0:
        print('  [%s] %s: %s -> %s (%.2f) | 比分:%s | 赛果:%s' % (
            e['stage'], e['name'], e['fline'], e['lline'], e['line_chg'], e['score'], e['result']))

print('')
print('--- 大小球升盘比赛（预期大球）---')
for e in sorted(to_details, key=lambda x: x['line_chg'], reverse=True):
    if e['line_chg'] > 0:
        print('  [%s] %s: %s -> %s (+%.2f) | 比分:%s | 赛果:%s' % (
            e['stage'], e['name'], e['fline'], e['lline'], e['line_chg'], e['score'], e['result']))

# ===== SECTION 4: 综合 =====
print('')
print('=' * 80)
print('四、综合统计摘要')
print('=' * 80)

# 退盘与实际进球
total_goals = {}
for d in data:
    score = d.get('score', '')
    if score and '-' in str(score):
        try:
            parts = str(score).split('-')
            tg = int(parts[0]) + int(parts[1])
        except: tg = None
    else: tg = None
    total_goals[d['name']] = tg

to_match = {t['name']: t for t in to_details}
drop_correct = 0
drop_total = 0
for t in to_details:
    tg = total_goals.get(t['name'])
    if tg is None: continue
    fl = parse_line(t['fline'])
    if fl is None: continue
    if t['line_chg'] < -0.2:  # 退盘
        drop_total += 1
        if tg <= fl + 1:  # 小球判断正确
            drop_correct += 1

if drop_total > 0:
    print('')
    print('退盘(>=0.25)预示小球准确率: %d/%d = %.1f%%' % (
        drop_correct, drop_total, drop_correct*100/drop_total))

# 关键淘汰赛趋势
print('')
print('--- R16淘汰赛 趋势特征 ---')
r16_matches = [d for d in data if d.get('stage') == 'R16']
for d in r16_matches:
    eu_match = [e for e in eu_details if e['name'] == d['name']]
    ah_match = [a for a in ah_details if a['name'] == d['name']]
    to_match2 = [t for t in to_details if t['name'] == d['name']]
    eu_info = eu_match[0] if eu_match else None
    ah_info = ah_match[0] if ah_match else None
    to_info = to_match2[0] if to_match2 else None
    print('  %s (%s) | 比分:%s' % (d['name'], d['result'], d.get('score', '?')))
    if eu_info:
        print('    欧赔: %s -> %s (%s)' % (eu_info['first'], eu_info['last'], eu_info['dir']))
    if ah_info:
        print('    亚盘: %s -> %s (%s)' % (ah_info['fline'], ah_info['lline'], ah_info['line_dir']))
    if to_info:
        print('    大小: %s -> %s (%s)' % (to_info['fline'], to_info['lline'], to_info['dir_desc']))

print('')
print('Done.')
