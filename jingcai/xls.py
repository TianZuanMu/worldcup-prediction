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
    XLS_PAGE_URLS, XLS_DOWNLOAD_SELECTOR, EDGE_PATHS,
    XLS_OLE_MAGIC, XLS_MIN_BYTES, XLS_DOWNLOAD_TIMEOUT,
    get_collect_interval, ACTIVE_WINDOW_BEFORE_KO_HOURS, NO_PROXY,
    MARKET_POST_HEADERS,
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
    下载欧赔 XLS · 缓存 6h 内不重复下载 (force=True 强制新下·调度到期用)。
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
    ⚠️ 不能用"上下结构"sheet: 它每公司2行(有名行=初盘·下一空名行=即时),
       旧版只读有名行→把初盘当即时(立博即时错存成初盘3.6/3.8/1.73·真实4.5/4.33/1.5)。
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

    # 回退: 仅有"上下结构"sheet 时·每公司2行(名行=初盘·下一空名行=即时)
    ws = wb.sheet_by_name(next((s for s in sheet_names if '上下' in s), sheet_names[0]))
    results = []
    r = 2
    while r < ws.nrows:
        bm = str(ws.cell_value(r, 0)).strip()
        if not bm or bm in ('最高值', '最低值', '平均值', '离散值', ''):
            r += 1
            continue
        # 名行=初盘·下一行(空名)=即时
        init = (_safe_float(ws, r, 1), _safe_float(ws, r, 2), _safe_float(ws, r, 3))
        cw = cd = cl = 0.0
        if r + 1 < ws.nrows and not str(ws.cell_value(r + 1, 0)).strip():
            cw, cd, cl = (_safe_float(ws, r + 1, 1), _safe_float(ws, r + 1, 2),
                          _safe_float(ws, r + 1, 3))
        results.append({
            'bookmaker': bm,
            'curr_win': cw or init[0], 'curr_draw': cd or init[1], 'curr_lose': cl or init[2],
            'init_win': init[0], 'init_draw': init[1], 'init_lose': init[2],
            'kelly_win': _safe_float(ws, r, 8), 'kelly_draw': _safe_float(ws, r, 9),
            'kelly_lose': _safe_float(ws, r, 10),
        })
        r += 2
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
    """入库欧赔快照 (调度到期时调用·每次一个时间点·captured_at 区分)"""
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
# 直连盘 (亚盘/大小球/让球) · fenxi1→static 回退 · 代理绕过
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


# ═══════════════════════════════════════════════════════════
# 三盘 POST 直连 (亚盘/大小球/让球) · 2026-07-13 修复
# ═══════════════════════════════════════════════════════════
# 500.com 2026-07-13 变更: 下载按钮 rect=0×0·Playwright 不可点击。
#
# 修复: 仿照 ouzhi1.src.js L963-1047 的 downpl 点击逻辑 —
#   GET 页面 → 提取 [xls="header"]/[xls="row"]/[xls="footer"] 的文本 →
#   '|' 拼接子元素·'\$' 拼接多组 → POST 到 #plform action
#
# 端点和 name 均从页面动态提取 (亚盘/大小球→/fenxi1/xls.php·让球→/fenxi1/rangqiu_xls.php)

def _extract_xls_data(soup: BeautifulSoup, xls_type: str) -> str:
    """仿 JS ouzhi1.src.js L984-1024: 提取 [xls] 元素·即时/初盘分行·'|' 拼行·'$' 拼组.
    让球(rangqiu)页面的 td_show_cp 标记初盘列·需与即时列分离以免超过 rangqiu_xls.php 的 12 字段限制.
    """
    results = []
    for el in soup.find_all(attrs={'xls': xls_type}):
        td_list = []    # 即时 (current)
        td1_list = []   # 初盘·td_show_cp (initial)

        for row_el in el.find_all(attrs={'row': True}):
            text = row_el.get_text(strip=True)
            # 移除涨跌箭头 (JS 的 .replace(/[↑↓]/, ''))
            text = text.replace('↑', '').replace('↓', '')

            # JS: o.hasClass("td_show_cp") || o.parent().hasClass("td_show_cp")
            classes = row_el.get('class') or []
            is_cp = ('td_show_cp' in classes) or \
                    (row_el.find_parent(class_='td_show_cp') is not None)

            if is_cp:
                td1_list.append(text)
            else:
                td_list.append(text)

        if td1_list:
            # JS: td1.unshift(td[0]) — 初盘行前面加公司名 (第一列)
            if td_list:
                td1_list.insert(0, td_list[0])
            results.append('|'.join(td1_list))
        if td_list:
            results.append('|'.join(td_list))

    return '$'.join(results)


