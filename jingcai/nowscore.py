# -*- coding: utf-8 -*-
"""
nowscore (捷报比分) 数据采集器

数据源:
  欧赔:   https://1x2.nowscore.com/{mid}.js     → var game=Array("...|...|...")
  三盘:   https://live.nowscore.com/odds/match/{mid}.htm → HTML table.oddstablebox
  比赛发现: https://cp.nowscore.com/buy/jingcai.aspx?typeID=105

用法:
  python -m jingcai.nowscore --match-id 2912196             # 单场采集
  python -m jingcai.nowscore --all                           # 所有已映射比赛
  python -m jingcai.nowscore --discover                      # 比赛发现(自动映射nowscore_id)
  python -m jingcai.nowscore --tick                          # 调度tick
  python -m jingcai.nowscore --match-id 2912196 --dry-run    # 仅解析不写入
"""
import os, re, sys, time, logging
from datetime import datetime
from typing import Optional, Dict, List
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from jingcai.db import get_db, init_db
from jingcai.config import (
    NS_EURO_JS, NS_ODDS_HTML, NS_DISCOVER_PAGE, NS_HEADERS,
    NS_TIMEOUT, NS_MAX_RETRIES, NS_RETRY_BACKOFF,
    NO_PROXY, get_collect_interval, ACTIVE_WINDOW_BEFORE_KO_HOURS,
)
from jingcai.bookmaker_map import normalize, init_bookmaker_map

log = logging.getLogger('jingcai.nowscore')

SOURCE_TAG = 'nowscore'


# ═══════════════════════════════════════════════════════════
# 比赛发现
# ═══════════════════════════════════════════════════════════

def discover_nowscore_ids(conn) -> int:
    """
    从 cp.nowscore.com 竞彩页面提取比赛列表，按 match_num + 球队名双重匹配更新 nowscore_id。

    MatchTable 每行结构:
      cells[0]=match_num [1]=联赛 [2]=开球时间 [3]=截止时间
      cells[4]=主队 [5]=空 [6]=分隔符 [7]=客队
      链接: /Handle/Panlu.aspx?id={nowscore_id}
    """
    try:
        r = requests.get(NS_DISCOVER_PAGE, headers=NS_HEADERS, proxies=NO_PROXY, timeout=NS_TIMEOUT)
    except Exception as e:
        log.error(f'比赛发现页面获取失败: {e}')
        return 0

    soup = BeautifulSoup(r.text, 'html.parser')
    mt = soup.find('table', id='MatchTable')
    if not mt:
        log.warning('未找到 MatchTable')
        return 0

    mapped = 0
    for tr in mt.find_all('tr'):
        cells = tr.find_all('td')
        if len(cells) < 8:
            continue

        texts = [c.get_text(strip=True) for c in cells]

        # 判断是否为比赛行: cells[0] 是 3 位数字
        if not (texts[0].isdigit() and len(texts[0]) == 3 and 100 <= int(texts[0]) <= 999):
            continue

        match_num = texts[0]
        home = texts[4]
        away = texts[7]

        # 提取 nowscore_id (从 Panlu 链接)
        ns_id = None
        for a in tr.find_all('a'):
            href = a.get('href', '')
            m = re.search(r'Panlu\.aspx\?id=(\d+)', href)
            if m:
                ns_id = int(m.group(1))
                break

        if not ns_id or not home or not away:
            continue

        # 双重匹配: match_num + 球队名 (任一方向)
        matched += _upsert_nowscore_id(conn, match_num, ns_id, home, away)

    conn.commit()
    log.info(f'nowscore发现: {mapped} 场映射')
    return mapped


