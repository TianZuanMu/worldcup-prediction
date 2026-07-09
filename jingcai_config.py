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
# 采集 & 调度
# ═══════════════════════════════════════════════════════════

# 探针未产出前的保守默认值 (分钟):
#   开球前多少分钟竞彩停止调赔·之后采集到的是重复数据
#   探针完成后用 probe_summary.json 中的实测值替换
PRE_KO_CUTOFF_MINUTES = 10

# 动态采集间隔 (分钟)
COLLECT_INTERVALS = {
    'far':    30,   # 距开球 > 6h
    'mid':    15,   # 距开球 2h ~ 6h
    'near':    5,   # 距开球 0 ~ 2h
    'cutoff':  0,   # 距开球 < PRE_KO_CUTOFF_MINUTES → 停止
}

# 活跃比赛窗口 (仍接受采集的比赛范围)
ACTIVE_WINDOW_BEFORE_KO_HOURS = 72   # 赛前 72h 开始采集
ACTIVE_WINDOW_AFTER_KO_MINUTES = 0   # 赛后立即停止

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
# 数据目录
# ═══════════════════════════════════════════════════════════

DATA_DIR = 'jingcai_data'
DB_PATH = f'{DATA_DIR}/jingcai.db'
SNAPSHOT_DIR = f'{DATA_DIR}/snapshots'
PROBE_DIR = f'{DATA_DIR}/probes'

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
    print(f'PRE_KO_CUTOFF_MINUTES = {PRE_KO_CUTOFF_MINUTES}')
    print(f'MIN_SAMPLES_PER_LEAGUE = {MIN_SAMPLES_PER_LEAGUE}')
