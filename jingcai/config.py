# -*- coding: utf-8 -*-
"""
竞彩数据系统 · 统一配置中心

联赛三级分类 · 采集阈值 · 分析参数
"""

# ═══════════════════════════════════════════════════════════
# 联赛关键词匹配 (子串包含即命中·按 CORE→SECONDARY→REFERENCE 顺序)
# ═══════════════════════════════════════════════════════════

CORE_LEAGUE_KW = {
    # 国际赛事
    '世界杯', '欧洲杯', '美洲杯', '亚洲杯', '非洲杯',
    # 欧战 (简写+全称)
    '欧冠', '欧洲冠军联赛',
    '欧罗巴', '欧洲联赛',
    '欧协联', '欧洲协会联赛',
    # 五大联赛 (简写+全称)
    '英超', '英格兰超级联赛',
    '西甲', '西班牙甲级联赛',
    '德甲', '德国甲级联赛',
    '意甲', '意大利甲级联赛',
    '法甲', '法国甲级联赛',
    # 次级
    '英冠', '英格兰冠军联赛',
    # 防英文
    'Premier League', 'La Liga', 'Bundesliga', 'Serie A', 'Ligue 1',
}

SECONDARY_LEAGUE_KW = {
    # 亚洲
    '亚冠', '亚洲冠军联赛', '日职', '日本职业联赛', 'J联赛',
    '韩K', '韩国K联赛',
    # 欧洲次级
    '荷甲', '荷兰甲级联赛', '葡超', '葡萄牙超级联赛',
    '比甲', '比利时甲级联赛', '苏超', '苏格兰超级联赛',
    # 美洲
    '巴甲', '巴西甲级联赛', '阿超', '阿根廷超级联赛',
    '墨超', '墨西哥超级联赛', '美职联', '美国职业足球大联盟',
    # 其他欧洲
    '瑞超', '瑞士超级联赛', '挪超', '挪威超级联赛',
    '俄超', '俄罗斯超级联赛',
    # 南美
    '解放者杯',
}

REFERENCE_LEAGUE_KW = {
    # 低级别联赛
    '友谊赛', '澳超', '澳大利亚超级联赛',
    '英甲', '英格兰甲级联赛', '英乙', '英格兰乙级联赛',
    '法乙', '法国乙级联赛', '德丙', '德国丙级联赛',
    '意丙', '意大利丙级联赛', '西乙', '西班牙乙级联赛',
    '巴乙', '巴西乙级联赛', '阿乙', '阿根廷乙级联赛',
    '挪甲', '挪威甲级联赛', '瑞甲', '瑞士甲级联赛',
    # 青年/女足
    '女足', 'U20', 'U21', 'U23', 'U19',
}


def classify_league(league_name: str) -> str:
    """
    返回: 'core' | 'secondary' | 'reference'

    匹配顺序: CORE → SECONDARY → REFERENCE
    "欧洲冠军联赛" → CORE('欧冠'命中) → core
    "亚洲冠军联赛" → CORE未命中 → SECONDARY('亚冠'命中) → secondary
    "英格兰冠军联赛" → CORE/SECONDARY未命中 → REFERENCE('冠军联赛'命中) → reference
    """
    if not league_name:
        return 'reference'

    for kw in CORE_LEAGUE_KW:
        if kw in league_name:
            return 'core'

    for kw in SECONDARY_LEAGUE_KW:
        if kw in league_name:
            return 'secondary'

    for kw in REFERENCE_LEAGUE_KW:
        if kw in league_name:
            return 'reference'

    return 'reference'  # 完全未知 → reference


# ═══════════════════════════════════════════════════════════
# 采集 & 调度 (2026-07-10 探针校准·4场数据)
# ═══════════════════════════════════════════════════════════

# 探针核心发现:
#   A. 世界杯: 法国赛前10.9h·西班牙赛前5.2h (HHAD比HAD晚55min停调)
#   B. 芬兰超: 赛前3.0h (HAD/HHAD同步)
#   C. 🔥 赛后数据不消失 (法国11/11全有数据)
#   D. 决策: 不设赛前停采——样本量不足(2场世界杯)无法泛化·SCD Type 2去重零浪费

# 采集频率 (阈值升序·第一个命中即为当前分段)
COLLECT_SCHEDULE = [
    (6 * 3600,   15),       # 赛前 0~6h:   每 15min
    (24 * 3600,  60),       # 赛前 6~24h:  每 1h
    (48 * 3600,  2 * 60),   # 赛前 24~48h: 每 2h
    (72 * 3600,  6 * 60),   # 赛前 48~72h: 每 6h
]

