# -*- coding: utf-8 -*-
"""批量提取96场完赛XLS趋势数据 V2
新增: strength_gap/betfair_cold字段·文件mtime记录·数据对齐支持
"""
import os, re, json, xlrd
from collections import defaultdict

# ---- Load completed matches ----
with open('backtest/matches.json', 'r', encoding='utf-8') as f:
    matches = json.load(f)

completed = {}
for m in matches:
    if 'actual' in m and 'score' in m.get('actual', {}):
        name = m['match_name']
        features = m.get('features', {})
        completed[name] = {
            'stage': m.get('stage', 'GS'),
            'result': m['actual']['result'],
            'score': m['actual']['score'],
            'correct': m.get('correct'),
            'strength_gap': features.get('strength_gap', 'unknown'),
            'fifa_rank_gap': features.get('fifa_rank_gap'),
            'squad_value_ratio': features.get('squad_value_ratio'),
            'betfair_cold': features.get('betfair_cold'),
        }

# ---- Name mapping for mismatches (shared via config) ----
from config import CONF
name_map = CONF.name_map

# ---- Group XLS files ----
patterns = {
    'european': re.compile(r'^(.+?)\(世界杯\)欧洲数据\s*(?:\((\d+)\))?\.xls$'),
    'asian': re.compile(r'^(.+?)\(亚盘\)\s*(?:\((\d+)\))?\.xls$'),
    'totals': re.compile(r'^(.+?)\(大小\)\s*(?:\((\d+)\))?\.xls$'),
    # handicap_index files are collected for file grouping completeness but NOT parsed.
    # Parsing was excluded because: (a) 竞彩让球数据与其他维度分析目标不同,
    # (b) xls_trend_analysis.py covers cover-rate trends from handicap_index separately.
    # If needed, add parse_handicap_index() and include 'hi' in the results dict.
    'handicap_index': re.compile(r'^(.+?)\(让球指数\)\s*(?:\((\d+)\))?\.xls$'),
}

xls_files = [f for f in os.listdir('D:/') if f.endswith('.xls')]
by_match = defaultdict(lambda: {'european': [], 'asian': [], 'totals': [], 'handicap_index': []})
for f in xls_files:
    for ftype, pat in patterns.items():
        m = pat.match(f)
        if m:
            name = m.group(1)
            ver = int(m.group(2)) if m.group(2) else 0
            fpath = 'D:/' + f
            mtime = os.path.getmtime(fpath)
            by_match[name][ftype].append((f, ver, fpath, mtime))
            break

def resolve_name(cname):
    if cname in name_map:
        return name_map[cname]
    return cname

# ---- Extract functions ----
def float_or_none(val):
    try:
        return float(val)
    except (ValueError, TypeError):
        return None

def parse_european_fast(versions):
    """Extract first and last european odds: Row6=平均值(初始), Row7=即时值"""
    if len(versions) < 1:
        return None
    sorted_v = sorted(versions, key=lambda x: x[1])

    def read_eu(fpath):
        wb = xlrd.open_workbook(fpath)
        sh = wb.sheet_by_index(0)
        result = {}
        for label, ridx in [('avg', 6), ('inst', 7)]:
            vals = []
            for c in range(1, 7):
                vals.append(float_or_none(sh.cell_value(ridx, c)))
            result[label] = {'win': vals[0], 'draw': vals[1], 'lose': vals[2],
                           'wp': vals[3], 'dp': vals[4], 'lp': vals[5]}
        last_row = sh.nrows - 1
        last_data = [float_or_none(sh.cell_value(last_row, c)) for c in range(1, 4)]
        second_last = [float_or_none(sh.cell_value(last_row - 1, c)) for c in range(1, 4)]
        result['last_bookmaker'] = last_data
        result['second_last_bookmaker'] = second_last
        return result

    first = read_eu(sorted_v[0][2])
    last = read_eu(sorted_v[-1][2])

    return {
        'first': first, 'last': last,
        'first_ver': sorted_v[0][1], 'last_ver': sorted_v[-1][1],
        'first_mtime': sorted_v[0][3], 'last_mtime': sorted_v[-1][3],
        'total_vers': len(versions)
    }

