# -*- coding: utf-8 -*-
"""
竞彩赔率采集器 · Phase 1
双通道采集 (requests + Playwright 降级) · 指数退避重试 · 赛果轮询

用法:
  python jingcai_collector.py              # 单次调度 tick
  python jingcai_collector.py --daemon     # 守护进程模式 (每分钟 tick)
  python jingcai_collector.py --sync       # 同步比赛列表 (从 API 拉取并写入 DB)
"""
import time, sys, sqlite3, logging
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict

from jingcai.config import (
    COLLECT_SCHEDULE, get_collect_interval, _calc_seconds_to_ko,
    ACTIVE_WINDOW_BEFORE_KO_HOURS,
    POST_MATCH_RESULT_CHECK_INTERVAL, POST_MATCH_RESULT_TIMEOUT_HOURS,
    MAX_RETRIES, RETRY_BACKOFF_BASE, RETRY_BACKOFF_MAX,
    HIGH_FREQ_WINDOW_SECONDS, classify_league,
    JC_API_MATCH_LIST, NO_PROXY,
)
from jingcai.db import (
    get_db, init_db, upsert_match,
    get_active_matches_in_window, save_all_pools,
)
from jingcai.probe import (
    fetch_odds, fetch_via_requests, fetch_via_playwright,
    get_match_info_cached,
)

# ═══════════════════════════════════════════════════════════
# 日志
# ═══════════════════════════════════════════════════════════

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%m/%d %H:%M:%S',
)
log = logging.getLogger('jingcai')


# ═══════════════════════════════════════════════════════════
# 采集结果
# ═══════════════════════════════════════════════════════════

class CollectResult:
    def __init__(self, success: bool, method: str = '',
                 saved: dict = None, error: str = '', retries: int = 0):
        self.success = success
        self.method = method
        self.saved = saved or {}
        self.error = error
        self.retries = retries


# ═══════════════════════════════════════════════════════════
# 单场赔率采集
# ═══════════════════════════════════════════════════════════

def collect_odds_for_match(match_id: int, match_info: dict) -> CollectResult:
    """
    对单场比赛执行一次赔率采集。失败自动重试 (指数退避)。
    is_backfill 由 DB 自动判断 (首次 = 回填全部历史).
    """
    last_error = ''
    for attempt in range(MAX_RETRIES + 1):  # 1 原始 + N 重试
        try:
            result = _do_collect(match_id, match_info)
            if result.success:
                result.retries = attempt
                return result
            last_error = result.error
        except Exception as e:
            last_error = str(e)

        if attempt < MAX_RETRIES:
            backoff = min(RETRY_BACKOFF_BASE * (2 ** attempt), RETRY_BACKOFF_MAX)
            log.warning(f'{match_info.get("home_team","")}VS{match_info.get("away_team","")} '
                        f'采集失败·{backoff}s后重试({attempt+1}/{MAX_RETRIES}): {last_error}')
            time.sleep(backoff)

    return CollectResult(success=False, error=f'重试{MAX_RETRIES}次后仍失败: {last_error}')


def _do_collect(match_id: int, match_info: dict) -> CollectResult:
    """
    单次采集: 根据距开球时间选择策略 → API 拉取 → DB 写入.
    赛前 ≤30min: Playwright 优先 (规避 WAF).
    其他时段: requests 优先 → 失败降级 Playwright.
    """
    seconds_to_ko = _calc_seconds_to_ko(match_info['kickoff'])
    method = ''

    if 0 < seconds_to_ko <= HIGH_FREQ_WINDOW_SECONDS:
        # 高压窗口: Playwright 优先
        data = fetch_via_playwright(str(match_id))
        method = 'playwright_priority'
    else:
        # 常规: requests 优先
        data = fetch_via_requests(str(match_id))
        method = 'requests'
        if data is None:
            data = fetch_via_playwright(str(match_id))
            method = 'playwright_fallback'

    if data is None:
        return CollectResult(success=False, error='双通道均失败')

    # 写入 DB
    conn = get_db()
    try:
        odds_history = data.get('value', {}).get('oddsHistory', {})
        if not odds_history:
            return CollectResult(success=False, error='API 返回无 oddsHistory')

        # 首次采集 → 回填全部历史 (含初盘)
        existing = conn.execute(
            "SELECT COUNT(*) FROM odds_snapshot WHERE match_id=? AND pool_code='HAD'",
            (match_id,)
        ).fetchone()[0]
        is_backfill = (existing == 0)

        saved = save_all_pools(conn, match_id, odds_history, is_backfill=is_backfill)
        conn.execute(
            "UPDATE match_info SET last_odds_collect_unix=? WHERE match_id=?",
            (int(time.time()), match_id)
        )
        conn.commit()
        return CollectResult(success=True, method=method, saved=saved)
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════
# 赛果采集
# ═══════════════════════════════════════════════════════════

