# -*- coding: utf-8 -*-
"""
公司名归一化 · nowscore → 标准名

nowscore 数据源提供英文全名 + 中文缩写，需映射到与 500.com euro_odds 一致的标准名。

用法:
  from jingcai.bookmaker_map import normalize
  standard = normalize('William Hill', '威*(英国)')
"""

import logging
from jingcai.db import get_db

log = logging.getLogger('jingcai.bookmaker')

# ── 预置映射表 (nowscore英文名 → 标准名) ──
# 覆盖主流 30+ 家公司，其余首次遇到时自动学习

BUILTIN_MAP = {
    # 格式: (英文名, 中文缩写, 标准名)
    # 竞彩官方
    ('Lottery Official',               '竞彩官',   '竞彩官方'),
    # 主流欧洲
    ('William Hill',                   '威',       '威廉希尔'),
    ('Macauslot',                      '澳',       '澳门'),
    ('Ladbrokes',                      '立',       '立博'),
    ('Bet 365',                        '36',       'Bet365'),
    ('Interwetten',                    'Interwet', 'Interwetten'),
    ('Crown',                          'Crow',     '皇冠'),
    ('Easybets',                       '易',       '易胜博'),
    ('Vcbet',                          '伟',       '伟德'),
    ('Bwin',                           'Bwi',      'Bwin'),
    ('Pinnacle',                       '平',       'Pinnacle平博'),
    ('10BET',                          '10',       '10BET'),
    ('Coral',                          'Cora',     'Coral'),
    ('Sbobet',                         '利',       '利记'),
    ('Unibet',                         'Unibet',   'Unibet (优胜客)'),
    ('Sportingbet',                    '博天',     'SportingBet (博天堂)'),
    ('IBCBET',                         'IBC',      'IBCBET (沙巴)'),
    ('Mansion88',                      '明',       'Mansion88 (明升)'),
    ('HK Jockey Club',                 '香港马',   '香港马会'),
    ('12bet',                          '12',       '12BET (壹贰博)'),
    ('888Starz',                       '888',      '888Starz'),
    ('18Bet',                          '18',       '18Bet'),
    ('1xBet',                          '1x',       '1xBet'),
    ('Betsson',                        'Betsso',   'Betsson'),
    ('Intertops',                      'Intertop', 'Intertops'),
    ('Bet-at-home',                    'bet-at-h', 'Bet-at-home'),
    ('Bet3000',                        'Bet300',   'Bet3000'),
    ('Betflag',                        'Betfla',   'Betflag'),
    ('Betsson Sportsbook',             'Betsso',   'Betsson Sportsbook'),
    ('Betway',                         'Betwa',    'Betway(必威)'),
    ('Boylesports',                    'Boyle',    'Boylesports'),
    ('CoolBet',                        'CoolB',    'CoolBet'),
    ('Dafabet',                        'Dafa',     'Dafabet (大发)'),
    ('Fonbet',                         'Fonb',     'Fonbet'),
    ('Germania Sport',                 'Germa',    'Germania Sport'),
    ('Hrvatska Lutrija',               'Hrvat',    'Hrvatska Lutrija'),
    ('Marathon',                       'Marat',    'Marathon(马博)'),
    ('MeridianBet',                    'Merid',    'MeridianBet'),
    ('Norway',                         'Norw',     'Norway'),
    ('Paddy Power',                    'Paddy',    'Paddy Power'),
    ('Sisal',                          'Sisa',     'Sisal'),
    ('Skybet',                         'Skyb',     'Skybet'),
    ('Stanleybet',                     'Stanl',    'Stanleybet'),
    ('Tipico',                         'Tipic',    'Tipico'),
    ('Tipsport',                       'Tipsp',    'Tipsport'),
    ('TonyBet',                        'Tony',     'TonyBet'),
    ('Wewbet',                         '盈',       'Wewbet (盈禾)'),
    ('Winamax.com',                    'Winam',    'Winamax.com'),
    ('1Bet',                           '1Be',      '1Bet'),
    ('888Sport',                       '888Sp',    '888Sport'),
    # 常见别名
    ('BetVictor',                      'BetVi',    '伟德'),
}


def _init_builtin(conn):
    """将预置映射写入 bookmaker_map (幂等)"""
    for en, cn, std in BUILTIN_MAP:
        conn.execute("""
            INSERT OR REPLACE INTO bookmaker_map (en_name, cn_abbr, standard_name, source, needs_review)
            VALUES (?, ?, ?, 'nowscore', 0)
        """, (en, cn, std))
    conn.commit()