def download_market_xls(xls_match_id: str, market: str,
                        force: bool = False) -> Optional[str]:
    """
    POST 直连下载亚盘/大小球/让球 XLS。

    流程:
      1. 缓存检查 (6h)
      2. GET 分析页 → 提取 #plform (action + name)
      3. 提取 [xls] 元素的 header/row/footer (仿 JS)
      4. POST → 验证 OLE2 magic → 保存
    """
    cache_path = XLS_DIR / f'{xls_match_id}_{market}.xls'

    # 1. 缓存
    if not force and _is_cache_fresh(cache_path):
        return str(cache_path)

    # 2. GET 页面
    page_url = XLS_PAGE_URLS[market].format(mid=xls_match_id)
    try:
        r = requests.get(page_url, headers={
            'User-Agent': MARKET_POST_HEADERS['User-Agent'],
            'Accept': MARKET_POST_HEADERS['Accept'],
            'Accept-Language': MARKET_POST_HEADERS['Accept-Language'],
        }, proxies=NO_PROXY, timeout=15)
        r.encoding = 'gb2312'
    except Exception as e:
        log.error(f'{xls_match_id} {market}: 页面获取失败: {e}')
        return None

    soup = BeautifulSoup(r.text, 'html.parser')

    # 检查是否被重定向到 shuju (已完赛)
    if 'shuju' in r.url:
        log.debug(f'{xls_match_id} {market}: 页面已重定向 shuju·可能已完赛')

    # 3. 提取 plform (action URL + name)
    plform = soup.find('form', id='plform')
    if not plform:
        log.error(f'{xls_match_id} {market}: 未找到 #plform')
        return None

    action = plform.get('action', '')
    if not action:
        log.error(f'{xls_match_id} {market}: plform 无 action')
        return None
    action_url = 'https://odds.500.com' + action

    name_input = plform.find('input', attrs={'name': 'name'})
    name_val = name_input.get('value', '') if name_input else ''

    # 4. 提取 header/row/footer (仿 JS downpl 逻辑)
    header_val = _extract_xls_data(soup, 'header')
    row_data = _extract_xls_data(soup, 'row')
    footer_val = _extract_xls_data(soup, 'footer')

    if not row_data:
        log.error(f'{xls_match_id} {market}: row 数据为空·页面可能无数据')
        return None

    # 5. POST 下载
    form_data = {
        'name': name_val,
        'header': header_val,
        'row': row_data,
        'footer': footer_val,
    }

    post_headers = dict(MARKET_POST_HEADERS)
    post_headers['Referer'] = page_url

    try:
        resp = requests.post(action_url, data=form_data,
                           headers=post_headers, proxies=NO_PROXY, timeout=30)
    except Exception as e:
        log.error(f'{xls_match_id} {market}: POST 失败: {e}')
        return None

    # 6. 验证
    content = resp.content
    if len(content) < XLS_MIN_BYTES or content[:4] != XLS_OLE_MAGIC:
        try:
            err_msg = content.decode('gb2312', errors='ignore').strip()
        except Exception:
            err_msg = content[:100].hex()
        log.warning(f'{xls_match_id} {market}: XLS 无效 ({len(content)}B): {err_msg[:80]}')
        return None

    # 7. 保存
    cache_path.write_bytes(content)
    log.info(f'{xls_match_id} {market}: POST 下载成功 ({len(content)} bytes)')
    return str(cache_path)


def download_markets_playwright(xls_match_id: str, markets: list,
                                force: bool = False) -> dict:
    """
    Playwright + 本机 Edge·一次会话下载多种盘 (asian/totals/handicap)。
    ⚠️ 已废弃 (2026-07-13): 500.com 下载按钮 rect=0×0·此函数必然失败。
    保留作为终极 fallback·正常路径走 download_market_xls POST 直连。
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
                        log.info(f'{xls_match_id} {mk}: {cache.stat().st_size} bytes [pw]')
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
    """打开 .xls → 分派解析器 → 返回 companies 列表。
    亚盘/大小球: 单 sheet(即时/初始并列)。
    让球: 双 sheet·用'左右结构'(一行一(公司,档位)·初盘/即时列分明)。"""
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


# ── 建表 (逐公司原始行·与 euro_odds 同风格) ──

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
        CREATE INDEX IF NOT EXISTS idx_asian_match ON asian_odds(match_id, bookmaker);

        CREATE TABLE IF NOT EXISTS totals_odds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL, bookmaker TEXT NOT NULL,
            init_line TEXT, init_over REAL, init_under REAL,
            curr_line TEXT, curr_over REAL, curr_under REAL,
            captured_at TEXT NOT NULL,
            FOREIGN KEY (match_id) REFERENCES match_info(match_id)
        );
        CREATE INDEX IF NOT EXISTS idx_totals_match ON totals_odds(match_id, bookmaker);

        CREATE TABLE IF NOT EXISTS handicap_odds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL, bookmaker TEXT NOT NULL, line TEXT,
            init_win REAL, init_draw REAL, init_lose REAL,
            curr_win REAL, curr_draw REAL, curr_lose REAL,
            captured_at TEXT NOT NULL,
            FOREIGN KEY (match_id) REFERENCES match_info(match_id)
        );
        CREATE INDEX IF NOT EXISTS idx_handicap_match
            ON handicap_odds(match_id, bookmaker, line);
    """)
    conn.commit()