def _upsert_nowscore_id(conn, match_num: str, ns_id: int, home: str, away: str) -> int:
    """
    将 nowscore_id 写入匹配的 match_info 行。
    匹配条件: match_num 相同 + 主客队名至少一个方向匹配(主-主 或 主-客 或 客-主)。

    nowscore 和竞彩可能使用不同的中文译名(如 尤尔加登 vs 佐加顿斯),
    因此只做子串包含匹配。
    """
    weekday_map = {0: '周一', 1: '周二', 2: '周三', 3: '周四',
                   4: '周五', 5: '周六', 6: '周日'}

    for wd in weekday_map.values():
        full_num = wd + match_num
        rows = conn.execute(
            "SELECT match_id, home_team, away_team FROM match_info WHERE match_num=? AND (nowscore_id IS NULL OR nowscore_id=0)",
            (full_num,)
        ).fetchall()

        for (mid, db_home, db_away) in rows:
            # 球队名子串匹配 (处理译名差异)
            h_match = home in db_home or db_home in home
            a_match = away in db_away or db_away in away
            # 交叉匹配 (主客可能互换)
            hx_match = home in db_away or db_away in home
            ax_match = away in db_home or db_home in away

            if (h_match and a_match) or (hx_match and ax_match):
                conn.execute(
                    "UPDATE match_info SET nowscore_id=? WHERE match_id=?",
                    (ns_id, mid)
                )
                log.info(f'{full_num} {db_home}VS{db_away} → nowscore_id={ns_id}')
                return 1

    return 0


# ═══════════════════════════════════════════════════════════
# 欧赔采集 (nowscore JS)
# ═══════════════════════════════════════════════════════════

def fetch_euro_js(ns_id: int) -> Optional[str]:
    """获取 nowscore 欧赔 JS 文件内容"""
    url = NS_EURO_JS.format(mid=ns_id)
    for attempt in range(NS_MAX_RETRIES):
        try:
            r = requests.get(url, headers=NS_HEADERS, proxies=NO_PROXY, timeout=NS_TIMEOUT)
            if r.status_code == 200 and len(r.text) > 1000:
                return r.text
            log.warning(f'{ns_id}: 欧赔JS HTTP {r.status_code} len={len(r.text)}')
        except Exception as e:
            log.warning(f'{ns_id}: 欧赔JS 第{attempt+1}次失败: {e}')
        if attempt < NS_MAX_RETRIES - 1:
            time.sleep(NS_RETRY_BACKOFF[attempt])
    return None


def parse_euro_js(text: str) -> List[dict]:
    """
    解析 var game=Array("...") → 公司赔率列表。

    字段 (| 分隔):
      0=序号 1=时间戳ID 2=英文名
      3-5=初赔(胜平负) 6-8=初概率(%) 9=初返还率
      10-12=即赔(胜平负) 13-15=即概率(%) 16=即返还率
      17-19=凯利指数 20=更新时间 21=中文缩写 22=交易所标记
    """
    m = re.search(r'var game=Array\((.*?)\);', text, re.DOTALL)
    if not m:
        log.warning('未找到 var game=Array(...)')
        return []

    # 提取所有引号内的字符串
    items = re.findall(r'"([^"]*)"', m.group(1))
    results = []

    for item in items:
        parts = item.split('|')
        if len(parts) < 20:
            continue

        try:
            r = {
                'en_name': parts[2].strip(),
                'cn_abbr': parts[21].strip() if len(parts) > 21 else '',
                'init_win':  _safe_f(parts[3]),
                'init_draw': _safe_f(parts[4]),
                'init_lose': _safe_f(parts[5]),
                'curr_win':  _safe_f(parts[10]),
                'curr_draw': _safe_f(parts[11]),
                'curr_lose': _safe_f(parts[12]),
                'kelly_win':  _safe_f(parts[17]) if len(parts) > 17 else 0.0,
                'kelly_draw': _safe_f(parts[18]) if len(parts) > 18 else 0.0,
                'kelly_lose': _safe_f(parts[19]) if len(parts) > 19 else 0.0,
            }
            # 过滤无效行
            if r['curr_win'] <= 1.0 and r['curr_draw'] <= 1.0:
                continue
            results.append(r)
        except (ValueError, IndexError):
            continue

    return results


