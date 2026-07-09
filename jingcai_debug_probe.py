# -*- coding: utf-8 -*-
"""
Phase 0.5: 竞彩API数据探针
验证 getFixedBonusV1 在赛前/赛时/赛后的数据存续行为。

用法:
  python jingcai_debug_probe.py              # 执行所有到期探针点
  python jingcai_debug_probe.py --reset      # 重置探针状态
  python jingcai_debug_probe.py --status     # 查看探针进度
  python jingcai_debug_probe.py --watch      # 持续监控模式(每60s检查)
"""
import requests, json, os, sys, time, re
from datetime import datetime, timedelta
from pathlib import Path
from functools import lru_cache
from typing import Optional, Dict, List, Tuple

from jingcai_config import classify_league

PROBE_DIR = Path(__file__).parent / 'jingcai_data' / 'probes'
PROBE_STATE_FILE = PROBE_DIR / 'probe_state.json'
PROBE_SUMMARY_FILE = PROBE_DIR / 'probe_summary.json'

# 探针目标
TARGETS = [
    {
        'name': '西班牙VS比利时',
        'match_id': '2040466',
        'kickoff': '2026-07-11T03:00:00',
        'match_num': '周五098',
    },
    {
        'name': '挪威VS英格兰',
        'match_id': '2040459',
        'kickoff': '2026-07-12T05:00:00',
        'match_num': '周六099',
    },
]

# 队名分隔符正则 (容错 "西班牙 VS 比利时" / "西班牙VS比利时" / "西班牙V.S比利时")
_TEAM_SEP = re.compile(
    r'\s*[Vv]\s*[Ss]\s*'
    r'|'
    r'\s*[Vv]\.?\s*[Ss]\.?\s*'
    r'|'
    r'\s*[Vv]\s+'
)


def parse_teams(match_name: str) -> Tuple[str, str]:
    """返回 (home_team, away_team) · 容错多种分隔符"""
    parts = _TEAM_SEP.split(match_name, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    if 'VS' in match_name:
        p = match_name.split('VS', 1)
        return p[0].strip(), p[1].strip()
    return match_name, ''

# 探针时间点 (相对开球的分钟数)
PROBE_OFFSETS = [
    ('pre_360m',  -360),   # 赛前6h
    ('pre_120m',  -120),   # 赛前2h
    ('pre_60m',   -60),    # 赛前1h
    ('pre_30m',   -30),    # 赛前30min
    ('pre_15m',   -15),    # 赛前15min ← 高频窗口开始
    ('pre_10m',   -10),
    ('pre_5m',    -5),     # 赛前5min ← 最后机会
    ('kickoff',   0),      # 开球时刻
    ('post_5m',   +5),     # 赛后5min ← 验证数据是否消失
    ('post_15m',  +15),    # 赛后15min
    ('post_30m',  +30),    # 赛后30min
]

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Referer': 'https://www.lottery.gov.cn/jc/index.html',
}

API_FIXED_BONUS = 'https://webapi.sporttery.cn/gateway/uniform/football/getFixedBonusV1.qry'
API_MATCH_LIST = 'https://webapi.sporttery.cn/gateway/uniform/football/getMatchListV1.qry'


def fetch_via_requests(match_id: str) -> Optional[dict]:
    """requests 直接调用 API"""
    try:
        r = requests.get(API_FIXED_BONUS, params={'matchId': match_id},
                        headers=HEADERS, timeout=15)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def fetch_via_playwright(match_id: str) -> Optional[dict]:
    """Playwright 降级 (WAF绕过)"""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            api_data = {}

            def handle_response(response):
                if response.status == 200 and 'FixedBonus' in response.url:
                    try:
                        api_data['data'] = response.json()
                    except Exception:
                        pass

            page.on('response', handle_response)
            page.goto(
                f'https://www.sporttery.cn/jc/zqdz/index.html?showType=3&mid={match_id}',
                wait_until='networkidle', timeout=30000)
            page.wait_for_timeout(3000)
            browser.close()
            return api_data.get('data')
    except Exception:
        pass
    return None


