# -*- coding: utf-8 -*-
"""
竞彩数据库 · SQLite 扁平化存储 + SCD Type 2
赔率未变时零写入 · captured_at 严格代表首次出现时间
"""
import sqlite3, os, time
from pathlib import Path
from typing import Optional, Tuple, List, Dict

from jingcai.config import (
    DATA_DIR, DB_PATH, POOL_COLUMNS, classify_league,
)


# ═══════════════════════════════════════════════════════════
# 数据库连接
# ═══════════════════════════════════════════════════════════

def get_db(db_path: str = None) -> sqlite3.Connection:
    """获取数据库连接·自动创建目录"""
    path = db_path or DB_PATH
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ═══════════════════════════════════════════════════════════
# 建表
# ═══════════════════════════════════════════════════════════

def init_db(db_path: str = None):
    """首次运行建表·已存在则跳过 (CREATE IF NOT EXISTS)"""
    conn = get_db(db_path)

    conn.executescript("""
        -- 比赛主表
        CREATE TABLE IF NOT EXISTS match_info (
            match_id        INTEGER PRIMARY KEY,
            match_num       TEXT,
            match_num_date  TEXT,
            home_team       TEXT NOT NULL,
            away_team       TEXT NOT NULL,
            league_all_name TEXT,
            league_id       TEXT,
            league_tier     TEXT DEFAULT 'reference',
            analysis_priority INTEGER DEFAULT 0,
            kickoff         TEXT NOT NULL,
            kickoff_unix    INTEGER NOT NULL,
            status          TEXT DEFAULT 'Selling',
            home_score      INTEGER,
            away_score      INTEGER,
            result_source   TEXT,
            first_seen      TEXT,
            last_collected  TEXT
        );

        -- 赔率快照表 (SCD Type 2: 仅存变化点·不UPDATE)
        CREATE TABLE IF NOT EXISTS odds_snapshot (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id        INTEGER NOT NULL,
            pool_code       TEXT NOT NULL,
            captured_at     INTEGER NOT NULL,
            -- HAD
            h_odds          REAL,
            d_odds          REAL,
            a_odds          REAL,
            -- HHAD
            hhad_h          REAL,
            hhad_d          REAL,
            hhad_a          REAL,
            goal_line       REAL,
            -- TTG
            ttg_s0 REAL, ttg_s1 REAL, ttg_s2 REAL, ttg_s3 REAL,
            ttg_s4 REAL, ttg_s5 REAL, ttg_s6 REAL, ttg_s7 REAL,
            -- HAFU
            hafu_hh REAL, hafu_hd REAL, hafu_ha REAL,
            hafu_dh REAL, hafu_dd REAL, hafu_da REAL,
            hafu_ah REAL, hafu_ad REAL, hafu_aa REAL,
            -- 标记
            is_final_pre_ko INTEGER DEFAULT 0,
            FOREIGN KEY (match_id) REFERENCES match_info(match_id)
        );

        CREATE INDEX IF NOT EXISTS idx_match_league
            ON match_info(league_tier, analysis_priority);
        CREATE INDEX IF NOT EXISTS idx_match_kickoff
            ON match_info(kickoff_unix, status);
        CREATE INDEX IF NOT EXISTS idx_odds_lookup
            ON odds_snapshot(match_id, pool_code, captured_at);
    """)

    conn.commit()

    # 🆕 Phase 1: 采集调度字段 (兼容已存在的 DB)
    for col, defn in [
        ('last_odds_collect_unix', 'INTEGER DEFAULT 0'),
        ('last_result_check_unix', 'INTEGER DEFAULT 0'),
        ('result_collected',       'INTEGER DEFAULT 0'),
        ('last_xls_collect_unix',  'INTEGER DEFAULT 0'),
        ('last_betfair_collect_unix', 'INTEGER DEFAULT 0'),
        ('xls_id_source',          "TEXT DEFAULT 'manual'"),
    ]:
        try:
            conn.execute(f"ALTER TABLE match_info ADD COLUMN {col} {defn}")
        except sqlite3.OperationalError:
            pass  # 列已存在

    conn.commit()
    conn.close()


# ═══════════════════════════════════════════════════════════
# 比赛信息
# ═══════════════════════════════════════════════════════════

