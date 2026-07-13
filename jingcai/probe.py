# -*- coding: utf-8 -*-
"""
竞彩API数据探针 · V2.0
验证 getFixedBonusV1 在赛前/赛时/赛后的数据存续行为。

核心发现: 竞彩赔率常在赛前数小时即停止更新（锁盘），
         赛后数据不消失，hadList 始终返回完整历史。

用法:
  python jingcai_debug_probe.py --now        # 立即诊断所有目标·输出锁盘结论
  python jingcai_debug_probe.py --rapid      # 快速模式(5点·智能跳过·30s心跳)
  python jingcai_debug_probe.py --watch      # 完整监控模式(11点·60s轮询)
  python jingcai_debug_probe.py --status     # 查看探针进度
  python jingcai_debug_probe.py --summary    # 生成 probe_summary.json
  python jingcai_debug_probe.py --reset      # 重置探针状态 ⚠️ 会删除所有历史数据
"""
import requests, json, os, sys, time, re
from datetime import datetime, timedelta
from pathlib import Path
from functools import lru_cache
from typing import Optional, Dict, List, Tuple

from jingcai.config import classify_league, NO_PROXY

PROBE_DIR = Path(__file__).parent / 'data' / 'probes'
PROBE_STATE_FILE = PROBE_DIR / 'probe_state.json'
PROBE_SUMMARY_FILE = PROBE_DIR / 'probe_summary.json'

# ═══════════════════════════════════════════════════════════
# 探针目标 (已完成场次仅保留在 probe_state.json 中·不在此列表)
# ═══════════════════════════════════════════════════════════

TARGETS = [
    {
        'name': '瓦萨VS塞伊奈约基',
        'match_id': '2040471',
        'kickoff': '2026-07-11T00:00:00',
        'match_num': '周五201',
    },
    {
        'name': '西班牙VS比利时',
        'match_id': '2040466',
        'kickoff': '2026-07-11T03:00:00',
        'match_num': '周五098',
    },
]

# ═══════════════════════════════════════════════════════════
# 探针调度表
# ═══════════════════════════════════════════════════════════

# 完整模式 (--watch)
PROBE_OFFSETS = [
    ('pre_360m',  -360),
    ('pre_120m',  -120),
    ('pre_60m',   -60),
    ('pre_30m',   -30),
    ('pre_15m',   -15),
    ('pre_10m',   -10),
    ('pre_5m',    -5),
    ('kickoff',   0),
    ('post_5m',   +5),
    ('post_15m',  +15),
    ('post_30m',  +30),
]

# 快速模式 (--rapid)
PROBE_OFFSETS_RAPID = [
    ('now_startup', None),   # 启动即刻·不受时间限制
    ('pre_60m',     -60),
    ('pre_10m',     -10),
    ('kickoff',      0),
    ('post_15m',    +15),
]

# 智能跳过: now_startup 发现锁盘超过此小时数→跳过剩余点
SKIP_IF_LOCKED_HOURS = 1.0
SKIP_REASON_LOCKED = "锁盘过早·后续点无变化"

# 快速模式超时
WATCH_TIMEOUT_HOURS = 24

# 队名分隔符正则
_TEAM_SEP = re.compile(
    r'\s*[Vv]\s*[Ss]\s*'
    r'|'
    r'\s*[Vv]\.?\s*[Ss]\.?\s*'
    r'|'
    r'\s*[Vv]\s+'
)

# 🆕 V1.1: 完整浏览器头绕过 Tencent EdgeOne WAF (2026-07-13)
# 竞彩在 getFixedBonusV1 端点部署了 WAF·仅 UA+Referer 返回 403
# SEC_FETCH + ACCEPT + ORIGIN → HTTP 200
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    'Referer': 'https://www.sporttery.cn/jc/zqdz/index.html',
    'Origin': 'https://www.sporttery.cn',
    'Sec-Fetch-Dest': 'empty',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Site': 'same-site',
}