def save_euro_to_db(conn, jc_match_id: int, results: List[dict]) -> int:
    """入库欧赔快照 → euro_odds。返回入库行数。"""
    now = datetime.now().isoformat()
    count = 0
    for r in results:
        std_name = normalize(conn, r['en_name'], r['cn_abbr'])
        conn.execute("""
            INSERT INTO euro_odds
            (match_id, bookmaker, init_win, init_draw, init_lose,
             curr_win, curr_draw, curr_lose,
             kelly_win, kelly_draw, kelly_lose, captured_at, source)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            jc_match_id, std_name,
            r['init_win'], r['init_draw'], r['init_lose'],
            r['curr_win'], r['curr_draw'], r['curr_lose'],
            r['kelly_win'], r['kelly_draw'], r['kelly_lose'],
            now, SOURCE_TAG,
        ))
        count += 1
    conn.commit()
    return count


# ═══════════════════════════════════════════════════════════
# 三盘采集 (nowscore HTML)
# ═══════════════════════════════════════════════════════════

def fetch_odds_html(ns_id: int) -> Optional[str]:
    """获取 nowscore 三盘 HTML 页面"""
    url = NS_ODDS_HTML.format(mid=ns_id)
    for attempt in range(NS_MAX_RETRIES):
        try:
            r = requests.get(url, headers=NS_HEADERS, proxies=NO_PROXY, timeout=NS_TIMEOUT)
            r.encoding = 'utf-8'
            if r.status_code == 200 and len(r.text) > 5000:
                return r.text
        except Exception as e:
            log.warning(f'{ns_id}: 三盘HTML 第{attempt+1}次失败: {e}')
        if attempt < NS_MAX_RETRIES - 1:
            time.sleep(NS_RETRY_BACKOFF[attempt])
    return None


def parse_odds_html(html: str) -> Dict[str, List[dict]]:
    """
    解析三盘 HTML → {asian: [...], totals: [...]}。

    表结构 (colspan=3):
      col 1-3:   让球初指 (主水, 盘口, 客水)
      col 4-6:   让球即时 (主水, 盘口, 客水)
      col 13-15: 进球数初指 (大球水, 盘口, 小球水)
      col 16-18: 进球数即时 (大球水, 盘口, 小球水)
    """
    soup = BeautifulSoup(html, 'html.parser')
    table = soup.find('table', class_='oddstablebox')
    if not table:
        log.warning('未找到 oddstablebox 表格')
        return {'asian': [], 'totals': []}

    asian_list = []
    totals_list = []

    for tr in table.find_all('tr')[1:]:  # 跳过表头
        cells = tr.find_all('td')
        if len(cells) < 19:
            continue

        # 提取公司名
        name_el = cells[0].find('span', class_='cpy')
        cn_name = name_el.get_text(strip=True) if name_el else cells[0].get_text(strip=True)
        if not cn_name or cn_name in ('最大值', '最小值'):
            # 最大值/最小值行: 跳过(或存为summary)
            continue

        texts = [c.get_text(strip=True) for c in cells]

        # ── 亚盘 (让球) ──
        # 有些公司不提供亚盘数据(如立*、10*), 对应列为空
        if texts[1] and texts[2] and texts[3]:
            asian_list.append({
                'cn_name': cn_name,
                'init_home_water': texts[1],
                'init_line': texts[2],
                'init_away_water': texts[3],
                'curr_home_water': texts[4],
                'curr_line': texts[5],
                'curr_away_water': texts[6],
            })

        # ── 大小球 (进球数) ──
        if texts[13] and texts[14] and texts[15]:
            totals_list.append({
                'cn_name': cn_name,
                'init_over': texts[13],
                'init_line': texts[14],
                'init_under': texts[15],
                'curr_over': texts[16],
                'curr_line': texts[17],
                'curr_under': texts[18],
            })

    return {'asian': asian_list, 'totals': totals_list}


def save_asian_to_db(conn, jc_match_id: int, companies: List[dict]) -> int:
    """入库亚盘 → asian_odds"""
    now = datetime.now().isoformat()
    count = 0
    for c in companies:
        std_name = normalize(conn, '', c['cn_name'])
        conn.execute("""
            INSERT INTO asian_odds
            (match_id, bookmaker, init_line, init_home_water, init_away_water,
             curr_line, curr_home_water, curr_away_water, captured_at, source)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            jc_match_id, std_name,
            c['init_line'], _safe_f(c['init_home_water']), _safe_f(c['init_away_water']),
            c['curr_line'], _safe_f(c['curr_home_water']), _safe_f(c['curr_away_water']),
            now, SOURCE_TAG,
        ))
        count += 1
    conn.commit()
    return count