def upsert_match(conn: sqlite3.Connection, match_data: dict):
    """插入或更新比赛信息"""
    league_raw = match_data.get('leagueAllName', '')
    tier = classify_league(league_raw)
    priority = 1 if tier in ('core', 'secondary') else 0

    conn.execute("""
        INSERT OR REPLACE INTO match_info
            (match_id, match_num, match_num_date,
             home_team, away_team, league_all_name, league_id,
             league_tier, analysis_priority,
             kickoff, kickoff_unix, status,
             first_seen, last_collected)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE(
            (SELECT first_seen FROM match_info WHERE match_id=?), ?), ?)
    """, (
        match_data['matchId'],
        match_data.get('matchNumStr', ''),
        match_data.get('matchNumDate', ''),
        match_data.get('homeTeamAllName', ''),
        match_data.get('awayTeamAllName', ''),
        league_raw,
        match_data.get('leagueId', ''),
        tier,
        priority,
        f"{match_data.get('matchDate','')}T{match_data.get('matchTime','')}:00",
        _kickoff_to_unix(match_data),
        match_data.get('matchStatus', 'Selling'),
        match_data['matchId'],
        _now_iso(),
        _now_iso(),
    ))


def _kickoff_to_unix(m: dict) -> int:
    """日期+时间 → Unix时间戳 (CST=UTC+8)"""
    import datetime
    try:
        dt_str = f"{m.get('matchDate','')}T{m.get('matchTime','')}:00"
        dt = datetime.datetime.strptime(dt_str, '%Y-%m-%dT%H:%M:%S')
        # 竞彩时间为北京时间 (UTC+8)
        dt = dt.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
        return int(dt.timestamp())
    except Exception:
        return 0


# ═══════════════════════════════════════════════════════════
# 赔率快照 (SCD Type 2)
# ═══════════════════════════════════════════════════════════

def flatten_odds(pool_code: str, odds_entry: dict) -> dict:
    """
    将 API 返回的一条 odds 记录展开为扁平字典。
    odds_entry: hadList/hhadList/ttgList/hafuList 中的单个元素
    """
    flat = {}
    if pool_code == 'HAD':
        flat = {
            'h_odds': _to_float(odds_entry.get('h')),
            'd_odds': _to_float(odds_entry.get('d')),
            'a_odds': _to_float(odds_entry.get('a')),
        }
    elif pool_code == 'HHAD':
        flat = {
            'hhad_h': _to_float(odds_entry.get('h')),
            'hhad_d': _to_float(odds_entry.get('d')),
            'hhad_a': _to_float(odds_entry.get('a')),
            'goal_line': _to_float(odds_entry.get('goalLine')),
        }
    elif pool_code == 'TTG':
        for i in range(8):
            flat[f'ttg_s{i}'] = _to_float(odds_entry.get(f's{i}'))
    elif pool_code == 'HAFU':
        for key in ['hh', 'hd', 'ha', 'dh', 'dd', 'da', 'ah', 'ad', 'aa']:
            flat[f'hafu_{key}'] = _to_float(odds_entry.get(key))
    return flat


def get_odds_fingerprint(
    conn: sqlite3.Connection, match_id: int, pool_code: str
) -> Optional[tuple]:
    """
    返回该 match+pool 最新一条记录的赔率指纹。
    用于去重比对：None=首次采集, tuple=最新赔率值。
    只比对最新一条——赔率回调到旧值仍产生新行（SCD Type 2 语义）。
    """
    cols = POOL_COLUMNS.get(pool_code)
    if not cols:
        return None

    sql = (
        f"SELECT {','.join(cols)} FROM odds_snapshot "
        f"WHERE match_id=? AND pool_code=? "
        f"ORDER BY captured_at DESC LIMIT 1"
    )
    row = conn.execute(sql, (match_id, pool_code)).fetchone()
    return tuple(row) if row else None