def _collect_result(conn: sqlite3.Connection, match_id: int,
                    match_info: dict) -> bool:
    """
    赛后赛果轮询: 从 getMatchListV1 获取比分.
    返回 True = 成功获取赛果, False = 还需继续等待.

    关键: 无论是否拿到赛果, last_result_check_unix 都会更新,
          避免无限重复请求.
    """
    now_unix = int(time.time())

    try:
        import requests
        r = requests.get(JC_API_MATCH_LIST, params={'clientCode': '3001'},
                        headers={
                            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
                            'Referer': 'https://www.lottery.gov.cn/jc/index.html',
                        }, proxies=NO_PROXY, timeout=15)
        if r.status_code != 200:
            conn.execute(
                "UPDATE match_info SET last_result_check_unix=? WHERE match_id=?",
                (now_unix, match_id))
            conn.commit()
            return False

        data = r.json()
        for day in data.get('value', {}).get('matchInfoList', []):
            for m in day.get('subMatchList', []):
                if str(m.get('matchId')) != str(match_id):
                    continue
                status = m.get('matchStatus', '')
                home = m.get('homeScore')
                away = m.get('awayScore')

                if status == 'Finished' and home is not None and away is not None:
                    conn.execute("""
                        UPDATE match_info
                        SET status='Finished', home_score=?, away_score=?,
                            result_source='jingcai_api', result_collected=1,
                            last_result_check_unix=?
                        WHERE match_id=?
                    """, (home, away, now_unix, match_id))
                    conn.commit()
                    log.info(f'{match_info.get("home_team","")}VS{match_info.get("away_team","")} '
                             f'赛果已采集: {home}-{away}')
                    return True
                else:
                    # 比赛未结束或比分未出
                    conn.execute(
                        "UPDATE match_info SET last_result_check_unix=? WHERE match_id=?",
                        (now_unix, match_id))
                    conn.commit()
                    return False

        # 未找到该 match_id (API 可能已移除)
        conn.execute(
            "UPDATE match_info SET last_result_check_unix=? WHERE match_id=?",
            (now_unix, match_id))
        conn.commit()
        return False

    except Exception as e:
        log.warning(f'赛果采集异常 match_id={match_id}: {e}')
        conn.execute(
            "UPDATE match_info SET last_result_check_unix=? WHERE match_id=?",
            (now_unix, match_id))
        conn.commit()
        return False


# ═══════════════════════════════════════════════════════════
# 调度主循环
# ═══════════════════════════════════════════════════════════

def _get_define_matches_in_window(conn, now: int) -> List[dict]:
    """
    返回窗口内所有 Define 状态的比赛。
    条件: kickoff 在 [now, now+72h]·status='Define'·未过期(开球后<4h)。
    注意: 探活窗口与采集窗口对齐(72h)·竞彩通常提前2-3天开盘·覆盖充分。
    """
    window_end = now + ACTIVE_WINDOW_BEFORE_KO_HOURS * 3600
    expired = now - 4 * 3600  # 开球超过4h不再探活

    rows = conn.execute("""
        SELECT match_id, home_team, away_team, league_all_name,
               league_tier, kickoff, kickoff_unix, status,
               last_odds_collect_unix, last_result_check_unix, result_collected
        FROM match_info
        WHERE status = 'Define'
          AND kickoff_unix BETWEEN ? AND ?
          AND kickoff_unix > ?
        ORDER BY kickoff_unix ASC
    """, (now, window_end, expired)).fetchall()

    col_names = ['match_id', 'home_team', 'away_team', 'league_all_name',
                 'league_tier', 'kickoff', 'kickoff_unix', 'status',
                 'last_odds_collect_unix', 'last_result_check_unix', 'result_collected']
    return [{col_names[i]: row[i] for i in range(len(col_names))} for row in rows]


