# -*- coding: utf-8 -*-
"""
500.com 投注分析数据采集器
替代 bfindex · 从 odds.500.com/fenxi/touzhu-{mid}.shtml 提取必发数据

数据字段:
  Table[5] 欧指/必发价/成交量/庄家盈亏/冷热指数/盈亏指数
  Table[6] 大额交易明细
  Table[7] 成交量汇总
  Table[8] 庄家盈亏汇总

用法:
  python -m jingcai.betfair                     # 采集所有活跃比赛
  python -m jingcai.betfair --match-id 1359166   # 指定比赛
"""
import re, time, logging
from datetime import datetime
from typing import Optional, Dict, List
from dataclasses import dataclass, field

import requests
from bs4 import BeautifulSoup

from jingcai.db import get_db, init_db
from jingcai.config import (
    NO_PROXY, get_collect_interval, ACTIVE_WINDOW_BEFORE_KO_HOURS,
)

log = logging.getLogger('jingcai.betfair')

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
    'Referer': 'https://odds.500.com/',
}

TOUZHU_URL = 'https://odds.500.com/fenxi/touzhu-{mid}.shtml'


@dataclass
class BetfairSnapshot:
    match_id: int
    home_odds: float = 0.0
    draw_odds: float = 0.0
    away_odds: float = 0.0
    home_prob: float = 0.0        # 概率%
    draw_prob: float = 0.0
    away_prob: float = 0.0
    home_bf_price: float = 0.0    # 必发成交价
    draw_bf_price: float = 0.0
    away_bf_price: float = 0.0
    home_volume: float = 0.0      # 成交量
    draw_volume: float = 0.0
    away_volume: float = 0.0
    home_pnl: float = 0.0         # 庄家盈亏
    draw_pnl: float = 0.0
    away_pnl: float = 0.0
    home_cold: float = 0.0        # 冷热指数
    draw_cold: float = 0.0
    away_cold: float = 0.0
    home_pnl_idx: float = 0.0     # 盈亏指数
    draw_pnl_idx: float = 0.0
    away_pnl_idx: float = 0.0
    captured_at: str = ''


def fetch_touzhu_page(match_id: str) -> Optional[str]:
    """获取 500.com 投注分析页 HTML"""
    url = TOUZHU_URL.format(mid=match_id)
    try:
        r = requests.get(url, headers=HEADERS, proxies=NO_PROXY, timeout=15)
        r.encoding = 'gb2312'
        if r.status_code != 200:
            return None
        return r.text
    except Exception:
        return None


def parse_touzhu(html: str, match_id: int) -> Optional[BetfairSnapshot]:
    """
    解析投注分析页 → BetfairSnapshot。
    目标: Table[5] (索引从0开始) 的行2-4。
    """
    soup = BeautifulSoup(html, 'html.parser')
    tables = soup.find_all('table')

    # 按内容定位: 找包含"百家欧指"或"交易比例"表头的表格
    data_table = None
    for t in tables:
        header_text = t.get_text()
        if '百家欧指' in header_text and '交易比例' in header_text and '必发成交' in header_text:
            data_table = t
            break

    if data_table is None:
        return None

    rows = data_table.find_all('tr')

    if len(rows) < 4:
        return None

    snap = BetfairSnapshot(match_id=match_id,
                           captured_at=datetime.now().isoformat())

    # 解析 side 行 (主胜/平局/客胜)
    sides_data = {}
    for i in (2, 3, 4):  # 行索引
        if i >= len(rows):
            continue
        cells = rows[i].find_all('td')
        if len(cells) < 8:
            continue
        side = cells[0].get_text(strip=True)  # 西班牙/平局/比利时
        values = [c.get_text(strip=True) for c in cells[1:]]
        sides_data[side] = values

    # 填充字段: Table[5] 行2=主队·行3=平局·行4=客队
    side_order = ['home', 'draw', 'away']
    side_values = list(sides_data.values())
    for i, prefix in enumerate(side_order):
        if i < len(side_values):
            _fill_side(snap, prefix, side_values[i])

    # 🆕 大单明细: 按 class 定位·暂不解析 (Phase 2a 仅做基础数据)
    # data_table 后的下一个 pub_table 即为大单明细

    return snap


def _fill_side(snap: BetfairSnapshot, prefix: str, values: list):
    """从一行 cell 数据填充 side 字段"""
    # 列: 百家欧指 | 概率 | 北单 | 交易比例 | 必发成交价 | 成交量 | 庄家盈亏 | 必发指数 | 冷热指数 | 盈亏指数
    mapping = [
        ('odds', 0), ('prob', 1), (None, 2), (None, 3),
        ('bf_price', 4), ('volume', 5), ('pnl', 6),
        (None, 7), ('cold', 8), ('pnl_idx', 9),
    ]
    for attr, idx in mapping:
        if attr is None or idx >= len(values):
            continue
        val = _parse_num(values[idx])
        if val is not None:
            full_attr = f'{prefix}_{attr}'
            if hasattr(snap, full_attr):
                setattr(snap, full_attr, val)