def save_snapshot_deduped(
    conn: sqlite3.Connection, match_id: int, pool_code: str,
    flat_odds: dict, is_final: bool = False
) -> bool:
    """
    SCD Type 2: 只比对最新一条·值变化才 INSERT ·值不变零写入。
    返回 True=新增行, False=跳过(与最新一条相同)。

    语义: 值回到之前出现过的旧值 → 仍触发 INSERT（新增行）。
    常规采集用此函数直接去重。回填由 save_all_pools 做行数偏移控制。
    """
    new_fp = tuple(
        flat_odds.get(c) for c in POOL_COLUMNS.get(pool_code, [])
    )
    old_fp = get_odds_fingerprint(conn, match_id, pool_code)

    if old_fp and old_fp == new_fp:
        return False

    cols = POOL_COLUMNS[pool_code]
    values = [flat_odds.get(c) for c in cols]
    conn.execute(
        f"""INSERT INTO odds_snapshot
            (match_id, pool_code, captured_at, is_final_pre_ko,
             {','.join(cols)})
            VALUES (?, ?, ?, ?, {','.join('?' * len(cols))})""",
        (match_id, pool_code, int(time.time()), 1 if is_final else 0, *values)
    )
    return True


def save_all_pools(
    conn: sqlite3.Connection, match_id: int, odds_history: dict,
    is_backfill: bool = False
) -> dict:
    """
    一次性保存一场比赛的全部5种赔率的当前快照。

    is_backfill=False (默认·常规采集): 仅处理 hadList[-1] 最新一条。
    is_backfill=True (首次拉取): 遍历全部历史快照 (初盘→即时)。

    返回每种 pool_code 的新增行数。
    """
    results = {}
    pool_map = {
        'HAD': 'hadList', 'HHAD': 'hhadList',
        'TTG': 'ttgList', 'HAFU': 'hafuList',
    }

    for pool_code, list_key in pool_map.items():
        entries = odds_history.get(list_key, [])
        if not entries:
            results[pool_code] = 0
            continue

        if is_backfill:
            # 首次拉取: DB已有行数→偏移·只处理新增条目
            # API返回完整累积历史·已有行数=已回填的条目数
            existing = conn.execute(
                "SELECT COUNT(*) FROM odds_snapshot WHERE match_id=? AND pool_code=?",
                (match_id, pool_code)
            ).fetchone()[0]
            saved = 0
            for entry in entries[existing:]:
                flat = flatten_odds(pool_code, entry)
                if save_snapshot_deduped(conn, match_id, pool_code, flat):
                    saved += 1
            results[pool_code] = saved
        else:
            # 常规采集: 仅取最新一条·只比最后一条
            flat = flatten_odds(pool_code, entries[-1])
            results[pool_code] = 1 if save_snapshot_deduped(
                conn, match_id, pool_code, flat
            ) else 0

    return results


# ═══════════════════════════════════════════════════════════
# 查询
# ═══════════════════════════════════════════════════════════

def get_active_matches(
    conn: sqlite3.Connection, hours_before: int = 72
) -> List[dict]:
    """返回所有仍在 Selling 状态且距开球在窗口内的比赛"""
    now_unix = int(time.time())
    window_start = now_unix
    window_end = now_unix + hours_before * 3600

    rows = conn.execute("""
        SELECT match_id, home_team, away_team, league_all_name,
               league_tier, kickoff, kickoff_unix, status
        FROM match_info
        WHERE status = 'Selling'
          AND kickoff_unix BETWEEN ? AND ?
        ORDER BY kickoff_unix ASC
    """, (window_start, window_end)).fetchall()

    return [_row_to_dict(row, [
        'match_id', 'home_team', 'away_team', 'league_all_name',
        'league_tier', 'kickoff', 'kickoff_unix', 'status'
    ]) for row in rows]


def get_active_matches_in_window(
    conn: sqlite3.Connection, hours_before: int = 72,
    result_timeout_hours: int = 4
) -> List[dict]:
    """
    返回需要采集的比赛 (赔率采集 + 赛果轮询)。
    包含: last_odds_collect_unix, last_result_check_unix, result_collected。
    """
    now_unix = int(time.time())
    window_end = now_unix + hours_before * 3600
    result_deadline = now_unix - result_timeout_hours * 3600

    rows = conn.execute("""
        SELECT match_id, home_team, away_team, league_all_name,
               league_tier, kickoff, kickoff_unix, status,
               last_odds_collect_unix, last_result_check_unix, result_collected
        FROM match_info
        WHERE (
            -- 赛前: Selling 且距开球在窗口内
            (status = 'Selling' AND kickoff_unix BETWEEN ? AND ?)
            OR
            -- 赛后: Finished 但赛果未采集·且在超时窗口内
            (status = 'Finished' AND result_collected = 0
             AND last_result_check_unix < ?
             AND kickoff_unix > ?)
        )
        ORDER BY kickoff_unix ASC
    """, (now_unix, window_end,
          now_unix - 30 * 60,     # 距上次检查 ≥30min
          result_deadline)).fetchall()

    return [_row_to_dict(row, [
        'match_id', 'home_team', 'away_team', 'league_all_name',
        'league_tier', 'kickoff', 'kickoff_unix', 'status',
        'last_odds_collect_unix', 'last_result_check_unix', 'result_collected'
    ]) for row in rows]