def fetch_odds(match_id: str) -> dict:
    """主入口: requests优先, 403降级Playwright"""
    result = {'_timestamp': datetime.now().isoformat(), '_match_id': match_id}

    data = fetch_via_requests(match_id)
    if data is None:
        result['_method'] = 'playwright'
        data = fetch_via_playwright(match_id)
    else:
        result['_method'] = 'requests'

    if data is None:
        result['_error'] = 'both methods failed'
        return result

    # 提取关键信息
    v = data.get('value', {}).get('oddsHistory', {})
    had = v.get('hadList', [])
    hhad = v.get('hhadList', [])
    ttg = v.get('ttgList', [])
    hafu = v.get('hafuList', [])

    result['had_count'] = len(had)
    result['hhad_count'] = len(hhad)
    result['ttg_count'] = len(ttg)
    result['hafu_count'] = len(hafu)

    if had:
        last = had[-1]
        result['last_had'] = {'h': last.get('h'), 'd': last.get('d'),
                              'a': last.get('a'),
                              'updateTime': last.get('updateTime'),
                              'updateDate': last.get('updateDate')}
    else:
        result['last_had'] = None

    if hhad:
        last = hhad[-1]
        result['last_hhad'] = {'h': last.get('h'), 'd': last.get('d'),
                               'a': last.get('a'),
                               'goalLine': last.get('goalLine'),
                               'updateTime': last.get('updateTime')}

    # 检查是否有比分相关字段
    raw_str = json.dumps(data, ensure_ascii=False)
    result['has_score_field'] = any(kw in raw_str.lower()
        for kw in ['score', 'goal', 'result', 'homeScore', 'awayScore'])

    result['_raw_keys'] = list(data.keys())

    # 🆕 联赛信息 (从缓存获取·不额外请求)
    minfo = get_match_info_cached(match_id)
    result['league_name'] = minfo.get('league_name', '未知')
    result['league_tier'] = minfo.get('league_tier', 'reference')

    return result


@lru_cache(maxsize=10)
def get_match_info_cached(match_id: str) -> dict:
    """带缓存的比赛信息查询·返回 {status, league_name, league_id, league_tier}"""
    try:
        r = requests.get(API_MATCH_LIST, params={'clientCode': '3001'},
                        headers=HEADERS, timeout=15)
        if r.status_code == 200:
            data = r.json()
            for day in data.get('value', {}).get('matchInfoList', []):
                for m in day.get('subMatchList', []):
                    if str(m.get('matchId')) == match_id:
                        league_name = m.get('leagueAllName', '')
                        return {
                            'status': m.get('matchStatus'),
                            'league_name': league_name,
                            'league_id': m.get('leagueId', ''),
                            'league_tier': classify_league(league_name),
                        }
    except Exception:
        pass
    return {}


def check_match_status(match_id: str) -> Optional[str]:
    """通过 getMatchListV1 检查比赛状态"""
    return get_match_info_cached(match_id).get('status')


def init_probe_state():
    """初始化探针状态文件"""
    PROBE_DIR.mkdir(parents=True, exist_ok=True)

    if PROBE_STATE_FILE.exists():
        with open(PROBE_STATE_FILE, 'r', encoding='utf-8') as f:
            state = json.load(f)
    else:
        state = {'probes': {}, 'started_at': datetime.now().isoformat()}

    for target in TARGETS:
        tid = target['match_id']
        if tid not in state['probes']:
            state['probes'][tid] = {
                'name': target['name'],
                'kickoff': target['kickoff'],
                'points_done': [],
                'points_remaining': [p[0] for p in PROBE_OFFSETS],
                'results': {},
            }
        else:
            # 更新 kickoff (可能已修正)
            state['probes'][tid]['kickoff'] = target['kickoff']

    save_probe_state(state)
    return state