# ⚠️ 必须与 COLLECT_SCHEDULE 最大阈值对齐
ACTIVE_WINDOW_BEFORE_KO_HOURS = 72

# 赛后: 不采集赔率·仅轮询赛果
POST_MATCH_RESULT_CHECK_INTERVAL = 30   # 每 30min 检查一次
POST_MATCH_RESULT_TIMEOUT_HOURS = 4     # 4h 后放弃

# 可靠性: 失败重试 + 指数退避
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 5              # 5 → 10 → 20s
RETRY_BACKOFF_MAX = 60

# 反爬: 赛前 ≤30min 强制 Playwright 优先 (requests 此时段易被 WAF)
HIGH_FREQ_WINDOW_SECONDS = 1800     # 赛前 30min


def get_collect_interval(seconds_to_ko: float) -> Optional[int]:
    """返回采集间隔(分钟)·赛后返回 None (不采集赔率)"""
    if seconds_to_ko < 0:
        return None
    for threshold_sec, interval_min in COLLECT_SCHEDULE:
        if seconds_to_ko <= threshold_sec:
            return interval_min
    return None  # 超出 72h 窗口


def _calc_seconds_to_ko(kickoff_str: str) -> float:
    """距开球秒数·正=赛前·负=赛后·兼容 aware/naive 时间字符串"""
    from datetime import datetime, timezone, timedelta
    CST = timezone(timedelta(hours=8))
    ko = datetime.fromisoformat(kickoff_str)
    if ko.tzinfo is None:
        ko = ko.replace(tzinfo=CST)
    return (ko - datetime.now(CST)).total_seconds()

# API 配置
JC_API_MATCH_LIST = \
    'https://webapi.sporttery.cn/gateway/uniform/football/getMatchListV1.qry'
JC_API_FIXED_BONUS = \
    'https://webapi.sporttery.cn/gateway/uniform/football/getFixedBonusV1.qry'
JC_PAGE_URL = 'https://www.lottery.gov.cn/jc/index.html'

# 请求配置
REQUEST_TIMEOUT = 15          # 秒
REQUEST_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Referer': 'https://www.lottery.gov.cn/jc/index.html',
}

# 绕过系统/环境代理 (竞彩/500.com 均境内站·代理会拦截或误路由·超时)
NO_PROXY = {'http': None, 'https': None}

# ═══════════════════════════════════════════════════════════
# 500.com XLS 下载 (Playwright·点击下载按钮)
# ═══════════════════════════════════════════════════════════
# 欧赔走 europe_xls.php POST (零浏览器)·亚盘/大小球/让球靠 Playwright 点击下载。

XLS_PAGE_URLS = {
    'asian':    'https://odds.500.com/fenxi/yazhi-{mid}.shtml',
    'totals':   'https://odds.500.com/fenxi/daxiao-{mid}.shtml',
    'handicap': 'https://odds.500.com/fenxi/rangqiu-{mid}.shtml',
}

XLS_DOWNLOAD_SELECTOR = 'a.tb_xiazai_btn.downpl'

EDGE_PATHS = [
    r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
    r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
]

XLS_OLE_MAGIC = b'\xd0\xcf\x11\xe0'
XLS_MIN_BYTES = 500
XLS_DOWNLOAD_TIMEOUT = 30

# POST 请求头 (Playwright 下载也用)
MARKET_POST_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
}

# Playwright 降级配置
PLAYWRIGHT_TIMEOUT = 30000    # 毫秒
PLAYWRIGHT_WAIT_AFTER = 3000  # 毫秒

# ═══════════════════════════════════════════════════════════
# 分析参数
# ═══════════════════════════════════════════════════════════

MIN_SAMPLES_PER_LEAGUE = 100   # N<100 的联赛不输出统计结论
MIN_SAMPLES_PER_SIGNAL = 50    # 单个信号子组的最小样本

# Bonferroni 校正 (仅联赛内)
BONFERRONI_BASE_ALPHA = 0.05

# 训练/测试按时序切分点
TRAIN_TEST_SPLIT_DATE = '2026-01-01'

# ═══════════════════════════════════════════════════════════
# 赔率列名映射 (各 pool_code → 扁平化列名)
# ═══════════════════════════════════════════════════════════