def get_odds_history(
    conn: sqlite3.Connection, match_id: int, pool_code: str
) -> List[dict]:
    """返回某场比赛某玩法的完整赔率历史"""
    cols = POOL_COLUMNS.get(pool_code, [])
    if not cols:
        return []

    rows = conn.execute(
        f"SELECT captured_at, is_final_pre_ko, {','.join(cols)} "
        f"FROM odds_snapshot WHERE match_id=? AND pool_code=? "
        f"ORDER BY captured_at ASC",
        (match_id, pool_code)
    ).fetchall()

    col_names = ['captured_at', 'is_final_pre_ko'] + cols
    return [_row_to_dict(row, col_names) for row in rows]


# ═══════════════════════════════════════════════════════════
# 工具函数
# ═══════════════════════════════════════════════════════════

def _to_float(val) -> float:
    """安全转浮点·None/空→0.0"""
    if val is None or val == '':
        return 0.0
    try:
        return float(val)
    except (ValueError, TypeError):
        return 0.0


def _now_iso() -> str:
    import datetime
    return datetime.datetime.now().isoformat()


def _row_to_dict(row: tuple, columns: List[str]) -> dict:
    return {col: row[i] for i, col in enumerate(columns)}


# ═══════════════════════════════════════════════════════════
# 自检
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    import tempfile
    tmp_db = os.path.join(tempfile.gettempdir(), 'jingcai_test.db')

    print('1. 建表...')
    init_db(tmp_db)
    print('   ✅')

    print('2. 插入测试比赛...')
    conn = get_db(tmp_db)
    test_match = {
        'matchId': 999999,
        'matchNumStr': '测试001',
        'matchNumDate': '260709',
        'homeTeamAllName': '测试主队',
        'awayTeamAllName': '测试客队',
        'leagueAllName': '世界杯',
        'leagueId': '72',
        'matchDate': '2026-07-10',
        'matchTime': '04:00',
        'matchStatus': 'Selling',
    }
    upsert_match(conn, test_match)
    row = conn.execute("SELECT league_tier, analysis_priority FROM match_info WHERE match_id=999999").fetchone()
    print(f'   league_tier={row[0]} priority={row[1]}')

    print('3. 赔率去重测试 (只比最后一条)...')
    had1 = {'h_odds': 1.5, 'd_odds': 3.8, 'a_odds': 6.0}
    had2 = {'h_odds': 1.5, 'd_odds': 3.8, 'a_odds': 6.0}  # 连续相同 → 跳过
    had3 = {'h_odds': 1.48, 'd_odds': 3.9, 'a_odds': 6.2}  # 变化 → 新增
    had4 = {'h_odds': 1.5, 'd_odds': 3.8, 'a_odds': 6.0}  # 回到旧值 → 应新增

    r1 = save_snapshot_deduped(conn, 999999, 'HAD', had1)
    print(f'   首次写入: {"✅ 新增" if r1 else "❌ 应新增"}')

    r2 = save_snapshot_deduped(conn, 999999, 'HAD', had2)
    print(f'   连续相同: {"✅ 跳过" if not r2 else "❌ 应跳过"}')

    r3 = save_snapshot_deduped(conn, 999999, 'HAD', had3)
    print(f'   值变化:   {"✅ 新增" if r3 else "❌ 应新增"}')

    r4 = save_snapshot_deduped(conn, 999999, 'HAD', had4)
    print(f'   回到旧值: {"✅ 新增" if r4 else "❌ 应跳过(过度去重)"}')

    count = conn.execute(
        "SELECT COUNT(*) FROM odds_snapshot WHERE match_id=999999"
    ).fetchone()[0]
    print(f'   总行数: {count} (expected: 3)')

    # Cleanup
    conn.close()
    os.unlink(tmp_db)
    print(f'\n{"✅ 全部测试通过" if count == 3 else "❌ 行数不符"}')