def parse_asian_fast(versions):
    """Extract first and last asian handicap avg"""
    if len(versions) < 1:
        return None
    sorted_v = sorted(versions, key=lambda x: x[1])

    def read_avg(fpath):
        wb = xlrd.open_workbook(fpath)
        sh = wb.sheet_by_index(0)
        for r in range(min(sh.nrows, 5)):
            label = str(sh.cell_value(r, 0)).strip()
            if label == '平均值':
                return {
                    'hw': float_or_none(sh.cell_value(r, 1)),
                    'line': str(sh.cell_value(r, 2)).strip() if sh.cell_value(r, 2) else '',
                    'aw': float_or_none(sh.cell_value(r, 3)),
                    'ihw': float_or_none(sh.cell_value(r, 5)),
                    'iline': str(sh.cell_value(r, 6)).strip() if sh.cell_value(r, 6) else '',
                    'iaw': float_or_none(sh.cell_value(r, 7)),
                }
        return None

    first = read_avg(sorted_v[0][2])
    last = read_avg(sorted_v[-1][2])
    return {
        'first': first, 'last': last,
        'first_ver': sorted_v[0][1], 'last_ver': sorted_v[-1][1],
        'first_mtime': sorted_v[0][3], 'last_mtime': sorted_v[-1][3],
        'total_vers': len(versions)
    }

def parse_totals_fast(versions):
    """Extract first and last totals avg"""
    if len(versions) < 1:
        return None
    sorted_v = sorted(versions, key=lambda x: x[1])

    def read_avg(fpath):
        wb = xlrd.open_workbook(fpath)
        sh = wb.sheet_by_index(0)
        for r in range(min(sh.nrows, 5)):
            label = str(sh.cell_value(r, 0)).strip()
            if label == '平均值':
                line_val = str(sh.cell_value(r, 2)).strip() if sh.cell_value(r, 2) else ''
                iline_val = str(sh.cell_value(r, 6)).strip() if sh.cell_value(r, 6) else ''
                return {
                    'ow': float_or_none(sh.cell_value(r, 1)),
                    'line': line_val,
                    'uw': float_or_none(sh.cell_value(r, 3)),
                    'iow': float_or_none(sh.cell_value(r, 5)),
                    'iline': iline_val,
                    'iuw': float_or_none(sh.cell_value(r, 7)),
                }
        return None

    first = read_avg(sorted_v[0][2])
    last = read_avg(sorted_v[-1][2])
    return {
        'first': first, 'last': last,
        'first_ver': sorted_v[0][1], 'last_ver': sorted_v[-1][1],
        'first_mtime': sorted_v[0][3], 'last_mtime': sorted_v[-1][3],
        'total_vers': len(versions)
    }

# ---- Process all matches ----
print(f'Processing {len(completed)} matches...')
results = []
errors = []

for cname, info in sorted(completed.items()):
    xname = resolve_name(cname)
    if xname not in by_match:
        parts = cname.split('VS')
        if len(parts) == 2:
            rev = parts[1].strip() + 'VS' + parts[0].strip()
            rev2 = resolve_name(rev)
            if rev2 in by_match:
                xname = rev2
            elif rev in by_match:
                xname = rev
        if xname not in by_match:
            errors.append(cname)
            continue

    v = by_match[xname]
    eu = parse_european_fast(v['european']) if v['european'] else None
    ah = parse_asian_fast(v['asian']) if v['asian'] else None
    to = parse_totals_fast(v['totals']) if v['totals'] else None

    results.append({
        'name': cname, 'xname': xname,
        'stage': info['stage'], 'result': info['result'],
        'score': info['score'], 'correct': info['correct'],
        'strength_gap': info['strength_gap'],
        'fifa_rank_gap': info['fifa_rank_gap'],
        'betfair_cold': info['betfair_cold'],
        'eu': eu, 'ah': ah, 'to': to,
    })

print(f'Success: {len(results)}, Errors: {len(errors)}')
if errors:
    for e in errors:
        print(f'  MISSING: {e}')

# Stats
with_gap = sum(1 for r in results if r['strength_gap'] != 'unknown')
print(f'Matches with strength_gap: {with_gap}/{len(results)}')

with open('trend_analysis_raw.json', 'w', encoding='utf-8') as f:
    json.dump(results, f, ensure_ascii=False, indent=2, default=str)
print('Saved trend_analysis_raw.json')
