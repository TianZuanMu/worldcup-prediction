# -*- coding: utf-8 -*-
"""
500.com 欧赔 XLS 采集器
POST 表单 → europe_xls.php · 零 Playwright · 直接入库

用法:
  python -m jingcai.xls --match-id 1359166         # 单场下载+解析
  python -m jingcai.xls --all                        # 批量所有已映射比赛
  python -m jingcai.xls --match-id 1359166 --parse-only  # 仅解析已有XLS
"""
import os, time, logging, sys, tempfile
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict

import requests
from bs4 import BeautifulSoup
import xlrd

from jingcai.db import get_db, init_db
from jingcai.config import (
    NO_PROXY, XLS_PAGE_URLS, XLS_DOWNLOAD_SELECTOR, EDGE_PATHS,
    XLS_OLE_MAGIC, XLS_MIN_BYTES, XLS_DOWNLOAD_TIMEOUT,
    get_collect_interval, ACTIVE_WINDOW_BEFORE_KO_HOURS, MARKET_POST_HEADERS,
)
from jingcai import xls_parse

log = logging.getLogger('jingcai.xls')

XLS_DIR = Path(__file__).parent / 'data' / 'xls'
XLS_DIR.mkdir(parents=True, exist_ok=True)

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
    'Referer': 'https://odds.500.com/',
    'Content-Type': 'application/x-www-form-urlencoded',
}

FORM_URL = 'https://odds.500.com/fenxi/europe_xls.php'
PAGE_URL = 'https://odds.500.com/fenxi/ouzhi-{mid}.shtml'
CACHE_HOURS = 6


# ═══════════════════════════════════════════════════════════
# 下载
# ═══════════════════════════════════════════════════════════

def download_euro_xls(xls_match_id: str, force: bool = False) -> Optional[str]:
    """
    下载欧赔 XLS · 缓存 6h 内不重复下载 (force=True 强制新下)。
    返回文件路径或 None。
    """
    cache_path = XLS_DIR / f'{xls_match_id}_euro.xls'
    if not force and _is_cache_fresh(cache_path):
        return str(cache_path)

    # 1. GET 页面 → 提取 form 动态字段
    page_url = PAGE_URL.format(mid=xls_match_id)
    try:
        r = requests.get(page_url, headers=HEADERS, proxies=NO_PROXY, timeout=15)
        r.encoding = 'gb2312'
    except Exception as e:
        log.error(f'{xls_match_id}: 页面获取失败: {e}')
        return None

    soup = BeautifulSoup(r.text, 'html.parser')
    table_btm = soup.find(id='table_btm')

    # 2. 构造 POST 数据
    data = {
        'fixtureid': str(xls_match_id),
        'excelst': '1', 'style': '0', 'ctype': '1',
        'dcid': '', 'scid': '', 'r': '1',
    }
    if table_btm:
        for el in table_btm.find_all(id=True):
            val = el.get_text(strip=True)
            if val:
                data[el['id']] = val

    # 3. POST 下载 XLS
    try:
        r = requests.post(FORM_URL, data=data, headers=HEADERS, proxies=NO_PROXY, timeout=15)
    except Exception as e:
        log.error(f'{xls_match_id}: 下载失败: {e}')
        return None

    content = r.content
    if len(content) < 1000 or content[:4] != b'\xd0\xcf\x11\xe0':
        log.error(f'{xls_match_id}: 非有效XLS ({len(content)} bytes)')
        return None

    # 4. 保存
    with open(cache_path, 'wb') as f:
        f.write(content)
    log.info(f'{xls_match_id}: XLS下载 {len(content)} bytes')
    return str(cache_path)


def _is_cache_fresh(file_path: Path) -> bool:
    if not file_path.exists():
        return False
    age_hours = (time.time() - file_path.stat().st_mtime) / 3600
    return age_hours < CACHE_HOURS


# ═══════════════════════════════════════════════════════════
# 解析
# ═══════════════════════════════════════════════════════════