def _probe_match_open(match_id: int) -> bool:
    """
    用 getFixedBonusV1 探测比赛是否实际开盘。
    检查 hadList[-1] 的 h/d/a 是否有有效赔率值 (> 0)。
    2 次尝试 (1 原始 + 1 重试)·超时 10s。

    返回 True = 已开盘 · False = 确实未开盘或探测失败。
    """
    import requests
    url = 'https://webapi.sporttery.cn/gateway/uniform/football/getFixedBonusV1.qry'
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
        'Referer': 'https://www.sporttery.cn/jc/zqdz/index.html',
        'Origin': 'https://www.sporttery.cn',
        'Sec-Fetch-Dest': 'empty',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Site': 'same-site',
    }

    for attempt in range(2):
        try:
            r = requests.get(url, params={'matchId': str(match_id)},
                           headers=headers, proxies=NO_PROXY, timeout=10)
            data = r.json()
            had = data.get('value', {}).get('oddsHistory', {}).get('hadList', [])
            if not had:
                return False
            latest = had[-1]
            h = latest.get('h')
            d = latest.get('d')
            a = latest.get('a')
            # 任一赔率有效且 > 0 → 已开盘
            if any(v is not None and float(v) > 0 for v in (h, d, a)):
                return True
            return False
        except Exception:
            if attempt == 0:
                time.sleep(2)
    return False


def scheduler_tick() -> dict:
    """
    单次调度 tick: 遍历活跃比赛 · 判断是否需采集赔率或赛果.
    返回 {'odds_collected': N, 'result_checks': M, 'errors': [...]}
    """
    conn = get_db()
    now = time.time()
    stats = {'odds_collected': 0, 'result_checks': 0, 'errors': []}

    try:
        matches = get_active_matches_in_window(
            conn,
            hours_before=ACTIVE_WINDOW_BEFORE_KO_HOURS,
            result_timeout_hours=POST_MATCH_RESULT_TIMEOUT_HOURS,
        )
    except Exception as e:
        conn.close()
        stats['errors'].append(f'get_active_matches: {e}')
        return stats

    # 🆕 Define 探活: getMatchListV1 遗漏的比赛用 getFixedBonusV1 补发现
    define_matches = _get_define_matches_in_window(conn, now)
    for m in define_matches:
        mid = m['match_id']
        if _probe_match_open(mid):
            conn.execute(
                "UPDATE match_info SET status='Selling' WHERE match_id=?",
                (mid,))
            conn.commit()
            log.info(f'Define探活: {mid} {m["home_team"]}VS{m["away_team"]} → 转为Selling')
            m['status'] = 'Selling'
            matches.append(m)

    for m in matches:
        mid = m['match_id']
        seconds_to_ko = m['kickoff_unix'] - now

        if seconds_to_ko > 0:
            # ── 赛前: 赔率采集 ──
            interval_min = get_collect_interval(seconds_to_ko)
            if interval_min is None:
                continue

            last_collect = m.get('last_odds_collect_unix', 0) or 0
            next_due = last_collect + interval_min * 60
            if now < next_due:
                continue

            result = collect_odds_for_match(mid, m)
            if result.success:
                stats['odds_collected'] += 1
                saved_detail = ' · '.join(
                    f'{k}={v}' for k, v in result.saved.items() if v)
                log.info(f'{m["home_team"]}VS{m["away_team"]} '
                         f'[{result.method}] {saved_detail or "无新增"}')
            else:
                stats['errors'].append(
                    f'{m["home_team"]}VS{m["away_team"]}: {result.error}')

        else:
            # ── 赛后: 赛果轮询 ──
            hours_since_ko = -seconds_to_ko / 3600
            if hours_since_ko > POST_MATCH_RESULT_TIMEOUT_HOURS:
                continue

            last_check = m.get('last_result_check_unix', 0) or 0
            next_check = last_check + POST_MATCH_RESULT_CHECK_INTERVAL * 60
            if now < next_check:
                continue

            ok = _collect_result(conn, mid, m)
            stats['result_checks'] += 1
            if not ok:
                log.debug(f'{m["home_team"]}VS{m["away_team"]} 赛果未就绪')

    conn.close()
    return stats