def save_totals_to_db(conn, jc_match_id: int, companies: List[dict]) -> int:
    """入库大小球 → totals_odds"""
    now = datetime.now().isoformat()
    count = 0
    for c in companies:
        std_name = normalize(conn, '', c['cn_name'])
        conn.execute("""
            INSERT INTO totals_odds
            (match_id, bookmaker, init_line, init_over, init_under,
             curr_line, curr_over, curr_under, captured_at, source)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            jc_match_id, std_name,
            c['init_line'], _safe_f(c['init_over']), _safe_f(c['init_under']),
            c['curr_line'], _safe_f(c['curr_over']), _safe_f(c['curr_under']),
            now, SOURCE_TAG,
        ))
        count += 1
    conn.commit()
    return count


# ═══════════════════════════════════════════════════════════
# 单场采集
# ═══════════════════════════════════════════════════════════

def collect_match(conn, jc_match_id: int, ns_id: int, dry_run: bool = False) -> dict:
    """
    采集单场比赛的欧赔+三盘数据。
    返回 {'euro': N, 'asian': N, 'totals': N, 'errors': [...]}
    """
    result = {'euro': 0, 'asian': 0, 'totals': 0, 'errors': []}

    # ── 欧赔 ──
    js_text = fetch_euro_js(ns_id)
    if js_text:
        euro_data = parse_euro_js(js_text)
        if euro_data:
            if dry_run:
                result['euro'] = len(euro_data)
                log.info(f'{jc_match_id}: 欧赔 {len(euro_data)}家 (dry-run)')
            else:
                result['euro'] = save_euro_to_db(conn, jc_match_id, euro_data)
                log.info(f'{jc_match_id}: 欧赔 {result["euro"]}家入库')
        else:
            result['errors'].append('欧赔解析为空')
    else:
        result['errors'].append('欧赔JS获取失败')

    # ── 三盘 ──
    html = fetch_odds_html(ns_id)
    if html:
        odds_data = parse_odds_html(html)
        if odds_data['asian']:
            if dry_run:
                result['asian'] = len(odds_data['asian'])
            else:
                result['asian'] = save_asian_to_db(conn, jc_match_id, odds_data['asian'])
            log.info(f'{jc_match_id}: 亚盘 {result["asian"]}行')
        else:
            result['errors'].append('亚盘解析为空')

        if odds_data['totals']:
            if dry_run:
                result['totals'] = len(odds_data['totals'])
            else:
                result['totals'] = save_totals_to_db(conn, jc_match_id, odds_data['totals'])
            log.info(f'{jc_match_id}: 大小球 {result["totals"]}行')
        else:
            result['errors'].append('大小球解析为空')
    else:
        result['errors'].append('三盘HTML获取失败')

    # 更新采集时间
    if not dry_run:
        conn.execute(
            "UPDATE match_info SET last_xls_collect_unix=? WHERE match_id=?",
            (int(time.time()), jc_match_id)
        )
        conn.commit()

    return result


# ═══════════════════════════════════════════════════════════
# 调度 tick
# ═══════════════════════════════════════════════════════════

def scheduler_tick(conn, dry_run: bool = False) -> dict:
    """
    单次调度: 先自动发现新比赛映射, 再遍历窗口内按变频采集。
    """
    # 自动发现新比赛 (内部幂等, 已有映射的不重复)
    discover_nowscore_ids(conn)

    now = time.time()
    window_end = int(now) + ACTIVE_WINDOW_BEFORE_KO_HOURS * 3600
    rows = conn.execute("""
        SELECT match_id, nowscore_id, home_team, away_team,
               kickoff_unix, last_xls_collect_unix
        FROM match_info
        WHERE status = 'Selling'
          AND nowscore_id IS NOT NULL AND nowscore_id > 0
          AND kickoff_unix BETWEEN ? AND ?
        ORDER BY kickoff_unix ASC
    """, (int(now), window_end)).fetchall()

    stats = {'collected': 0, 'skipped': 0, 'errors': []}
    for match_id, ns_id, home, away, ko, last in rows:
        secs_to_ko = ko - now
        interval_min = get_collect_interval(secs_to_ko)
        if interval_min is None:
            continue
        last = last or 0
        if now < last + interval_min * 60:
            stats['skipped'] += 1
            continue

        try:
            res = collect_match(conn, match_id, ns_id, dry_run=dry_run)
            if res['errors']:
                stats['errors'].append(f'{home}VS{away}: {', '.join(res['errors'])}')
            else:
                stats['collected'] += 1
        except Exception as e:
            stats['errors'].append(f'{home}VS{away}: {e}')

    return stats


# ═══════════════════════════════════════════════════════════
# 辅助
# ═══════════════════════════════════════════════════════════

def _safe_f(v) -> float:
    """安全浮点转换"""
    if v is None or str(v).strip() in ('', '-', 'None'):
        return 0.0
    try:
        return float(str(v).strip().replace('%', ''))
    except (ValueError, TypeError):
        return 0.0


def _print_result(label: str, count: int, dry: bool):
    tag = '(dry-run)' if dry else '入库'
    print(f'  {label}: {count}条 {tag}')


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(message)s',
        datefmt='%m/%d %H:%M:%S',
    )

    init_db()
    conn = get_db()
    init_bookmaker_map(conn)

    dry_run = '--dry-run' in sys.argv

    if '--discover' in sys.argv:
        n = discover_nowscore_ids(conn)
        print(f'发现并映射 {n} 场 nowscore_id')
        # 显示当前映射
        rows = conn.execute(
            "SELECT match_num, home_team, away_team, nowscore_id FROM match_info WHERE nowscore_id IS NOT NULL"
        ).fetchall()
        for r in rows:
            print(f'  {r[0]} {r[1]}VS{r[2]} → ns_id={r[3]}')

    elif '--tick' in sys.argv:
        stats = scheduler_tick(conn, dry_run=dry_run)
        print(f'nowscore tick: {stats["collected"]}采集 {stats["skipped"]}未到期 '
              f'{len(stats["errors"])}错误')
        for e in stats['errors']:
            print(f'  - {e}')

    elif '--match-id' in sys.argv:
        ns_id = int(sys.argv[sys.argv.index('--match-id') + 1])
        # 查找 jingcai match_id
        jc_row = conn.execute(
            "SELECT match_id, home_team, away_team FROM match_info WHERE nowscore_id=?",
            (ns_id,)
        ).fetchone()

        if not jc_row:
            print(f'⚠️ nowscore_id={ns_id} 未映射到 match_info，先运行 --discover')
            conn.close()
            sys.exit(1)

        print(f'{jc_row[1]}VS{jc_row[2]} (nowscore={ns_id} jingcai={jc_row[0]})')
        if dry_run:
            print('(dry-run 模式，仅解析不写入)')

        res = collect_match(conn, jc_row[0], ns_id, dry_run=dry_run)
        _print_result('欧赔', res['euro'], dry_run)
        _print_result('亚盘', res['asian'], dry_run)
        _print_result('大小球', res['totals'], dry_run)
        if res['errors']:
            print(f'  错误: {', '.join(res['errors'])}')

    elif '--all' in sys.argv:
        rows = conn.execute("""
            SELECT match_id, nowscore_id, home_team, away_team
            FROM match_info
            WHERE status='Selling' AND nowscore_id IS NOT NULL AND nowscore_id > 0
            ORDER BY kickoff
        """).fetchall()

        if not rows:
            print('无已映射的 Selling 比赛')
        else:
            for r in rows:
                print(f'{r[2]}VS{r[3]} (ns={r[1]})')
                res = collect_match(conn, r[0], r[1], dry_run=dry_run)
                _print_result('  欧赔', res['euro'], dry_run)
                _print_result('  亚盘', res['asian'], dry_run)
                _print_result('  大小球', res['totals'], dry_run)

    else:
        rows = conn.execute(
            "SELECT match_num, home_team, away_team, nowscore_id, kickoff FROM match_info WHERE nowscore_id IS NOT NULL ORDER BY kickoff"
        ).fetchall()
        print(f'已映射 nowscore 比赛: {len(rows)} 场')
        for r in rows:
            print(f'  {r[0]} {r[1]}VS{r[2]} ns_id={r[3]} ko={r[4]}')
        if not rows:
            print('  无。运行 --discover 自动发现')
        print('\n用法:')
        print('  python -m jingcai.nowscore --discover')
        print('  python -m jingcai.nowscore --match-id <nowscore_id> [--dry-run]')
        print('  python -m jingcai.nowscore --all [--dry-run]')
        print('  python -m jingcai.nowscore --tick')

    conn.close()