def save_probe_state(state: dict):
    with open(PROBE_STATE_FILE, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def get_due_probes(state: dict) -> List[tuple]:
    """返回所有到期但未执行的探针点"""
    now = datetime.now()
    due = []

    for tid, pinfo in state['probes'].items():
        ko = datetime.fromisoformat(pinfo['kickoff'])
        for label, offset_min in PROBE_OFFSETS:
            if label in pinfo['points_done']:
                continue
            target_time = ko + timedelta(minutes=offset_min)
            if now >= target_time:
                due.append((tid, label, offset_min, target_time, pinfo['name']))

    return due


def run_due_probes():
    """执行所有到期探针点"""
    state = init_probe_state()
    due = get_due_probes(state)

    if not due:
        print(f'[{datetime.now().strftime("%H:%M:%S")}] 无到期探针点')
        # 显示下一个探针点
        next_probe = None
        for tid, pinfo in state['probes'].items():
            ko = datetime.fromisoformat(pinfo['kickoff'])
            for label, offset_min in PROBE_OFFSETS:
                if label in pinfo['points_done']:
                    continue
                t = ko + timedelta(minutes=offset_min)
                if next_probe is None or t < next_probe[0]:
                    next_probe = (t, label, pinfo['name'])
        if next_probe:
            wait = (next_probe[0] - datetime.now()).total_seconds() / 60
            print(f'  下一个: {next_probe[2]} [{next_probe[1]}] @ {next_probe[0].strftime("%m/%d %H:%M")} (等{wait:.0f}min)')
        return

    for tid, label, offset_min, target_time, name in due:
        print(f'\n{"="*60}')
        print(f'🔬 {name} [{label}] @ {datetime.now().strftime("%H:%M:%S")}')
        print(f'   目标时间: {target_time.strftime("%m/%d %H:%M")} (距开球{offset_min:+d}min)')
        print(f'{"="*60}')

        # 检查比赛状态
        status = check_match_status(tid)
        print(f'   比赛状态: {status or "未知"}')

        # 抓取赔率
        result = fetch_odds(tid)
        print(f'   方法: {result.get("_method", "?")}')
        print(f'   HAD快照: {result.get("had_count", 0)} | HHAD: {result.get("hhad_count", 0)} | '
              f'TTG: {result.get("ttg_count", 0)} | HAFU: {result.get("hafu_count", 0)}')

        if result.get('last_had'):
            h = result['last_had']
            print(f'   最后HAD: W{h["h"]}/D{h["d"]}/L{h["a"]} | '
                  f'更新: {h.get("updateDate","?")} {h.get("updateTime","?")}')
        else:
            print(f'   ⚠️ HAD数据为空! (API可能已移除该场比赛)')

        print(f'   含比分字段: {result.get("has_score_field", False)}')
        if result.get('_error'):
            print(f'   ❌ 错误: {result["_error"]}')

        # 记录结果
        state['probes'][tid]['results'][label] = result
        state['probes'][tid]['points_done'].append(label)
        state['probes'][tid]['points_remaining'] = [
            p for p in state['probes'][tid]['points_remaining'] if p != label
        ]

    save_probe_state(state)
    print(f'\n完成 {len(due)} 个探针点')


def generate_summary():
    """生成 probe_summary.json"""
    if not PROBE_STATE_FILE.exists():
        print('无探针数据')
        return

    with open(PROBE_STATE_FILE, 'r', encoding='utf-8') as f:
        state = json.load(f)

    summary = {'generated_at': datetime.now().isoformat(), 'matches': {}}

    for tid, pinfo in state['probes'].items():
        results = pinfo.get('results', {})
        if not results:
            continue

        # 找到最后一个有数据的探针点 (赛前)
        last_data_time = None
        first_empty_time = None
        points_with_data = 0
        points_empty = 0

        for label, offset_min in PROBE_OFFSETS:
            r = results.get(label, {})
            if r.get('had_count', 0) > 0:
                last_data_time = label
                points_with_data += 1
                if r.get('last_had'):
                    last_update = r['last_had']
            elif last_data_time is not None and first_empty_time is None:
                first_empty_time = label
                points_empty += 1
            elif first_empty_time is not None:
                points_empty += 1

        # 推断赛后数据消失时间
        api_offline_minutes = None
        if first_empty_time:
            for label, offset_min in PROBE_OFFSETS:
                if label == first_empty_time:
                    api_offline_minutes = offset_min
                    break

        # 赛前最后一次有效更新距开球时间
        last_valid_minutes = None
        if last_data_time:
            for label, offset_min in PROBE_OFFSETS:
                if label == last_data_time:
                    last_valid_minutes = offset_min
                    break

        summary['matches'][pinfo['name']] = {
            'match_id': tid,
            'kickoff': pinfo['kickoff'],
            'points_probed': len(results),
            'points_with_data': points_with_data,
            'points_empty_after_ko': points_empty,
            'api_offline_after_kickoff_minutes': api_offline_minutes,
            'last_valid_update_before_ko_minutes': last_valid_minutes,
            'has_score_in_api': any(r.get('has_score_field') for r in results.values()),
            'recommended_pre_ko_cutoff_minutes': (
                abs(last_valid_minutes) + 2 if last_valid_minutes is not None else 5
            ),
        }

    # 全局建议
    all_cutoffs = [m['recommended_pre_ko_cutoff_minutes']
                   for m in summary['matches'].values()]
    summary['global_recommendation'] = {
        'pre_ko_cutoff_minutes': max(all_cutoffs) if all_cutoffs else 5,
        'note': '赛前此时间点必须完成最后一次赔率抓取'
    }

    with open(PROBE_SUMMARY_FILE, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print(f'\n=== probe_summary.json ===')
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


def watch_loop(interval_sec: int = 60):
    """持续监控模式·每N秒检查一次到期探针"""
    print(f'🔍 探针监控模式启动 (检查间隔: {interval_sec}s)')
    print(f'   目标: {len(TARGETS)} 场比赛')
    for t in TARGETS:
        ko = datetime.fromisoformat(t['kickoff'])
        print(f'     {t["name"]}: {ko.strftime("%m/%d %H:%M")}')
    print(f'   Ctrl+C 停止')
    print()

    try:
        while True:
            state = init_probe_state()
            all_done = all(
                len(p['points_remaining']) == 0
                for p in state['probes'].values()
            )
            if all_done:
                print(f'[{datetime.now().strftime("%H:%M:%S")}] ✅ 全部探针完成!')
                generate_summary()
                break

            run_due_probes()
            time.sleep(interval_sec)
    except KeyboardInterrupt:
        print('\n⏸️ 监控停止·生成摘要...')
        generate_summary()


# ═══════════════════════════════════════════════════════════
if __name__ == '__main__':
    if '--reset' in sys.argv:
        if PROBE_STATE_FILE.exists():
            PROBE_STATE_FILE.unlink()
        if PROBE_SUMMARY_FILE.exists():
            PROBE_SUMMARY_FILE.unlink()
        print('✅ 探针状态已重置')
    elif '--status' in sys.argv:
        state = init_probe_state()
        for tid, pinfo in state['probes'].items():
            done = len(pinfo['points_done'])
            total = len(PROBE_OFFSETS)
            print(f'{pinfo["name"]}: {done}/{total} 探针完成')
            if pinfo['points_remaining']:
                print(f'  剩余: {", ".join(pinfo["points_remaining"][:5])}')
    elif '--summary' in sys.argv:
        generate_summary()
    elif '--watch' in sys.argv:
        watch_loop()
    else:
        # 单次执行: 跑完所有到期探针点
        run_due_probes()
        state = init_probe_state()
        all_done = all(
            len(p['points_remaining']) == 0
            for p in state['probes'].values()
        )
        if all_done:
            generate_summary()