def _parse_num(s: str) -> Optional[float]:
    """解析数字·处理百分比和逗号分隔"""
    if not s or s in ('-', '', ' '):
        return None
    s = s.replace(',', '').replace('%', '').strip()
    try:
        return float(s)
    except ValueError:
        return None


def get_xls_match_id(conn, jingcai_match_id: int) -> Optional[str]:
    """竞彩 match_id → 500.com xls_match_id"""
    row = conn.execute(
        "SELECT xls_match_id FROM match_info WHERE match_id=?",
        (jingcai_match_id,)
    ).fetchone()
    return row[0] if row and row[0] else None


def get_matches_with_xls_id(conn) -> List[dict]:
    """获取所有有 xls_match_id 的活跃比赛"""
    rows = conn.execute("""
        SELECT match_id, xls_match_id, home_team, away_team
        FROM match_info
        WHERE xls_match_id IS NOT NULL AND xls_match_id != ''
          AND status IN ('Selling', 'Finished')
        ORDER BY kickoff_unix
    """).fetchall()
    return [{'match_id': r[0], 'xls_match_id': r[1],
             'home_team': r[2], 'away_team': r[3]} for r in rows]


def save_to_db(conn, snap: BetfairSnapshot) -> bool:
    """写入 betfair_data 表·去重: 同一 match_id+captured_at 分钟内跳过"""
    # 检查最近1分钟内是否有相同数据
    existing = conn.execute("""
        SELECT 1 FROM betfair_data
        WHERE match_id=? AND captured_at > ? AND home_volume=?
    """, (snap.match_id, int(time.time()) - 60, snap.home_volume)).fetchone()

    if existing:
        return False

    conn.execute("""
        INSERT INTO betfair_data
        (match_id, home_odds, draw_odds, away_odds,
         home_prob, draw_prob, away_prob,
         home_bf_price, draw_bf_price, away_bf_price,
         home_volume, draw_volume, away_volume,
         home_pnl, draw_pnl, away_pnl,
         home_cold, draw_cold, away_cold,
         home_pnl_idx, draw_pnl_idx, away_pnl_idx,
         captured_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        snap.match_id,
        snap.home_odds, snap.draw_odds, snap.away_odds,
        snap.home_prob, snap.draw_prob, snap.away_prob,
        snap.home_bf_price, snap.draw_bf_price, snap.away_bf_price,
        snap.home_volume, snap.draw_volume, snap.away_volume,
        snap.home_pnl, snap.draw_pnl, snap.away_pnl,
        snap.home_cold, snap.draw_cold, snap.away_cold,
        snap.home_pnl_idx, snap.draw_pnl_idx, snap.away_pnl_idx,
        snap.captured_at,
    ))
    conn.commit()
    return True


def init_betfair_tables(conn):
    """建表·兼容已存在"""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS betfair_data (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id        INTEGER NOT NULL,
            home_odds       REAL DEFAULT 0,
            draw_odds       REAL DEFAULT 0,
            away_odds       REAL DEFAULT 0,
            home_prob       REAL DEFAULT 0,
            draw_prob       REAL DEFAULT 0,
            away_prob       REAL DEFAULT 0,
            home_bf_price   REAL DEFAULT 0,
            draw_bf_price   REAL DEFAULT 0,
            away_bf_price   REAL DEFAULT 0,
            home_volume     REAL DEFAULT 0,
            draw_volume     REAL DEFAULT 0,
            away_volume     REAL DEFAULT 0,
            home_pnl        REAL DEFAULT 0,
            draw_pnl        REAL DEFAULT 0,
            away_pnl        REAL DEFAULT 0,
            home_cold       REAL DEFAULT 0,
            draw_cold       REAL DEFAULT 0,
            away_cold       REAL DEFAULT 0,
            home_pnl_idx    REAL DEFAULT 0,
            draw_pnl_idx    REAL DEFAULT 0,
            away_pnl_idx    REAL DEFAULT 0,
            captured_at     TEXT NOT NULL,
            FOREIGN KEY (match_id) REFERENCES match_info(match_id)
        );
        CREATE INDEX IF NOT EXISTS idx_bf_match
            ON betfair_data(match_id, captured_at);
    """)
    conn.commit()