def parse_euro_xls(file_path: str) -> List[dict]:
    """
    解析欧赔 XLS → 各公司赔率列表 (即时 + 初盘 + 凯利)。

    优先用"左右结构"sheet: 一行一公司·列布局固定:
      0公司 | 1-3即时胜/平/负 | 4-7即时胜率/和率/负率/返还率 | 8-10即时凯利
      | 11-13初盘胜/平/负 | 14-17初盘率 | 18-20初盘凯利
    回退"上下结构"sheet: 每公司2行(名行=初盘·下一空名行=即时).
    """
    wb = xlrd.open_workbook(file_path)
    sheet_names = wb.sheet_names()
    lr_sheet = next((s for s in sheet_names if '左右' in s), None)

    if lr_sheet:
        ws = wb.sheet_by_name(lr_sheet)
        results = []
        for r in range(2, ws.nrows):
            bm = str(ws.cell_value(r, 0)).strip()
            if not bm or bm in ('最高值', '最低值', '平均值', '离散值', ''):
                continue
            result = {
                'bookmaker': bm,
                'curr_win': _safe_float(ws, r, 1),
                'curr_draw': _safe_float(ws, r, 2),
                'curr_lose': _safe_float(ws, r, 3),
                'kelly_win': _safe_float(ws, r, 8),
                'kelly_draw': _safe_float(ws, r, 9),
                'kelly_lose': _safe_float(ws, r, 10),
                'init_win': _safe_float(ws, r, 11),
                'init_draw': _safe_float(ws, r, 12),
                'init_lose': _safe_float(ws, r, 13),
            }
            if result['curr_win'] <= 1.0 and result['curr_draw'] <= 1.0:
                continue
            results.append(result)
        return results

    # 回退: "上下结构"sheet — 每公司2行(名行=初盘·下一空名行=即时)
    ws = wb.sheet_by_name(next((s for s in sheet_names if '上下' in s), sheet_names[0]))
    col_map = _find_columns(ws)

    results = []
    for r in range(2, ws.nrows):
        bookmaker = str(ws.cell_value(r, 0)).strip()
        if not bookmaker or bookmaker in ('最高值', '最低值', '平均值', '离散值', ''):
            continue

        result = {'bookmaker': bookmaker}
        for key, ci in col_map.items():
            result[key] = _safe_float(ws, r, ci)

        if result.get('curr_win', 0) <= 1.0 and result.get('curr_draw', 0) <= 1.0:
            continue

        results.append(result)

    # 如果当前 sheet 无初盘列, 从左右结构 sheet 补
    if not any(r.get('init_win') for r in results):
        lr_sheet2 = next((s for s in sheet_names if '左右' in s), None)
        if lr_sheet2:
            ws2 = wb.sheet_by_name(lr_sheet2)
            col_map2 = _find_columns(ws2)
            for i, res in enumerate(results):
                r2 = i + 2
                if r2 < ws2.nrows:
                    for key, ci in col_map2.items():
                        if 'init' in key:
                            res[key] = _safe_float(ws2, r2, ci)

    return results


def _find_columns(ws) -> dict:
    """从表头(R1)定位各列索引·兜底硬编码"""
    headers = [str(ws.cell_value(1, c)).strip() for c in range(ws.ncols)]

    # (关键词, fallback列索引)
    mapping = [
        ('curr_win',   ['胜', ' 胜 '], 1),
        ('curr_draw',  ['平', ' 平 '], 2),
        ('curr_lose',  ['负', ' 负 '], 3),
        ('init_win',   ['初盘', '胜'], 11),
        ('init_draw',  ['初盘', '平'], 12),
        ('init_lose',  ['初盘', '负'], 13),
        ('kelly_win',  ['凯利', '胜'], 8),
        ('kelly_draw', ['凯利', '平'], 9),
        ('kelly_lose', ['凯利', '负'], 10),
    ]

    result = {}
    for key, keywords, fallback in mapping:
        found = None
        for ci, h in enumerate(headers):
            if all(kw in h for kw in keywords):
                found = ci
                break
        result[key] = found if found is not None else fallback
    return result


def _safe_float(ws, row: int, col: int) -> float:
    if col >= ws.ncols or row >= ws.nrows:
        return 0.0
    try:
        return float(ws.cell_value(row, col))
    except (ValueError, TypeError, IndexError):
        return 0.0


# ═══════════════════════════════════════════════════════════
# 入库
# ═══════════════════════════════════════════════════════════