def save_direct_to_db(conn, market: str, match_id: int, companies: list) -> int:
    """逐公司入库快照 (调度到期时调用·每次一个时间点)。返回入库行数。"""
    table = {'asian': 'asian_odds', 'totals': 'totals_odds',
             'handicap': 'handicap_odds'}[market]

    now = datetime.now().isoformat()
    count = 0
    for c in companies:
        bm = xls_parse.unmask_bookmaker(c['name'])   # 打码公司名还原 (唯一命中)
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
    """文本水位/赔率 → float·无效→None (保留 NULL 语义)"""
    if v is None or str(v).strip() in ('', '-'):
        return None
    try:
        return float(str(v).strip())
    except (ValueError, TypeError):
        return None


def collect_markets(conn, match_id: int, xls_match_id: str, markets: list, force: bool = False) -> dict:
    """三盘下载+入库: POST 直连优先 → Playwright fallback。
    返回 {market: {source, parsed, saved}}。"""
    out = {}
    playwright_needed = []

    # ── 第一轮: POST 直连 (快速·无浏览器开销) ──
    for mk in markets:
        path = download_market_xls(xls_match_id, mk, force=force)
        if path:
            companies = parse_direct_xls(path, mk)
            saved = save_direct_to_db(conn, mk, match_id, companies)
            out[mk] = {'source': 'post', 'parsed': len(companies), 'saved': saved}
        else:
            playwright_needed.append(mk)

    # ── 第二轮: Playwright fallback (POST 失败的盘种) ──
    if playwright_needed:
        downloaded = download_markets_playwright(xls_match_id, playwright_needed, force=force)
        for mk in playwright_needed:
            path, source = downloaded.get(mk, (None, 'failed'))
            if not path:
                out[mk] = {'source': source, 'parsed': 0, 'saved': 0}
                continue
            companies = parse_direct_xls(path, mk)
            saved = save_direct_to_db(conn, mk, match_id, companies)
            out[mk] = {'source': f'playwright_{source}', 'parsed': len(companies), 'saved': saved}

    return out


# ═══════════════════════════════════════════════════════════
# 调度 tick (与竞赔率同一套变频·72h/6h·48h/2h·24h/1h·6h/15min·开球停)
# ═══════════════════════════════════════════════════════════

def xls_scheduler_tick(conn) -> dict:
    """
    单次调度: 遍历窗口内在售比赛·按 get_collect_interval 判是否到期·
    到期则强制新下四盘 + 入库快照 + 更新 last_xls_collect_unix。
    赛后(开球后)不采。返回 {'downloaded':N,'skipped':M,'errors':[...]}。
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
        interval_min = get_collect_interval(secs_to_ko)  # None=窗口外/赛后
        if interval_min is None:
            continue
        last = last or 0
        if now < last + interval_min * 60:
            stats['skipped'] += 1
            continue

        # 到期 → 强制新下四盘 + 入库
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
            log.info(f'{home}VS{away} XLS采集 (距开球{secs_to_ko/3600:.1f}h·间隔{interval_min}min)')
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
        # euro 走 POST 直连·三盘 POST 优先 → Playwright fallback
        if 'euro' in markets:
            path = download_euro_xls(xls_id)
            if not path:
                print('  euro: ❌ 下载失败')
            else:
                results = parse_euro_xls(path)
                saved = save_to_db(conn, match_id, results)
                print(f'  euro: {len(results)}家 {"✅入库" if saved else "⏭️今日已有"}({saved})')
        direct = [m for m in markets if m != 'euro']
        if direct:
            out = collect_markets(conn, match_id, xls_id, direct)
            for mk in direct:
                r = out[mk]
                src = r['source'].replace('playwright_', 'pw:')  # 缩短显示
                tag = '✅' if r['saved'] else ('⏭️今日已有' if r['parsed'] else '❌')
                print(f'  {mk}: {r["parsed"]}行 [{src}] {tag}入库{r["saved"]}')

    markets = _resolve_markets(sys.argv)

    if '--tick' in sys.argv:
        # 调度 tick: 按变频判到期·仅到期场下载 (计划任务每5min调用此)
        stats = xls_scheduler_tick(conn)
        print(f'XLS tick @ {datetime.now().strftime("%m/%d %H:%M:%S")}: '
              f'{stats["downloaded"]}采集 {stats["skipped"]}未到期 '
              f'{len(stats["errors"])}错误')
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
        print(f'\n完成 {len(matches)} 场 · 盘种: {",".join(markets)}')

    else:
        from jingcai.betfair import get_matches_with_xls_id
        matches = get_matches_with_xls_id(conn)
        print(f'已映射比赛: {len(matches)} 场')
        for m in matches:
            print(f'  {m["home_team"]}VS{m["away_team"]} xls={m["xls_match_id"]}')
        print('\n用法:')
        print('  python -m jingcai.xls --match-id <xls_id> [--market euro|asian|totals|handicap|all]')
        print('  python -m jingcai.xls --all [--market ...]')

    conn.close()
