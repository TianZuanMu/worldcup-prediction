# -*- coding: utf-8 -*-
"""
V3.0 回测自动化 (P3#17)
一键回测全部完赛+输出对比报告+分档统计。
"""

import json
from pathlib import Path
from typing import List, Dict, Tuple
from dataclasses import dataclass, field
from datetime import datetime


BACKTEST_DIR = Path(r"C:\Users\A\PyCharmMiscProject\backtest")
MATCHES_FILE = BACKTEST_DIR / "matches.json"


@dataclass
class BacktestResult:
    match_name: str = ''
    prediction: str = ''
    expected: str = ''
    actual_result: str = ''
    actual_score: str = ''
    confidence: float = 0.0
    gap_level: str = ''
    correct: bool = False
    skipped: bool = False
    notes: str = ''


def run_backtest(verbose: bool = False) -> Dict:
    """
    一键回测全部完赛场次。

    Returns:
        {total, correct, skipped, accuracy, by_gap, by_confidence, results, errors}
    """
    from pre_match_report import generate_report
    from knockout_motivation import refresh_standings
    from match_context import get_team_group, normalize_team_name

    with open(MATCHES_FILE, 'r', encoding='utf-8') as f:
        all_matches = json.load(f)

    # Filter valid matches
    valid = []
    skipped_list = []
    for m in all_matches:
        if m['actual']['result'] == 'pending':
            continue
        name = m['match_name']
        parts = name.replace('vs', 'VS').replace('Vs', 'VS').split('VS')
        if len(parts) != 2:
            continue
        home = normalize_team_name(parts[0].strip())
        away = normalize_team_name(parts[1].strip())
        hg = get_team_group(home)
        ag = get_team_group(away)
        if hg and ag and hg == ag:
            valid.append(m)
        else:
            skipped_list.append(f'{name} ({hg}vs{ag})')

    refresh_standings()

    # 🆕 V4.6: 回测数据匹配 — 三级回退策略
    xls_dir = Path('D:/')
    bf_dir = Path('C:/Users/A/PyCharmMiscProject/betfair_data')
    xls_types = ['european', 'asian', 'totals', 'handicap_index']
    xls_suffixes = ['(世界杯)欧洲数据', '(亚盘)', '(大小)', '(让球指数)']

    # 加载auto_fetch_config
    af_config = {}
    try:
        af_config_file = Path('C:/Users/A/PyCharmMiscProject/auto_fetch_config.json')
        if af_config_file.exists():
            with open(af_config_file, 'r', encoding='utf-8') as f:
                af_config = json.load(f)
    except Exception:
        pass

    # 缓存D:盘XLS文件列表
    xls_cache = list(xls_dir.glob('*.xls')) if xls_dir.exists() else []

    def _match_data_for_match(m: dict) -> tuple:
        """三级回退: 存储快照 → config → mtime"""
        name = m['match_name']
        try:
            ko = datetime.fromisoformat(m['kickoff'].replace('T', ' '))
        except Exception:
            return None, None

        # Tier 1: 存储的data_snapshot
        snap = m.get('data_snapshot', {})
        if snap and snap.get('xls_paths') and snap.get('betfair_snapshot_index') is not None:
            return snap['xls_paths'], snap['betfair_snapshot_index']

        # Tier 2: auto_fetch_config
        af_entry = af_config.get('matches', {}).get(name, {})
        af_paths = af_entry.get('last_xls_files')
        af_bf_count = af_entry.get('last_bf_snapshot_count')
        if af_paths and len(af_paths) >= 4 and af_bf_count:
            # 验证BF快照索引
            bf_file = bf_dir / f'{name}.json'
            if bf_file.exists():
                try:
                    with open(bf_file, encoding='utf-8') as f:
                        bf_data = json.load(f)
                    snaps = bf_data.get('snapshots', [])
                    # 找到最后一条赛前快照的索引
                    last_pre_idx = None
                    for idx, s in enumerate(snaps):
                        ts = s.get('timestamp', '')
                        if ts:
                            try:
                                if datetime.fromisoformat(ts) < ko:
                                    last_pre_idx = idx
                            except Exception:
                                pass
                    if last_pre_idx is not None:
                        return af_paths, last_pre_idx
                except Exception:
                    pass

        # Tier 3: mtime匹配
        paths = {}
        for i, xt in enumerate(xls_suffixes):
            file_type = xls_types[i]
            best = None
            for f in xls_cache:
                if name in f.name and xt in f.name:
                    try:
                        if datetime.fromtimestamp(f.stat().st_mtime) < ko:
                            if best is None or f.stat().st_mtime > best.stat().st_mtime:
                                best = f
                    except Exception:
                        pass
            if best:
                paths[file_type] = str(best)

        if len(paths) < 4:
            return None, None

        # BF: 匹配最后一条赛前快照
        bf_idx = None
        bf_file = bf_dir / f'{name}.json'
        if bf_file.exists():
            try:
                with open(bf_file, encoding='utf-8') as f:
                    bf_data = json.load(f)
                snaps = bf_data.get('snapshots', [])
                for idx, s in enumerate(snaps):
                    ts = s.get('timestamp', '')
                    if ts:
                        try:
                            if datetime.fromisoformat(ts) < ko:
                                bf_idx = idx
                        except Exception:
                            pass
            except Exception:
                pass

        if bf_idx is not None:
            return paths, bf_idx
        return None, None

    results: List[BacktestResult] = []
    correct = total = skipped = errors = 0
    skip_reasons = {'xls_missing': 0, 'bf_missing': 0, 'both_missing': 0}

    for m in valid:
        name = m['match_name']
        actual = m['actual']
        actual_result = actual['result']
        actual_score = actual['score']

        # 🆕 V4.6: 匹配赛前数据
        xls_paths, bf_index = _match_data_for_match(m)
        if xls_paths is None:
            skipped += 1
            if bf_index is None:
                skip_reasons['both_missing'] += 1
            else:
                skip_reasons['xls_missing'] += 1
            if verbose:
                print(f'⏭️ {name:28s} | {"数据不可恢复":25s} | {actual_result:5s} {actual_score:5s} | {"—":5s} | {"—"}')
            continue
        if bf_index is None:
            skip_reasons['bf_missing'] += 1

        try:
            r = generate_report(name, xls_paths=xls_paths, betfair_snapshot_index=bf_index)
        except Exception as e:
            errors += 1
            if verbose:
                print(f'  ❌ {name}: {e}')
            continue

        br = BacktestResult(
            match_name=name, prediction=r.v26_prediction,
            actual_result=actual_result, actual_score=actual_score,
            confidence=r.v26_confidence, gap_level=r.gap_level,
        )

        # Score prediction
        pred_text = r.v26_prediction
        # 🆕 V3.35: 使用赔率热门(低赔方)判定胜负·与资金热方区分
        hot = r.odds_favorite or r.betfair_hot_side

        if '⚠️ 不预测' in pred_text:
            br.skipped = True
            br.notes = 'EXTREME skip'
            skipped += 1
        elif '⚠️ 平局倾向' in pred_text:
            br.expected = 'draw'
            br.correct = (actual_result == 'draw')
        elif '⚠️ 热门不胜' in pred_text or '热门可能不胜' in pred_text:
            br.expected = 'not_' + hot if hot else 'not_home'
            br.correct = (br.expected == 'not_home' and actual_result != 'home') or \
                         (br.expected == 'not_away' and actual_result != 'away') or \
                         (br.expected == 'not_draw' and actual_result != 'draw')
        elif '热门胜' in pred_text and '⚠️' not in pred_text:
            br.expected = hot if hot else 'home'
            br.correct = (actual_result == br.expected)
        elif '热门仍赢' in pred_text and '⚠️' not in pred_text:
            br.expected = hot if hot else 'home'
            br.correct = (actual_result == br.expected)
        elif '客胜' in pred_text or '客胜倾向' in pred_text:
            br.expected = 'away'
            br.correct = (actual_result == 'away')
        elif '主队不败' in pred_text:
            br.expected = 'home_or_draw'
            br.correct = (actual_result in ('home', 'draw'))
        elif '平局风险' in pred_text:
            br.expected = 'draw'
            br.correct = (actual_result == 'draw')
        elif '冷门预警' in pred_text:
            br.expected = 'not_' + hot if hot else 'not_home'
            br.correct = (br.expected == 'not_home' and actual_result != 'home') or \
                         (br.expected == 'not_away' and actual_result != 'away')

        if not br.skipped:
            total += 1
            if br.correct:
                correct += 1

        results.append(br)
        if verbose:
            icon = '⏭️' if br.skipped else ('✅' if br.correct else '❌')
            print(f'{icon} {name:28s} | {pred_text[:25]:25s} | {actual_result:5s} {actual_score:5s} | {br.confidence:5.1f}% | {br.gap_level}')

    # By gap
    from collections import defaultdict
    by_gap = defaultdict(lambda: {'c': 0, 't': 0})
    for r in results:
        if not r.skipped:
            by_gap[r.gap_level]['t'] += 1
            if r.correct:
                by_gap[r.gap_level]['c'] += 1

    # By confidence
    by_conf = defaultdict(lambda: {'c': 0, 't': 0})
    for r in results:
        if not r.skipped:
            tier = f'{r.confidence // 10 * 10}-{(r.confidence // 10 + 1) * 10}%'
            by_conf[tier]['t'] += 1
            if r.correct:
                by_conf[tier]['c'] += 1

    # 🆕 V4.6: 数据跳过列表
    data_skip_list = [
        {'name': m['match_name'], 'reason': 'XLS+BF双缺'}
        for m in valid
        if not any(r.match_name == m['match_name'] for r in results)
    ]

    result = {
        'total': total, 'correct': correct, 'skipped': skipped,
        'errors': errors, 'legacy_skipped': len(skipped_list),
        'data_skipped': skip_reasons['xls_missing'] + skip_reasons['bf_missing'] + skip_reasons['both_missing'],
        'skip_reasons': dict(skip_reasons),
        'data_skip_list': data_skip_list,
        'data_coverage': {
            'xls': f'{total + skip_reasons["xls_missing"] + skip_reasons["both_missing"]}',
            'bf': f'{total + skip_reasons["bf_missing"] + skip_reasons["both_missing"]}',
            'both': f'{total}',
        },
        'accuracy': f'{correct}/{total} = {correct/total*100:.1f}%' if total > 0 else 'N/A',
        'by_gap': dict(by_gap),
        'by_confidence': dict(by_conf),
        'error_list': [
            {'name': r.match_name, 'pred': r.prediction, 'actual': r.actual_result,
             'conf': r.confidence, 'gap': r.gap_level}
            for r in results if not r.skipped and not r.correct
        ],
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }

    # 🆕 V4.6: 保存回测报告JSON
    try:
        report_file = BACKTEST_DIR / 'backtest_report.json'
        with open(report_file, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

    return result


def print_report(result: Dict):
    """打印回测报告"""
    print(f'\n{"="*70}')
    print(f'  V4.6 回测报告 — {result["generated_at"]}')
    print(f'{"="*70}')
    print(f'  准确率: {result["accuracy"]}')

    skip_info = result.get('skip_reasons', {})
    data_skip = result.get('data_skipped', 0)
    print(f'  跳过: {result["skipped"]} EXTREME | 数据缺失: {data_skip} '
          f'(XLS缺{skip_info.get("xls_missing",0)}·BF缺{skip_info.get("bf_missing",0)}·双缺{skip_info.get("both_missing",0)}) '
          f'| 错误: {result["errors"]} | 跨组旧数据: {result["legacy_skipped"]}')
    if result.get('data_coverage'):
        dc = result['data_coverage']
        print(f'  数据覆盖: XLS{dc["xls"]}·BF{dc["bf"]}·双全{dc["both"]}')
    print(f'\n  ── 按实力差距 ──')
    for g in ['close', 'moderate', 'big', 'extreme']:
        if g in result['by_gap']:
            d = result['by_gap'][g]
            print(f'    {g:10s}: {d["c"]}/{d["t"]} = {d["c"]/d["t"]*100:.0f}%')
    print(f'\n  ── 错误详情 ──')
    for e in result.get('error_list', []):
        print(f'    ❌ {e["name"]:28s} | {e["pred"][:30]:30s} | {e["actual"]:5s} | {e["conf"]}%')
    if result.get('data_skip_list'):
        print(f'\n  ── 数据缺失详情 ──')
        for s in result['data_skip_list']:
            print(f'    ⏭️ {s["name"]:28s} | {s["reason"]}')


if __name__ == '__main__':
    result = run_backtest(verbose=True)
    print_report(result)