def init_euro_odds_table(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS euro_odds (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id    INTEGER NOT NULL,
            bookmaker   TEXT NOT NULL,
            init_win    REAL, init_draw REAL, init_lose REAL,
            curr_win    REAL, curr_draw REAL, curr_lose REAL,
            kelly_win   REAL, kelly_draw REAL, kelly_lose REAL,
            captured_at TEXT NOT NULL,
            FOREIGN KEY (match_id) REFERENCES match_info(match_id)
        );
        CREATE INDEX IF NOT EXISTS idx_euro_match
            ON euro_odds(match_id, bookmaker);
    """)
    conn.commit()


def save_to_db(conn, jingcai_match_id: int, results: List[dict]) -> int:
    """幂等入库: 同一天内已存在则跳过"""
    today = datetime.now().strftime('%Y-%m-%d')
    existing = conn.execute(
        "SELECT COUNT(*) FROM euro_odds WHERE match_id=? AND captured_at LIKE ?",
        (jingcai_match_id, f'{today}%')
    ).fetchone()[0]
    if existing > 0:
        return 0

    now = datetime.now().isoformat()
    count = 0
    for r in results:
        conn.execute("""
            INSERT INTO euro_odds
            (match_id, bookmaker, init_win, init_draw, init_lose,
             curr_win, curr_draw, curr_lose,
             kelly_win, kelly_draw, kelly_lose, captured_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            jingcai_match_id,
            r.get('bookmaker', ''),
            r.get('init_win'), r.get('init_draw'), r.get('init_lose'),
            r.get('curr_win'), r.get('curr_draw'), r.get('curr_lose'),
            r.get('kelly_win'), r.get('kelly_draw'), r.get('kelly_lose'),
            now,
        ))
        count += 1
    conn.commit()
    return count


# ═══════════════════════════════════════════════════════════
# 亚盘/大小球/让球 — Playwright 浏览器点击下载
# ═══════════════════════════════════════════════════════════

def _find_edge() -> str:
    for p in EDGE_PATHS:
        if os.path.exists(p):
            return p
    raise FileNotFoundError('未找到本机 Edge 浏览器 (Playwright 下载依赖)')


def _valid_xls(path) -> bool:
    p = Path(path)
    if not p.exists() or p.stat().st_size < XLS_MIN_BYTES:
        return False
    with open(p, 'rb') as f:
        return f.read(4) == XLS_OLE_MAGIC


def download_markets_playwright(xls_match_id: str, markets: list,
                                force: bool = False) -> dict:
    """
    Playwright + 本机 Edge·一次会话下载多种盘 (asian/totals/handicap)。
    GET 分析页 → 点击 a.tb_xiazai_btn.downpl → 浏览器下载 .xls → 验证保存。
    返回 {market: (path|None, source)}·source ∈ {'cache','download','failed'}。
    """
    result = {}
    to_fetch = []
    for mk in markets:
        cache = XLS_DIR / f'{xls_match_id}_{mk}.xls'
        if not force and _is_cache_fresh(cache):
            result[mk] = (str(cache), 'cache')
        else:
            to_fetch.append(mk)
    if not to_fetch:
        return result

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log.error('Playwright 未安装: pip install playwright')
        for mk in to_fetch:
            result[mk] = (None, 'failed')
        return result

    timeout_ms = XLS_DOWNLOAD_TIMEOUT * 1000
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=_find_edge(), headless=True)
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()
            for mk in to_fetch:
                url = XLS_PAGE_URLS[mk].format(mid=xls_match_id)
                cache = XLS_DIR / f'{xls_match_id}_{mk}.xls'
                try:
                    page.goto(url, timeout=timeout_ms, wait_until='domcontentloaded')
                    page.wait_for_selector(XLS_DOWNLOAD_SELECTOR, timeout=10000)
                    with page.expect_download(timeout=timeout_ms) as di:
                        page.click(XLS_DOWNLOAD_SELECTOR)
                    di.value.save_as(str(cache))
                    if _valid_xls(cache):
                        result[mk] = (str(cache), 'download')
                        log.info(f'{xls_match_id} {mk}: {cache.stat().st_size} bytes')
                    else:
                        result[mk] = (None, 'failed')
                        log.warning(f'{xls_match_id} {mk}: 下载文件非有效 XLS')
                except Exception as e:
                    result[mk] = (None, 'failed')
                    log.warning(f'{xls_match_id} {mk}: Playwright {type(e).__name__}: {e}')
            browser.close()
    except Exception as e:
        log.error(f'{xls_match_id}: Playwright 会话失败 {e}')
        for mk in to_fetch:
            result.setdefault(mk, (None, 'failed'))
    return result


def parse_direct_xls(file_path: str, market: str) -> list:
    """打开 .xls → 分派解析器 → 返回 companies 列表。"""
    wb = xlrd.open_workbook(file_path)
    if market == 'handicap':
        names = wb.sheet_names()
        sn = next((s for s in names if '左右' in s), names[0])
        return xls_parse.parse_handicap_index(wb.sheet_by_name(sn)).get('companies', [])
    ws = wb.sheet_by_index(0)
    if market == 'asian':
        return xls_parse.parse_asian_handicap(ws).get('companies', [])
    elif market == 'totals':
        return xls_parse.parse_totals(ws).get('companies', [])
    return []