POOL_COLUMNS = {
    'HAD':  ['h_odds', 'd_odds', 'a_odds'],
    'HHAD': ['hhad_h', 'hhad_d', 'hhad_a', 'goal_line'],
    'TTG':  ['ttg_s0', 'ttg_s1', 'ttg_s2', 'ttg_s3',
             'ttg_s4', 'ttg_s5', 'ttg_s6', 'ttg_s7'],
    'HAFU': ['hafu_hh', 'hafu_hd', 'hafu_ha',
             'hafu_dh', 'hafu_dd', 'hafu_da',
             'hafu_ah', 'hafu_ad', 'hafu_aa'],
}

# HAFU 标签映射
HAFU_LABELS = {
    'hh': '胜-胜', 'hd': '胜-平', 'ha': '胜-负',
    'dh': '平-胜', 'dd': '平-平', 'da': '平-负',
    'ah': '负-胜', 'ad': '负-平', 'aa': '负-负',
}

# ═══════════════════════════════════════════════════════════
# nowscore (捷报比分) 数据接口
# ═══════════════════════════════════════════════════════════

NS_EURO_JS = 'https://1x2.nowscore.com/{mid}.js'
NS_ODDS_HTML = 'https://live.nowscore.com/odds/match/{mid}.htm'
NS_DISCOVER_PAGE = 'https://cp.nowscore.com/buy/jingcai.aspx?typeID=105&oddstype=2'

NS_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept-Language': 'zh-CN,zh;q=0.9',
    'Referer': 'https://cp.nowscore.com/',
}

NS_TIMEOUT = 15
NS_MAX_RETRIES = 3
NS_RETRY_BACKOFF = [2, 4, 8]  # 秒

# ═══════════════════════════════════════════════════════════
# 数据目录
# ═══════════════════════════════════════════════════════════

from pathlib import Path as _Path
DATA_DIR = str(_Path(__file__).parent / 'data')
DB_PATH = str(_Path(DATA_DIR) / 'jingcai.db')
SNAPSHOT_DIR = str(_Path(DATA_DIR) / 'snapshots')
PROBE_DIR = str(_Path(DATA_DIR) / 'probes')

# ═══════════════════════════════════════════════════════════
# 自检
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    tests = [
        ("世界杯", "core"),
        ("世界杯-1/4决赛", "core"),
        ("欧洲冠军联赛", "core"),
        ("英格兰超级联赛", "core"),
        ("英超", "core"),
        ("亚洲冠军联赛", "secondary"),
        ("日本职业联赛", "secondary"),
        ("日职", "secondary"),
        ("英格兰冠军联赛", "core"),  # 英冠=核心
        ("英甲", "reference"),
        ("澳超", "reference"),
        ("国际友谊赛", "reference"),
        ("", "reference"),
        ("未知XYZ联赛", "reference"),
    ]
    all_ok = True
    for name, expected in tests:
        result = classify_league(name)
        ok = '✅' if result == expected else '❌'
        if ok == '❌':
            all_ok = False
        print(f'{ok} "{name}" → {result} (expected: {expected})')

    print(f'\n{"ALL PASSED" if all_ok else "SOME FAILED"}')
    print(f'ACTIVE_WINDOW_BEFORE_KO_HOURS = {ACTIVE_WINDOW_BEFORE_KO_HOURS}')
    print(f'COLLECT_SCHEDULE = {COLLECT_SCHEDULE}')
    print(f'POST_MATCH_RESULT_TIMEOUT_HOURS = {POST_MATCH_RESULT_TIMEOUT_HOURS}')
    print(f'MAX_RETRIES = {MAX_RETRIES}')
    print(f'MIN_SAMPLES_PER_LEAGUE = {MIN_SAMPLES_PER_LEAGUE}')

    # 验证 get_collect_interval 分段逻辑
    print('\n── get_collect_interval 分段验证 ──')
    tests_ci = [
        (5 * 3600, 15, '赛前5h'),
        (10 * 3600, 60, '赛前10h'),
        (30 * 3600, 120, '赛前30h'),
        (60 * 3600, 360, '赛前60h'),
        (80 * 3600, None, '赛前80h (窗口外)'),
        (-1, None, '赛后 (不采集)'),
    ]
    all_ok_ci = True
    for secs, expected, label in tests_ci:
        result = get_collect_interval(secs)
        ok = '✅' if result == expected else '❌'
        if ok == '❌':
            all_ok_ci = False
        print(f'{ok} {label}: {result} (expected: {expected})')
    print(f'\n{"ALL PASSED" if all_ok_ci else "SOME FAILED"}')
