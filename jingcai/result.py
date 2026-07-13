# -*- coding: utf-8 -*-
"""
500.com 每日赛果管道
从 zx.500.com/jczq/kaijiang.php 批量获取当日完赛结果

用法:
  python jingcai_result.py                    # 拉取昨天+今天的赛果
  python jingcai_result.py --date 2026-07-09   # 指定日期
  python jingcai_result.py --daemon            # 守护进程·每4h拉取一次
"""
import requests, re, time, sys, logging
from datetime import datetime, timedelta
from typing import Optional, List, Tuple

from bs4 import BeautifulSoup

from jingcai.db import get_db, init_db
from jingcai.config import NO_PROXY

# ═══════════════════════════════════════════════════════════
# 配置
# ═══════════════════════════════════════════════════════════

BASE_URL = 'https://zx.500.com/jczq/kaijiang.php'
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Referer': 'https://zx.500.com/',
}
FETCH_INTERVAL_MINUTES = 240   # 守护进程: 每 4h 拉取
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 5

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%m/%d %H:%M:%S',
)
log = logging.getLogger('jingcai_result')


# ═══════════════════════════════════════════════════════════
# 页面获取
# ═══════════════════════════════════════════════════════════

def fetch_kaijiang_page(date_str: str) -> Optional[str]:
    """带重试的页面获取·编码 gb2312"""
    url = f'{BASE_URL}?d={date_str}'
    for attempt in range(MAX_RETRIES + 1):
        try:
            r = requests.get(url, headers=HEADERS, proxies=NO_PROXY, timeout=15)
            r.encoding = 'gb2312'
            return r.text
        except Exception as e:
            if attempt < MAX_RETRIES:
                backoff = min(RETRY_BACKOFF_BASE * (2 ** attempt), 60)
                log.warning(f'{date_str}: 请求失败·{backoff}s后重试({attempt+1}/{MAX_RETRIES}): {e}')
                time.sleep(backoff)
            else:
                log.error(f'{date_str}: 重试{MAX_RETRIES}次后仍失败: {e}')
                return None


# ═══════════════════════════════════════════════════════════
# HTML 解析
# ═══════════════════════════════════════════════════════════

def _safe_cell(cells: List[str], i: int, default: str = '') -> str:
    return cells[i] if i < len(cells) else default


def _parse_score(score_raw: str) -> Tuple[Optional[str], Optional[str]]:
    """
    (0:0) 2:0        → ('0:0', '2:0')
    (0:0) 1:1(点球)  → ('0:0', '1:1')
    2:0               → (None, '2:0')
    - 或 空           → (None, None)
    """
    if not score_raw or score_raw == '-':
        return None, None

    m = re.search(r'\((\d+:\d+)\)\s*(\d+:\d+)', score_raw)
    if m:
        return m.group(1), m.group(2)

    m = re.search(r'(\d+:\d+)', score_raw)
    if m:
        return None, m.group(1)

    return None, None


def _parse_kickoff_date(kickoff_str: str, page_date: str) -> str:
    """
    07-10 04:00 + 页面日期 2026-07-09 → '2026-07-10'
    处理跨年: 页面是12月·开球是01月 → 年份+1
    """
    parts = kickoff_str.split()
    if len(parts) < 1:
        return page_date
    mmdd = parts[0]

    page_year = int(page_date[:4])
    page_month = int(page_date[5:7])
    kickoff_month = int(mmdd[:2])

    year = page_year + 1 if (page_month == 12 and kickoff_month == 1) else page_year
    return f'{year}-{mmdd}'


def parse_kaijiang_page(html: str, page_date: str) -> List[dict]:
    """
    解析开奖页面·返回赛果列表。

    表结构 (class='ld_table'):
      0:赛事编号  1:赛事类型  2:比赛时间  3:主队  4:让球  5:客队
      6:比分      7:空列     8:让球SPF  9:奖金
     10:空列     11:胜平负  12:奖金
     13:空列     14:总进球  15:奖金
     16:空列     17:半全场  18:奖金
    """
    soup = BeautifulSoup(html, 'html.parser')
    data_table = soup.find('table', class_='ld_table')
    if not data_table:
        return []

    results = []
    rows = data_table.find_all('tr')
    if len(rows) < 2:
        return []

    for row in rows[1:]:
        cells = [c.get_text(strip=True) for c in row.find_all('td')]
        if len(cells) < 17:
            continue

        score_raw = _safe_cell(cells, 6)
        ht, ft = _parse_score(score_raw)

        home_score = int(ft.split(':')[0]) if ft else None
        away_score = int(ft.split(':')[1]) if ft else None

        kickoff_str = _safe_cell(cells, 2)
        kickoff_date = _parse_kickoff_date(kickoff_str, page_date)

        result = {
            'match_num':    _safe_cell(cells, 0),
            'league_raw':   _safe_cell(cells, 1),
            'kickoff_str':  kickoff_str,
            'kickoff_date': kickoff_date,
            'home_team':    _safe_cell(cells, 3),
            'handicap':     _safe_cell(cells, 4),
            'away_team':    _safe_cell(cells, 5),
            'score_raw':    score_raw,
            'ht_score':     ht,
            'ft_score':     ft,
            'home_score':   home_score,
            'away_score':   away_score,
            'hhad_result':  _safe_cell(cells, 8),
            'had_result':   _safe_cell(cells, 11),
            'ttg_result':   _safe_cell(cells, 14),
            'hafu_result':  _safe_cell(cells, 17),
            'source':       '500.com_kaijiang',
        }
        results.append(result)

    return results