def init_direct_tables(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS asian_odds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL, bookmaker TEXT NOT NULL,
            init_line TEXT, init_home_water REAL, init_away_water REAL,
            curr_line TEXT, curr_home_water REAL, curr_away_water REAL,
            captured_at TEXT NOT NULL,
            FOREIGN KEY (match_id) REFERENCES match_info(match_id)
        );
        CREATE TABLE IF NOT EXISTS totals_odds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL, bookmaker TEXT NOT NULL,
            init_line TEXT, init_over REAL, init_under REAL,
            curr_line TEXT, curr_over REAL, curr_under REAL,
            captured_at TEXT NOT NULL,
            FOREIGN KEY (match_id) REFERENCES match_info(match_id)
        );
        CREATE TABLE IF NOT EXISTS handicap_odds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL, bookmaker TEXT NOT NULL, line TEXT,
            init_win REAL, init_draw REAL, init_lose REAL,
            curr_win REAL, curr_draw REAL, curr_lose REAL,
            captured_at TEXT NOT NULL,
            FOREIGN KEY (match_id) REFERENCES match_info(match_id)
        );
    """)
    conn.commit()


def save_direct_to_db(conn, market: str, match_id: int, companies: list) -> int:
    """逐公司入库快照。返回入库行数。"""
    table = {'asian': 'asian_odds', 'totals': 'totals_odds',
             'handicap': 'handicap_odds'}[market]
    now = datetime.now().isoformat()
    count = 0
    for c in companies:
        bm = xls_parse.unmask_bookmaker(c['name'])
        if market == 'asian':
            conn.execute("""INSERT INTO asian_odds
                (match_id, bookmaker, init_line, init_home_water, init_away_water,
                 curr_line, curr_home_water, curr_away_water, captured_at)
                VALUES (?,?,?,?,?,?,?,?,?)""", (
                match_id, bm,
                c.get('init_line', ''), _safe_float_str(c.get('init_water_home')),
                _safe_float_str(c.get('init_water_away')),
                c.get('instant_line', ''), _safe_float_str(c.get('instant_water_home')),
                _safe_float_str(c.get('instant_water_away')), now))
        elif market == 'totals':
            conn.execute("""INSERT INTO totals_odds
                (match_id, bookmaker, init_line, init_over, init_under,
                 curr_line, curr_over, curr_under, captured_at)
                VALUES (?,?,?,?,?,?,?,?,?)""", (
                match_id, bm,
                c.get('init_line', ''), _safe_float_str(c.get('init_over')),
                _safe_float_str(c.get('init_under')),
                c.get('instant_line', ''), _safe_float_str(c.get('instant_over')),
                _safe_float_str(c.get('instant_under')), now))
        else:  # handicap
            conn.execute("""INSERT INTO handicap_odds
                (match_id, bookmaker, line, init_win, init_draw, init_lose,
                 curr_win, curr_draw, curr_lose, captured_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)""", (
                match_id, bm, c.get('line', ''),
                _safe_float_str(c.get('init_win_odds')), _safe_float_str(c.get('init_draw_odds')),
                _safe_float_str(c.get('init_lose_odds')),
                _safe_float_str(c.get('win_odds')), _safe_float_str(c.get('draw_odds')),
                _safe_float_str(c.get('lose_odds')), now))
        count += 1
    conn.commit()
    return count


def _safe_float_str(v) -> float:
    if v is None or str(v).strip() in ('', '-'):
        return None
    try:
        return float(str(v).strip())
    except (ValueError, TypeError):
        return None


def collect_markets(conn, match_id: int, xls_match_id: str,
                    markets: list, force: bool = False) -> dict:
    """三盘下载+入库: Playwright 点击下载 → 解析 → 入库。
    返回 {market: {source, parsed, saved}}。"""
    out = {}
    downloaded = download_markets_playwright(xls_match_id, markets, force=force)
    for mk in markets:
        path, source = downloaded.get(mk, (None, 'failed'))
        if not path:
            out[mk] = {'source': source, 'parsed': 0, 'saved': 0}
            continue
        companies = parse_direct_xls(path, mk)
        saved = save_direct_to_db(conn, mk, match_id, companies)
        out[mk] = {'source': source, 'parsed': len(companies), 'saved': saved}
    return out


def xls_scheduler_tick(conn) -> dict:
    """
    单次调度: 遍历窗口内在售比赛·按 get_collect_interval 判是否到期·
    到期则强制新下欧赔+三盘 + 入库快照。
    """
    now = time.time()
    window_end = int(now) + ACTIVE_WINDOW_BEFORE_KO_HOURS * 3600
    rows = conn.execute("""
        SELECT match_id, xls_match_id, home_team, away_team,
               kickoff_unix, last_xls_collect_unix
        FROM match_info
        WHERE status = 'Selling'
          AND xls_match_id IS NOT NULL AND xls_match_id != ''
          AND kickoff_unix BETWEEN ? AND ?
        ORDER BY kickoff_unix ASC
    """, (int(now), window_end)).fetchall()

    stats = {'downloaded': 0, 'skipped': 0, 'errors': []}
    for match_id, xls_id, home, away, ko, last in rows:
        secs_to_ko = ko - now
        interval_min = get_collect_interval(secs_to_ko)
        if interval_min is None:
            continue
        last = last or 0
        if now < last + interval_min * 60:
            stats['skipped'] += 1
            continue

        try:
            p = download_euro_xls(xls_id, force=True)
            if p:
                save_to_db(conn, match_id, parse_euro_xls(p))
            collect_markets(conn, match_id, xls_id,
                           ['asian', 'totals', 'handicap'], force=True)
            conn.execute(
                "UPDATE match_info SET last_xls_collect_unix=? WHERE match_id=?",
                (int(now), match_id))
            conn.commit()
            stats['downloaded'] += 1
        except Exception as e:
            stats['errors'].append(f'{home}VS{away}: {e}')
    return stats


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    init_db()
    conn = get_db()
    init_euro_odds_table(conn)
    init_direct_tables(conn)

    MARKETS_ALL = ['euro', 'asian', 'totals', 'handicap']

    def _resolve_markets(argv):
        if '--market' in argv:
            v = argv[argv.index('--market') + 1]
            return MARKETS_ALL if v == 'all' else [v]
        return MARKETS_ALL

    def _run_markets(conn, match_id, xls_id, home, away, markets):
        print(f'{home}VS{away} (xls={xls_id}):')
        if 'euro' in markets:
            path = download_euro_xls(xls_id)
            if not path:
                print('  euro: ❌ 下载失败')
            else:
                results = parse_euro_xls(path)
                saved = save_to_db(conn, match_id, results)
                tag = '✅入库' if saved else '⏭️今日已有'
                print(f'  euro: {len(results)}家 {tag}({saved})')
        direct = [m for m in markets if m != 'euro']
        if direct:
            out = collect_markets(conn, match_id, xls_id, direct)
            for mk in direct:
                r = out[mk]
                tag = '✅' if r['saved'] else ('⏭️今日已有' if r['parsed'] else '❌')
                pn = r['parsed']
                sv = r['saved']
                sr = r['source']
                print(f'  {mk}: {pn}行 [{sr}] {tag}入库{sv}')

    markets = _resolve_markets(sys.argv)

    if '--tick' in sys.argv:
        stats = xls_scheduler_tick(conn)
        dl = stats['downloaded']
        sk = stats['skipped']
        er = len(stats['errors'])
        print(f'XLS tick: {dl}采集 {sk}未到期 {er}错误')
        for e in stats['errors']:
            print(f'  - {e}')

    elif '--match-id' in sys.argv:
        xls_id = sys.argv[sys.argv.index('--match-id') + 1]
        jc_row = conn.execute(
            "SELECT match_id, home_team, away_team FROM match_info WHERE xls_match_id=?",
            (xls_id,)
        ).fetchone()
        if not jc_row:
            print(f'⚠️ xls_match_id={xls_id} 未在 match_info 中映射')
            conn.close()
            sys.exit(1)
        _run_markets(conn, jc_row[0], xls_id, jc_row[1], jc_row[2], markets)

    elif '--all' in sys.argv:
        from jingcai.betfair import get_matches_with_xls_id
        matches = get_matches_with_xls_id(conn)
        for m in matches:
            _run_markets(conn, m['match_id'], m['xls_match_id'],
                        m['home_team'], m['away_team'], markets)
        mks = ','.join(markets)
        print(f'\n完成 {len(matches)} 场 · 盘种: {mks}')

    else:
        from jingcai.betfair import get_matches_with_xls_id
        matches = get_matches_with_xls_id(conn)
        print(f'已映射比赛: {len(matches)} 场')
        for m in matches:
            ht = m['home_team']
            at = m['away_team']
            xi = m['xls_match_id']
            print(f'  {ht}VS{at} xls={xi}')
        print('\n用法:')
        print('  python -m jingcai.xls --match-id <xls_id> [--market euro|asian|totals|handicap|all]')
        print('  python -m jingcai.xls --all [--market ...]')
        print('  python -m jingcai.xls --tick')

    conn.close()