# ═══════════════════════════════════════════════════════════
# 比赛列表同步
# ═══════════════════════════════════════════════════════════

def sync_match_list() -> int:
    """
    从 getMatchListV1 拉取所有 Selling 比赛 · 写入 match_info.
    返回新发现的比赛数。
    """
    import requests
    conn = get_db()
    url = JC_API_MATCH_LIST
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Referer': 'https://www.lottery.gov.cn/jc/index.html',
    }

    try:
        r = requests.get(url, params={'clientCode': '3001'},
                        headers=headers, proxies=NO_PROXY, timeout=15)
        data = r.json()
    except Exception as e:
        log.error(f'获取比赛列表失败: {e}')
        conn.close()
        return 0

    new_count = 0
    updated_count = 0
    for day in data.get('value', {}).get('matchInfoList', []):
        for m in day.get('subMatchList', []):
            match_id = m.get('matchId')
            if not match_id:
                continue
            existing = conn.execute(
                "SELECT status FROM match_info WHERE match_id=?", (match_id,)
            ).fetchone()
            if existing:
                # 状态变更 (Define→Selling·Selling→Finished) 同步
                new_status = m.get('matchStatus', '')
                if existing[0] != new_status:
                    conn.execute(
                        "UPDATE match_info SET status=? WHERE match_id=?",
                        (new_status, match_id))
                    updated_count += 1
                continue
            upsert_match(conn, m)
            new_count += 1

    conn.commit()
    conn.close()
    if updated_count:
        log.info(f'同步比赛列表: {new_count} 场新比赛 · {updated_count} 场状态变更')
    else:
        log.info(f'同步比赛列表: {new_count} 场新比赛')
    return new_count


# ═══════════════════════════════════════════════════════════
# 守护进程
# ═══════════════════════════════════════════════════════════

def daemon_loop(tick_interval: int = 60):
    """守护进程: 每 N 秒执行一次 tick + 定期同步比赛列表"""
    log.info(f'竞彩采集器启动 (tick={tick_interval}s)')
    last_sync = 0

    try:
        while True:
            tick_start = time.time()

            # 每 30 分钟同步一次比赛列表
            if tick_start - last_sync > 1800:
                sync_match_list()
                last_sync = tick_start

            stats = scheduler_tick()
            elapsed = time.time() - tick_start

            if stats['odds_collected'] or stats['result_checks'] or stats['errors']:
                log.info(f'tick: {stats["odds_collected"]}采集 '
                         f'{stats["result_checks"]}赛果检查 '
                         f'{len(stats["errors"])}错误 '
                         f'({elapsed:.1f}s)')

            sleep_for = max(1, tick_interval - elapsed)
            time.sleep(sleep_for)

    except KeyboardInterrupt:
        log.info('采集器已停止')


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    init_db()

    if '--daemon' in sys.argv:
        daemon_loop()

    elif '--sync' in sys.argv:
        sync_match_list()

    else:
        # 单次 tick: 先确保有比赛数据
        conn = get_db()
        count = conn.execute("SELECT COUNT(*) FROM match_info").fetchone()[0]
        conn.close()
        if count == 0:
            print('⚠️ match_info 为空·先执行 --sync 拉取比赛列表')
            count = sync_match_list()
            if count == 0:
                print('❌ 未发现任何比赛 (API 可能无数据)')
                sys.exit(1)

        print(f'竞彩采集器 tick @ {datetime.now().strftime("%m/%d %H:%M:%S")}')
        stats = scheduler_tick()
        print(f'  赔率采集: {stats["odds_collected"]} 场')
        print(f'  赛果检查: {stats["result_checks"]} 场')
        if stats['errors']:
            print(f'  错误:')
            for e in stats['errors']:
                print(f'    - {e}')
