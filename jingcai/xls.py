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

def download_euro_xls(xls_match_id: str) -> Optional[str]:
    """
    下载欧赔 XLS · 缓存 6h 内不重复下载。
    返回文件路径或 None。
    """
    cache_path = XLS_DIR / f'{xls_match_id}_euro.xls'
    if _is_cache_fresh(cache_path):
        return str(cache_path)

    # 1. GET 页面 → 提取 form 动态字段
    page_url = PAGE_URL.format(mid=xls_match_id)
    try:
        r = requests.get(page_url, headers=HEADERS, timeout=15)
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
        r = requests.post(FORM_URL, data=data, headers=HEADERS, timeout=15)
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
    解析欧赔 XLS → 各公司赔率列表。

    XLS 结构 (欧指上下结构 sheet):
      列: 0公司名 1即时胜 2即时平 3即时负 4胜率 5和率 6负率 7返还率 8凯利胜 9凯利平 10凯利负
    """
    wb = xlrd.open_workbook(file_path)
    sheet_names = wb.sheet_names()
    sheet_name = next((s for s in sheet_names if '上下' in s), sheet_names[0])
    ws = wb.sheet_by_name(sheet_name)

    # 动态列索引: 从表头文字定位
    col_map = _find_columns(ws)

    results = []
    for r in range(2, ws.nrows):
        bookmaker = str(ws.cell_value(r, 0)).strip()
        if not bookmaker or bookmaker in ('最高值', '最低值', '平均值', '离散值', ''):
            continue

        result = {'bookmaker': bookmaker}
        for key, ci in col_map.items():
            result[key] = _safe_float(ws, r, ci)

        # 验证基本合理性
        if result.get('curr_win', 0) <= 1.0 and result.get('curr_draw', 0) <= 1.0:
            continue  # 无效数据行

        results.append(result)

    # 如果当前 sheet 无初盘列, 从左右结构 sheet 补
    if not any(r.get('init_win') for r in results):
        lr_sheet = next((s for s in sheet_names if '左右' in s), None)
        if lr_sheet:
            ws2 = wb.sheet_by_name(lr_sheet)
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
# CLI
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    init_db()
    conn = get_db()
    init_euro_odds_table(conn)

    if '--match-id' in sys.argv:
        idx = sys.argv.index('--match-id')
        xls_id = sys.argv[idx + 1]
        parse_only = '--parse-only' in sys.argv

        if not parse_only:
            path = download_euro_xls(xls_id)
            if not path:
                conn.close()
                sys.exit(1)
        else:
            path = str(XLS_DIR / f'{xls_id}_euro.xls')
            if not os.path.exists(path):
                print(f'❌ XLS文件不存在: {path}')
                conn.close()
                sys.exit(1)

        results = parse_euro_xls(path)
        print(f'解析: {len(results)} 家公司')

        jc_row = conn.execute(
            "SELECT match_id, home_team, away_team FROM match_info WHERE xls_match_id=?",
            (xls_id,)
        ).fetchone()

        if jc_row:
            saved = save_to_db(conn, jc_row[0], results)
            print(f'{jc_row[1]}VS{jc_row[2]}: {"✅ 入库" if saved else "⏭️ 今日已有"} ({saved}条)')

            # 打印关键公司
            key_bms = ['竞彩官方', '威廉希尔', '立博', 'Bet365', '澳门']
            for r in results:
                if r['bookmaker'] in key_bms:
                    print(f"  {r['bookmaker']:8s}: curr {r.get('curr_win',0):.2f}/{r.get('curr_draw',0):.2f}/{r.get('curr_lose',0):.2f} "
                          f"kelly {r.get('kelly_win',0):.2f}/{r.get('kelly_draw',0):.2f}/{r.get('kelly_lose',0):.2f}")
        else:
            print(f'⚠️ xls_match_id={xls_id} 未在 match_info 中映射')

    elif '--all' in sys.argv:
        from jingcai.betfair import get_matches_with_xls_id
        matches = get_matches_with_xls_id(conn)
        total = 0
        for m in matches:
            path = download_euro_xls(m['xls_match_id'])
            if path:
                results = parse_euro_xls(path)
                saved = save_to_db(conn, m['match_id'], results)
                total += saved
                print(f'{m["home_team"]}VS{m["away_team"]}: {saved}条')
        print(f'\n总计: {total} 条')

    else:
        from jingcai.betfair import get_matches_with_xls_id
        matches = get_matches_with_xls_id(conn)
        print(f'已映射比赛: {len(matches)} 场')
        for m in matches:
            print(f'  {m["home_team"]}VS{m["away_team"]} xls={m["xls_match_id"]}')
        print('\n用法:')
        print('  python -m jingcai.xls --match-id <xls_id>')
        print('  python -m jingcai.xls --all')

    conn.close()