# ═══════════════════════════════════════════════════════════
# 赛果写入
# ═══════════════════════════════════════════════════════════

def apply_results_to_db(results: List[dict]) -> dict:
    """
    赛果写入 match_info · 幂等 (result_collected=1 跳过)
    匹配键: match_num + kickoff_date (SUBSTR(kickoff,1,10))
    返回: {'updated': N, 'skipped': N, 'not_found': N}
    """
    conn = get_db()
    stats = {'updated': 0, 'skipped': 0, 'not_found': 0}

    for r in results:
        if r['home_score'] is None:
            continue

        row = conn.execute(
            "SELECT match_id, result_collected FROM match_info "
            "WHERE match_num=? AND SUBSTR(kickoff, 1, 10)=?",
            (r['match_num'], r['kickoff_date'])
        ).fetchone()

        if not row:
            stats['not_found'] += 1
            continue

        match_id, already_collected = row
        if already_collected:
            stats['skipped'] += 1
            continue

        conn.execute("""
            UPDATE match_info
            SET status='Finished',
                home_score=?, away_score=?,
                result_source=?, result_collected=1,
                last_result_check_unix=?
            WHERE match_id=?
        """, (r['home_score'], r['away_score'],
              r['source'], int(time.time()), match_id))
        stats['updated'] += 1
        log.info(f'{r["match_num"]} {r["home_team"]}VS{r["away_team"]} '
                 f'{r["ft_score"]} → 赛果入库')

    conn.commit()
    conn.close()
    return stats


# ═══════════════════════════════════════════════════════════
# 主入口
# ═══════════════════════════════════════════════════════════

def fetch_and_apply(date_str: str) -> dict:
    """拉取指定日期赛果并写入 DB"""
    log.info(f'拉取 {date_str} ...')
    html = fetch_kaijiang_page(date_str)
    if html is None:
        return {'updated': 0, 'skipped': 0, 'not_found': 0}

    results = parse_kaijiang_page(html, date_str)
    if not results:
        log.info(f'{date_str}: 无比赛数据')
        return {'updated': 0, 'skipped': 0, 'not_found': 0}

    log.info(f'{date_str}: 解析到 {len(results)} 场比赛')
    stats = apply_results_to_db(results)
    log.info(f'{date_str}: {stats["updated"]} 新入库 · '
             f'{stats["skipped"]} 已存在 · {stats["not_found"]} 未匹配')
    return stats


def daemon_loop():
    """守护进程·每 FETCH_INTERVAL_MINUTES 拉取一次"""
    log.info(f'赛果管道启动 (间隔={FETCH_INTERVAL_MINUTES}min)')
    while True:
        today = datetime.now().strftime('%Y-%m-%d')
        yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')

        for date_str in (yesterday, today):
            try:
                fetch_and_apply(date_str)
            except Exception as e:
                log.error(f'{date_str}: {e}')

        time.sleep(FETCH_INTERVAL_MINUTES * 60)


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    init_db()

    if '--daemon' in sys.argv:
        daemon_loop()

    elif '--date' in sys.argv:
        idx = sys.argv.index('--date')
        date_str = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else None
        if not date_str:
            print('用法: python jingcai_result.py --date 2026-07-09')
            sys.exit(1)
        stats = fetch_and_apply(date_str)
        print(f'\n{date_str}: {stats["updated"]} 新入库 · '
              f'{stats["skipped"]} 已存在 · {stats["not_found"]} 未匹配')

    else:
        # 默认: 昨天 + 今天
        today = datetime.now().strftime('%Y-%m-%d')
        yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')

        all_stats = {'updated': 0, 'skipped': 0, 'not_found': 0}
        for date_str in (yesterday, today):
            stats = fetch_and_apply(date_str)
            for k in all_stats:
                all_stats[k] += stats[k]

        print(f'\n总计: {all_stats["updated"]} 新入库 · '
              f'{all_stats["skipped"]} 已存在 · {all_stats["not_found"]} 未匹配')