# ═══════════════════════════════════════════════════════════
# 调度 tick (与赔率/XLS 同一套变频·72h/6h·48h/2h·24h/1h·6h/15min·开球停)
# ═══════════════════════════════════════════════════════════

def betfair_scheduler_tick(conn) -> dict:
    """
    单次调度: 窗口内在售比赛·按 get_collect_interval 判到期·
    到期则抓 500.com 投注页 → 解析必发 → 入库快照 + 更新 last_betfair_collect_unix。
    返回 {'collected':N,'skipped':M,'errors':[...]}。
    """
    now = time.time()
    window_end = int(now) + ACTIVE_WINDOW_BEFORE_KO_HOURS * 3600
    rows = conn.execute("""
        SELECT match_id, xls_match_id, home_team, away_team,
               kickoff_unix, last_betfair_collect_unix
        FROM match_info
        WHERE status = 'Selling'
          AND xls_match_id IS NOT NULL AND xls_match_id != ''
          AND kickoff_unix BETWEEN ? AND ?
        ORDER BY kickoff_unix ASC
    """, (int(now), window_end)).fetchall()

    stats = {'collected': 0, 'skipped': 0, 'errors': []}
    for match_id, xls_id, home, away, ko, last in rows:
        interval_min = get_collect_interval(ko - now)  # None=窗口外/赛后
        if interval_min is None:
            continue
        last = last or 0
        if now < last + interval_min * 60:
            stats['skipped'] += 1
            continue
        try:
            html = fetch_touzhu_page(str(xls_id))
            saved = False
            if html:
                snap = parse_touzhu(html, match_id)
                if snap:
                    saved = save_to_db(conn, snap)
            conn.execute(
                "UPDATE match_info SET last_betfair_collect_unix=? WHERE match_id=?",
                (int(now), match_id))
            conn.commit()
            stats['collected'] += 1
            if saved:
                log.info(f'{home}VS{away} 必发采集 (距开球{(ko-now)/3600:.1f}h·间隔{interval_min}min)')
        except Exception as e:
            stats['errors'].append(f'{home}VS{away}: {e}')
    return stats


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    import sys
    init_db()
    conn = get_db()
    init_betfair_tables(conn)

    if '--tick' in sys.argv:
        stats = betfair_scheduler_tick(conn)
        print(f'必发 tick @ {datetime.now().strftime("%m/%d %H:%M:%S")}: '
              f'{stats["collected"]}采集 {stats["skipped"]}未到期 '
              f'{len(stats["errors"])}错误')
        for e in stats['errors']:
            print(f'  - {e}')
        conn.close()
        sys.exit(0)

    if '--match-id' in sys.argv:
        idx = sys.argv.index('--match-id')
        xls_mid = sys.argv[idx + 1]

        # 查对应的竞彩 match_id
        jc_row = conn.execute(
            "SELECT match_id, home_team, away_team FROM match_info WHERE xls_match_id=?",
            (xls_mid,)
        ).fetchone()
        if not jc_row:
            print(f'❌ xls_match_id={xls_mid} 未在 match_info 中找到')
            conn.close()
            sys.exit(1)

        jc_mid, home, away = jc_row
        html = fetch_touzhu_page(xls_mid)
        if html:
            snap = parse_touzhu(html, jc_mid)
            if snap:
                ok = save_to_db(conn, snap)
                print(f'{home}VS{away} (xls={xls_mid} jc={jc_mid}): {"✅ 已保存" if ok else "⏭️ 重复跳过"}')
                print(f'  主胜: 欧指{snap.home_odds} 必发{snap.home_bf_price} '
                      f'量{snap.home_volume:,.0f} 冷热{snap.home_cold:+.0f} 庄亏{snap.home_pnl:,.0f}')
                print(f'  平局: 欧指{snap.draw_odds} 必发{snap.draw_bf_price} '
                      f'量{snap.draw_volume:,.0f} 冷热{snap.draw_cold:+.0f} 庄盈{snap.draw_pnl:,.0f}')
                print(f'  客胜: 欧指{snap.away_odds} 必发{snap.away_bf_price} '
                      f'量{snap.away_volume:,.0f} 冷热{snap.away_cold:+.0f} 庄盈{snap.away_pnl:,.0f}')
            else:
                print('❌ 解析失败')
        else:
            print('❌ 页面获取失败')
    else:
        matches = get_matches_with_xls_id(conn)
        print(f'已映射比赛: {len(matches)} 场')
        for m in matches:
            jc = m['match_id']
            xls = m['xls_match_id']
            ht = m['home_team']
            at = m['away_team']
            print(f'  jc={jc} xls={xls} {ht}VS{at}')
        print('\n用法: python -m jingcai.betfair --match-id <500.com_id>')
    conn.close()