def normalize(conn, en_name: str, cn_abbr: str = None) -> str:
    """
    归一化公司名 → 标准名。

    策略 (纯精确匹配):
      1. en_name 在 bookmaker_map 中 → 直接返回 standard_name
      2. cn_abbr 清理后子串匹配 bookmaker_map.cn_abbr → 返回 standard_name
      3. en_name 与 euro_odds 已有 bookmaker 精确匹配 → 自动加入 map
      4. 仍未匹配 → standard_name = en_name or cn_abbr, needs_review=1
    """
    en = en_name.strip() if en_name else ''
    cn = cn_abbr.strip() if cn_abbr else None

    # 1. 查表 (英文名)
    if en:
        row = conn.execute(
            "SELECT standard_name FROM bookmaker_map WHERE source='nowscore' AND en_name=?",
            (en,)
        ).fetchone()
        if row:
            return row[0]

    # 2. 查表 (中文缩写 — 清理后模糊匹配)
    if cn:
        cn_clean = cn.replace('*', '').replace('(', '').replace(')', '').strip()
        if cn_clean:
            # 尝试精确匹配
            row = conn.execute(
                "SELECT standard_name FROM bookmaker_map WHERE source='nowscore' AND cn_abbr=?",
                (cn_clean,)
            ).fetchone()
            if row:
                if en:
                    conn.execute(
                        "INSERT OR IGNORE INTO bookmaker_map (en_name, cn_abbr, standard_name, source, needs_review) VALUES (?,?,?,'nowscore',0)",
                        (en, cn_clean, row[0])
                    )
                    conn.commit()
                return row[0]
            # 尝试子串匹配 (大小写不敏感)
            row = conn.execute(
                "SELECT cn_abbr, standard_name FROM bookmaker_map WHERE source='nowscore' AND cn_abbr IS NOT NULL"
            ).fetchall()
            cn_lower = cn_clean.lower()
            for (map_cn, std) in row:
                map_lower = map_cn.lower() if map_cn else ''
                if map_cn and (cn_lower.startswith(map_lower) or map_lower.startswith(cn_lower)):
                    if en:
                        conn.execute(
                            "INSERT OR IGNORE INTO bookmaker_map (en_name, cn_abbr, standard_name, source, needs_review) VALUES (?,?,?,'nowscore',0)",
                            (en, cn_clean, std)
                        )
                        conn.commit()
                    return std

    # 3. 在 euro_odds 已有数据中精确匹配
    if en:
        existing = conn.execute(
            "SELECT DISTINCT bookmaker FROM euro_odds WHERE bookmaker = ?", (en,)
        ).fetchone()
        if existing:
            conn.execute(
                "INSERT OR IGNORE INTO bookmaker_map (en_name, cn_abbr, standard_name, source, needs_review) VALUES (?,?,?,'nowscore',0)",
                (en, cn, en)
            )
            conn.commit()
            return en

        # 英文名去空格后匹配
        rows = conn.execute("SELECT DISTINCT bookmaker FROM euro_odds").fetchall()
        for (bm,) in rows:
            if bm.lower().replace(' ', '') == en.lower().replace(' ', ''):
                conn.execute(
                    "INSERT OR IGNORE INTO bookmaker_map (en_name, cn_abbr, standard_name, source, needs_review) VALUES (?,?,?,'nowscore',0)",
                    (en, cn, bm)
                )
                conn.commit()
                return bm

    # 4. 未匹配 → 保留最佳名称, 标记待审核
    best_name = en if en else (cn_abbr if cn_abbr else 'Unknown')
    conn.execute(
        "INSERT OR IGNORE INTO bookmaker_map (en_name, cn_abbr, standard_name, source, needs_review) VALUES (?,?,?,'nowscore',1)",
        (en, cn, best_name)
    )
    conn.commit()
    log.debug(f'新公司待审核: en={en} cn={cn}')
    return best_name


def get_unreviewed(conn) -> list:
    """获取待人工确认的公司列表"""
    return conn.execute(
        "SELECT en_name, cn_abbr, standard_name FROM bookmaker_map WHERE needs_review=1 ORDER BY en_name"
    ).fetchall()


def set_standard(conn, en_name: str, standard_name: str):
    """人工确认: 将某公司名映射到标准名"""
    conn.execute(
        "UPDATE bookmaker_map SET standard_name=?, needs_review=0 WHERE en_name=? AND source='nowscore'",
        (standard_name, en_name)
    )
    conn.commit()


# ── 初始化 ──

def init_bookmaker_map(conn):
    """建表 + 预置数据 (幂等)"""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS bookmaker_map (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            en_name       TEXT NOT NULL,
            cn_abbr       TEXT,
            standard_name TEXT NOT NULL,
            source        TEXT NOT NULL DEFAULT 'nowscore',
            needs_review  INTEGER NOT NULL DEFAULT 0,
            created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            UNIQUE(source, en_name)
        );
        CREATE INDEX IF NOT EXISTS idx_bm_en ON bookmaker_map(en_name);
        CREATE INDEX IF NOT EXISTS idx_bm_cn ON bookmaker_map(cn_abbr);
    """)
    conn.commit()
    _init_builtin(conn)