API_FIXED_BONUS = 'https://webapi.sporttery.cn/gateway/uniform/football/getFixedBonusV1.qry'
API_MATCH_LIST = 'https://webapi.sporttery.cn/gateway/uniform/football/getMatchListV1.qry'


# ═══════════════════════════════════════════════════════════
# API 通信
# ═══════════════════════════════════════════════════════════

def parse_teams(match_name: str) -> Tuple[str, str]:
    """返回 (home_team, away_team) · 容错多种分隔符"""
    parts = _TEAM_SEP.split(match_name, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    if 'VS' in match_name:
        p = match_name.split('VS', 1)
        return p[0].strip(), p[1].strip()
    return match_name, ''


def fetch_via_requests(match_id: str) -> Optional[dict]:
    """requests 直接调用 API"""
    try:
        r = requests.get(API_FIXED_BONUS, params={'matchId': match_id},
                        headers=HEADERS, proxies=NO_PROXY, timeout=15)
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

    raw_str = json.dumps(data, ensure_ascii=False)
    result['has_score_field'] = any(kw in raw_str.lower()
        for kw in ['score', 'goal', 'result', 'homeScore', 'awayScore'])
    result['_raw_keys'] = list(data.keys())

    minfo = get_match_info_cached(match_id)
    result['league_name'] = minfo.get('league_name', '未知')
    result['league_tier'] = minfo.get('league_tier', 'reference')

    return result


@lru_cache(maxsize=10)
def get_match_info_cached(match_id: str) -> dict:
    """带缓存的比赛信息查询·返回 {status, league_name, league_id, league_tier}"""
    try:
        r = requests.get(API_MATCH_LIST, params={'clientCode': '3001'},
                        headers=HEADERS, proxies=NO_PROXY, timeout=15)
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


# ═══════════════════════════════════════════════════════════
# 辅助计算
# ═══════════════════════════════════════════════════════════

def _calc_idle_hours(last_had: dict) -> float:
    """从 last_had 计算距最后调赔的小时数·异常返回 -1.0"""
    if not last_had:
        return -1.0
    try:
        lu = datetime.strptime(
            f"{last_had.get('updateDate', '')} {last_had.get('updateTime', '')}",
            '%Y-%m-%d %H:%M:%S')
        return (datetime.now() - lu).total_seconds() / 3600
    except Exception:
        return -1.0


def _find_next_probe(state: dict, rapid: bool = False) -> Optional[Tuple[datetime, str, str]]:
    """返回 (target_time, label, match_name) 或 None"""
    offsets = PROBE_OFFSETS_RAPID if rapid else PROBE_OFFSETS
    best = None
    for tid, pinfo in state['probes'].items():
        try:
            ko = datetime.fromisoformat(pinfo['kickoff'])
        except Exception:
            continue
        for label, offset_min in offsets:
            if label in pinfo.get('points_done', []):
                continue
            if offset_min is None:
                continue  # now_startup 不受时间调度
            t = ko + timedelta(minutes=offset_min)
            if best is None or t < best[0]:
                best = (t, label, pinfo['name'])
    return best


def _calc_cutoff_from_snapshot(real_points: dict, kickoff_str: str,
                                skipped_count: int) -> dict:
    """
    从探针结果推导 pre_ko_cutoff_minutes。

    返回: {'cutoff_minutes': int|None, 'method': 'exact'|'lower_bound'|'none', 'detail': str}

    三种情况:
      exact       — 有赛后空数据点·精确知道数据消失时间
      lower_bound — 仅有 now_startup·锁盘时间≤采样时距开球时间
      none        — 无有效数据
    """
    from datetime import timezone, timedelta
    try:
        ko = datetime.fromisoformat(kickoff_str)
        if ko.tzinfo is None:
            ko = ko.replace(tzinfo=timezone(timedelta(hours=8)))  # CST
    except Exception:
        return {'cutoff_minutes': None, 'method': 'none', 'detail': '无法解析开球时间'}

    # 情况A: 有赛后探针点 → 精确判定
    last_data_label = None
    first_empty_label = None

    for label, offset_min in PROBE_OFFSETS:
        r = real_points.get(label, {})
        if not r or r.get('_skipped'):
            continue
        if r.get('had_count', 0) > 0:
            last_data_label = label
        elif last_data_label is not None and first_empty_label is None:
            first_empty_label = label

    if first_empty_label:
        for label, offset_min in PROBE_OFFSETS:
            if label == first_empty_label:
                return {
                    'cutoff_minutes': abs(offset_min) + 2,
                    'method': 'exact',
                    'detail': f'数据在{label}(距开球{offset_min:+d}min)消失·最后有效{last_data_label}',
                }

    # 情况B: 只有 now_startup 或被跳过的点 → 下界推断
    if skipped_count > 0 or 'now_startup' in real_points:
        startup = real_points.get('now_startup', {})
        startup_ts = startup.get('_timestamp')
        if startup_ts:
            try:
                sample_time = datetime.fromisoformat(startup_ts)
                min_before_ko = (ko - sample_time).total_seconds() / 60
                if min_before_ko > 0:
                    return {
                        'cutoff_minutes': int(min_before_ko),
                        'method': 'lower_bound',
                        'detail': f'启动采样时距开球{min_before_ko:.0f}min·锁盘时间≤此值',
                    }
            except Exception:
                pass

    # 情况B fallback: 找所有探针点中最晚的调赔时间
    latest_lu = None
    latest_label = None
    for label, r in real_points.items():
        # 检查 HAD
        last = r.get('last_had', {})
        if last and last.get('updateDate') and last.get('updateTime'):
            try:
                lu = datetime.strptime(
                    f"{last['updateDate']} {last['updateTime']}",
                    '%Y-%m-%d %H:%M:%S')
                if lu.tzinfo is None:
                    lu = lu.replace(tzinfo=timezone(timedelta(hours=8)))
                if latest_lu is None or lu > latest_lu:
                    latest_lu = lu
                    latest_label = f'{label}/HAD'
            except Exception:
                pass
        # 检查 HHAD (可能比 HAD 更新)
        last_hhad = r.get('last_hhad', {})
        if last_hhad and last_hhad.get('updateTime'):
            # HHAD 只有 updateTime·用 HAD 的 updateDate 补全
            hhad_date = last.get('updateDate', '') if last else ''
            try:
                lu = datetime.strptime(
                    f"{hhad_date} {last_hhad['updateTime']}",
                    '%Y-%m-%d %H:%M:%S')
                if lu.tzinfo is None:
                    lu = lu.replace(tzinfo=timezone(timedelta(hours=8)))
                if latest_lu is None or lu > latest_lu:
                    latest_lu = lu
                    latest_label = f'{label}/HHAD'
            except Exception:
                pass

    if latest_lu:
        min_before_ko = (ko - latest_lu).total_seconds() / 60
        if min_before_ko > 0:
            return {
                'cutoff_minutes': int(min_before_ko),
                'method': 'lower_bound',
                'detail': f'{latest_label}最后调赔{latest_lu.strftime("%m/%d %H:%M")}·距开球{min_before_ko:.0f}min',
            }

    return {'cutoff_minutes': None, 'method': 'none', 'detail': '无有效探针数据'}


def _get_first_skip_reason(results: dict) -> Optional[str]:
    """获取第一个 skipped 点的原因"""
    for label, r in results.items():
        if r.get('_skipped') and r.get('_reason'):
            return r['_reason']
    return None


# ═══════════════════════════════════════════════════════════
# 探针状态管理
# ═══════════════════════════════════════════════════════════

def init_probe_state():
    """初始化探针状态文件·自动为新目标拉取联赛名"""
    PROBE_DIR.mkdir(parents=True, exist_ok=True)

    if PROBE_STATE_FILE.exists():
        try:
            with open(PROBE_STATE_FILE, 'r', encoding='utf-8') as f:
                content = f.read()
                state = json.loads(content) if content.strip() else {'probes': {}}
        except json.JSONDecodeError:
            state = {'probes': {}}  # 文件损坏→重建
    else:
        state = {'probes': {}, 'started_at': datetime.now().isoformat()}

    for target in TARGETS:
        tid = target['match_id']
        if tid not in state['probes']:
            # 新目标 → 拉取联赛名
            minfo = get_match_info_cached(tid)
            state['probes'][tid] = {
                'name': target['name'],
                'kickoff': target['kickoff'],
                'league': minfo.get('league_name', '未知'),
                'league_tier': minfo.get('league_tier', 'reference'),
                'points_done': [],
                'points_remaining': [p[0] for p in PROBE_OFFSETS],
                'results': {},
            }
        else:
            # 已存在 → 补充缺失字段 + 更新 kickoff
            if 'league' not in state['probes'][tid]:
                minfo = get_match_info_cached(tid)
                state['probes'][tid]['league'] = minfo.get('league_name', '未知')
                state['probes'][tid]['league_tier'] = minfo.get('league_tier', 'reference')
            state['probes'][tid]['kickoff'] = target['kickoff']

    save_probe_state(state)
    return state


def save_probe_state(state: dict):
    """原子写入: 先写临时文件再替换·避免读侧读到半截内容"""
    tmp = PROBE_STATE_FILE.with_suffix('.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    tmp.replace(PROBE_STATE_FILE)


def _skip_remaining_points(state: dict, match_id: str, reason: str):
    """将该场剩余所有探针点标记为 skipped（而非正常完成）"""
    pinfo = state['probes'].get(match_id)
    if not pinfo:
        return

    skipped_labels = []
    for label in pinfo['points_remaining']:
        pinfo['results'][label] = {'_skipped': True, '_reason': reason}
        skipped_labels.append(label)

    pinfo['points_done'].extend(skipped_labels)
    pinfo['points_remaining'] = [
        lb for lb in pinfo['points_remaining']
        if lb not in skipped_labels
    ]


def get_due_probes(state: dict, rapid: bool = False) -> List[tuple]:
    """返回所有到期但未执行的探针点"""
    now = datetime.now()
    due = []
    offsets = PROBE_OFFSETS_RAPID if rapid else PROBE_OFFSETS

    for tid, pinfo in state['probes'].items():
        try:
            ko = datetime.fromisoformat(pinfo['kickoff'])
        except Exception:
            continue
        for label, offset_min in offsets:
            if label in pinfo['points_done']:
                continue
            if offset_min is None:
                # now_startup: 无条件触发（不受时间限制）
                due.append((tid, label, 0, datetime.now(), pinfo['name']))
                continue
            target_time = ko + timedelta(minutes=offset_min)
            if now >= target_time:
                due.append((tid, label, offset_min, target_time, pinfo['name']))

    return due


# ═══════════════════════════════════════════════════════════
# 探针执行
# ═══════════════════════════════════════════════════════════

def run_due_probes(rapid: bool = False):
    """执行所有到期探针点·rapid=True 时使用快速调度表+智能跳过"""
    state = init_probe_state()
    due = get_due_probes(state, rapid=rapid)

    if not due:
        return state

    for tid, label, offset_min, target_time, name in due:
        print(f'\n{"="*60}')
        print(f'🔬 {name} [{label}] @ {datetime.now().strftime("%H:%M:%S")}')
        if offset_min:
            print(f'   目标时间: {target_time.strftime("%m/%d %H:%M")} (距开球{offset_min:+d}min)')
        else:
            print(f'   类型: 启动即刻采样')
        print(f'{"="*60}')

        status = check_match_status(tid)
        print(f'   比赛状态: {status or "未知"}')

        result = fetch_odds(tid)
        print(f'   方法: {result.get("_method", "?")}')
        print(f'   HAD快照: {result.get("had_count", 0)} | HHAD: {result.get("hhad_count", 0)} | '
              f'TTG: {result.get("ttg_count", 0)} | HAFU: {result.get("hafu_count", 0)}')

        if result.get('last_had'):
            h = result['last_had']
            idle_h = _calc_idle_hours(result['last_had'])
            lock_str = f' | 🔒 锁盘{idle_h:.1f}h' if idle_h >= SKIP_IF_LOCKED_HOURS else ''
            print(f'   最后HAD: W{h["h"]}/D{h["d"]}/L{h["a"]} | '
                  f'更新: {h.get("updateDate","?")} {h.get("updateTime","?")}{lock_str}')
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

        # 🆕 智能跳过: now_startup 发现锁盘 → 跳过剩余所有点
        if label == 'now_startup' and result.get('last_had'):
            idle_h = _calc_idle_hours(result['last_had'])
            if idle_h >= SKIP_IF_LOCKED_HOURS:
                remaining = len(state['probes'][tid]['points_remaining'])
                print(f'   🔒 {name}: 已锁盘{idle_h:.1f}h → 跳过剩余{remaining}个探针点')
                _skip_remaining_points(state, tid,
                    f"锁盘{idle_h:.1f}h·{SKIP_REASON_LOCKED}")

    save_probe_state(state)
    print(f'\n完成 {len(due)} 个探针点')
    return state


# ═══════════════════════════════════════════════════════════
# --now 即时诊断
# ═══════════════════════════════════════════════════════════

def _suggest_action(active_count: int) -> str:
    """根据 --now 结果给出下一步建议"""
    if active_count == 0:
        return "✅ 所有场次均已锁盘 → 直接执行 --summary，无需 --rapid"
    else:
        return f"🔄 {active_count} 场仍在更新 → 执行 --rapid 继续监控"


def run_now_all():
    """立即查询所有目标·直接输出锁盘结论"""
    from datetime import datetime
    now = datetime.now()

    # 确保 state 中有联赛信息
    state = init_probe_state()
    active_count = 0

    print(f'🔍 即时诊断 ({now.strftime("%H:%M:%S")})')
    print(f'{"="*60}')

    for t in TARGETS:
        tid = t['match_id']
        league = state['probes'].get(tid, {}).get('league', '未知')

        result = fetch_odds(tid)
        last = result.get('last_had', {})

        if last:
            idle_h = _calc_idle_hours(last)
            if idle_h >= SKIP_IF_LOCKED_HOURS:
                lock_msg = f"🔒 锁盘{idle_h:.1f}h"
            elif idle_h >= 0:
                lock_msg = f"🔓 活跃(距今{idle_h:.1f}h)"
                active_count += 1
            else:
                lock_msg = "⚠️ 无法判断"
        else:
            lock_msg = "❌ 无数据"

        print(f"  [{league}] {t['name']}: "
              f"W{last.get('h','?')}/{last.get('d','?')}/{last.get('a','?')} "
              f"| {lock_msg} "
              f"| {result.get('had_count',0)} snapshots")

    # 已完成场次（法国等不在 TARGETS 中）
    print(f'\n{"="*60}')
    print('已完成场次:')
    for tid, pinfo in state['probes'].items():
        if tid in [t['match_id'] for t in TARGETS]:
            continue
        league = pinfo.get('league', '未知')
        for label, r in sorted(pinfo.get('results', {}).items(),
                                key=lambda x: x[0]):
            if not r.get('_skipped') and r.get('last_had'):
                last = r['last_had']
                idle_h = _calc_idle_hours(last)
                print(f"  [{league}] {pinfo['name']}: "
                      f"已完成·最后调赔{last.get('updateDate','?')} {last.get('updateTime','?')} "
                      f"(距今{idle_h:.1f}h)")
                break

    print(f'\n💡 {_suggest_action(active_count)}')


# ═══════════════════════════════════════════════════════════
# 摘要生成
# ═══════════════════════════════════════════════════════════

def _build_league_recommendations(matches: dict) -> dict:
    """按联赛分组推荐 cutoff 值·排除过期数据·取最保守估计"""
    by_league = {}
    for name, info in matches.items():
        league = info.get('league', 'unknown')
        cutoff = info.get('recommended_pre_ko_cutoff_minutes')
        method = info.get('cutoff_method', 'unknown')
        detail = info.get('cutoff_detail', '')
        if cutoff is None:
            continue
        # 排除明显过期数据: cutoff > 24h = 仅1个旧探针点·无参考价值
        if cutoff > 1440:
            continue
        if league not in by_league:
            by_league[league] = []
        by_league[league].append({
            'match': name,
            'cutoff_minutes': cutoff,
            'method': method,
            'detail': detail,
        })

    result = {}
    for league, entries in sorted(by_league.items()):
        vals = [e['cutoff_minutes'] for e in entries]
        # 用最小值: 最近一次调赔距开球的时间→采集器需覆盖到此
        conservative = min(vals)
        # 加 60min 安全缓冲
        recommended = max(60, conservative - 60)
        result[league] = {
            'pre_ko_cutoff_minutes': recommended,
            'raw_min_lock_minutes': conservative,
            'confidence': 'high' if len(vals) >= 2 else 'low',
            'evidence': f"{len(vals)}场: {', '.join(e['match'] for e in entries)}",
        }
    result['unknown'] = {
        'pre_ko_cutoff_minutes': 60,
        'raw_min_lock_minutes': None,
        'confidence': 'default_fallback',
        'evidence': '无有效数据·默认60分钟',
    }

    return {
        'by_league': result,
        'default': 60,
    }


def generate_summary(partial: bool = False):
    """生成 probe_summary.json·独立于 TARGETS 遍历 state 中所有条目"""
    if not PROBE_STATE_FILE.exists():
        print('无探针数据')
        return

    with open(PROBE_STATE_FILE, 'r', encoding='utf-8') as f:
        state = json.load(f)

    summary = {
        'generated_at': datetime.now().isoformat(),
        'partial': partial,
        'completion': {
            'total_probes': sum(len(p.get('results', {})) for p in state['probes'].values()),
            'total_matches_in_state': len(state['probes']),
        },
        'matches': {},
    }

    for tid, pinfo in state['probes'].items():
        results = pinfo.get('results', {})
        if not results:
            continue

        # 分离真实点和跳过点
        real_points = {k: v for k, v in results.items() if not v.get('_skipped')}
        skipped_count = len(results) - len(real_points)

        # 用 _derive_cutoff 替代旧逻辑
        cutoff = _calc_cutoff_from_snapshot(
            real_points, pinfo['kickoff'], skipped_count)

        # 统计
        points_with_data = sum(1 for r in real_points.values()
                               if r.get('had_count', 0) > 0)

        summary['matches'][pinfo['name']] = {
            'match_id': tid,
            'kickoff': pinfo['kickoff'],
            'league': pinfo.get('league', 'unknown'),
            'league_tier': pinfo.get('league_tier', 'reference'),
            'total_points': len(results),
            'real_points': len(real_points),
            'skipped_count': skipped_count,
            'skipped_reason': _get_first_skip_reason(results),
            'points_with_data': points_with_data,
            'has_score_in_api': any(r.get('has_score_field')
                                    for r in real_points.values()),
            'recommended_pre_ko_cutoff_minutes': cutoff['cutoff_minutes'],
            'cutoff_method': cutoff['method'],
            'cutoff_detail': cutoff['detail'],
        }

    # 按联赛分组推荐
    summary['global_recommendation'] = _build_league_recommendations(
        summary['matches'])

    # 写入
    with open(PROBE_SUMMARY_FILE, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print(f'\n=== probe_summary.json ===')
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


# ═══════════════════════════════════════════════════════════
# 监控模式
# ═══════════════════════════════════════════════════════════

def _heartbeat(state, last_beat: float, rapid: bool = False) -> float:
    """5分钟心跳·避免用户以为挂了"""
    now = time.time()
    if now - last_beat < 300:
        return last_beat

    next_probe = _find_next_probe(state, rapid=rapid)
    if next_probe:
        t, label, name = next_probe
        wait_min = (t - datetime.now()).total_seconds() / 60
        print(f"[心跳 {datetime.now().strftime('%H:%M')}] "
              f"等待中·下个: {name} [{label}] @ {t.strftime('%m/%d %H:%M')} "
              f"(等{wait_min:.0f}min)")
    else:
        print(f"[心跳 {datetime.now().strftime('%H:%M')}] 无待调度探针点")
    return now


def watch_loop(interval_sec: int = 60):
    """完整监控模式·11点·60s轮询"""
    print(f'🔍 探针监控模式启动 (检查间隔: {interval_sec}s)')
    print(f'   目标: {len(TARGETS)} 场比赛')
    for t in TARGETS:
        ko = datetime.fromisoformat(t['kickoff'])
        print(f'     {t["name"]}: {ko.strftime("%m/%d %H:%M")}')
    print(f'   Ctrl+C 停止\n')

    last_beat = 0.0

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

            prev_due = len(get_due_probes(state))
            run_due_probes()
            if prev_due == 0:
                last_beat = _heartbeat(state, last_beat)
            time.sleep(interval_sec)
    except KeyboardInterrupt:
        print('\n⏸️ 监控停止·生成摘要...')
        generate_summary()


def watch_loop_rapid():
    """快速模式: 5个关键点 · 30s轮询 · 24h超时 · 智能跳过"""
    start = time.time()
    print(f'⚡ 探针快速模式启动 (检查间隔: 30s · 超时: {WATCH_TIMEOUT_HOURS}h)')
    print(f'   目标: {len(TARGETS)} 场比赛')
    for t in TARGETS:
        ko = datetime.fromisoformat(t['kickoff'])
        print(f'     {t["name"]}: {ko.strftime("%m/%d %H:%M")}')
    print(f'   智能跳过: 锁盘>{SKIP_IF_LOCKED_HOURS}h → 自动跳过剩余点')
    print(f'   Ctrl+C 停止\n')

    last_beat = 0.0

    try:
        while True:
            # 超时保护
            if time.time() - start > WATCH_TIMEOUT_HOURS * 3600:
                print(f'\n⏱️ 超时 {WATCH_TIMEOUT_HOURS}h · 强制生成部分摘要')
                generate_summary(partial=True)
                return

            state = init_probe_state()

            all_done = all(
                len(p['points_remaining']) == 0
                for tid, p in state['probes'].items()
                if tid in [t['match_id'] for t in TARGETS]
            )
            if all_done:
                print(f'\n[{datetime.now().strftime("%H:%M:%S")}] ✅ 全部探针完成!')
                generate_summary()
                return

            prev_due = len(get_due_probes(state, rapid=True))
            run_due_probes(rapid=True)
            if prev_due == 0:
                last_beat = _heartbeat(state, last_beat, rapid=True)
            time.sleep(30)
    except KeyboardInterrupt:
        print('\n⏸️ 监控停止·生成摘要...')
        generate_summary(partial=True)


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    if '--reset' in sys.argv:
        if PROBE_STATE_FILE.exists():
            PROBE_STATE_FILE.unlink()
        if PROBE_SUMMARY_FILE.exists():
            PROBE_SUMMARY_FILE.unlink()
        print('✅ 探针状态已重置\n⚠️ 法国VS摩洛哥历史数据已丢失·需重新采集')

    elif '--status' in sys.argv:
        state = init_probe_state()
        for tid, pinfo in state['probes'].items():
            done = len(pinfo['points_done'])
            total = len(PROBE_OFFSETS)
            skipped = sum(1 for r in pinfo.get('results', {}).values()
                         if r.get('_skipped'))
            extra = ''
            if skipped:
                extra = f' (含{skipped}个智能跳过)'
            league = pinfo.get('league', '')
            print(f'[{league}] {pinfo["name"]}: {done}/{total} 探针完成{extra}')
            if pinfo['points_remaining']:
                print(f'  剩余: {", ".join(pinfo["points_remaining"][:5])}')

    elif '--summary' in sys.argv:
        generate_summary()

    elif '--now' in sys.argv:
        run_now_all()

    elif '--rapid' in sys.argv:
        watch_loop_rapid()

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
