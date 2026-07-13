# -*- coding: utf-8 -*-
"""
500.com XLS 解析器 (亚盘 / 大小球 / 让球指数)

移植自世界杯预测模型 xls_reader_xlrd.py 的 parse_asian_handicap /
parse_totals / parse_handicap_index，保持列布局与配对逻辑不变。

输入: xlrd sheet 对象 (直连 .xls 的 sheet_by_index(0))
输出: dict，其中 'companies' 为逐公司原始行列表 (供逐行入库)。

欧赔不在此模块——jingcai.xls 保留 europe_xls.php + parse_euro_xls (带凯利列)。
"""
from collections import Counter, defaultdict
from typing import Dict, Any


# ═══════════════════════════════════════════════════════════
# 公司名打码还原 (500.com 对亚盘/大小球/让球硬打码·按固定清单映射)
# ═══════════════════════════════════════════════════════════
# 打码规律: 保留原长度·部分字符可见·其余替换为 '*' (如 威***→威廉希尔·*门→澳门)。
# 匹配: 长度相等 且 所有可见字符位一致 → 唯一命中则还原·否则保留打码原文。
# 清单为 500.com 固定显示顺序 (用户提供)。

CANONICAL_BOOKMAKERS = [
    '竞彩官方', '威廉希尔', '澳门', '立博', 'Bet365', 'Interwetten', '皇冠',
    '易胜博', '伟德', 'Bwin', 'Pinnacle平博', '10BET', 'Coral', '利记',
    'Unibet (优胜客)', 'SportingBet (博天堂)', 'IBCBET (沙巴)', 'Mansion88 (明升)',
    '香港马会', '12BET (壹貳博)', '888Starz', '大巨人', '必发', '18Bet', '1xBet',
    'Betsson', 'Intertops', 'Bet-at-home', 'Bet3000', 'Betflag',
    'Betsson Sportsbook', 'Betway(必威)', 'Boylesports', 'CoolBet',
    'Dafabet (大发)', 'Fonbet', 'Germania Sport', 'Hrvatska Lutrija',
    'Marathon(马博)', 'MeridianBet', 'Norway', 'Paddy Power', 'Sisal', 'Skybet',
    'Stanleybet', 'Tipico', 'Tipsport', 'TonyBet', 'Wewbet (盈禾)',
    'Winamax.com', '1Bet', '888Sport',
]


def unmask_bookmaker(masked: str) -> str:
    """
    打码公司名 → 真实名。按长度+可见字符位匹配 CANONICAL_BOOKMAKERS。
    唯一命中→真实名·无命中/多义→原样返回 (保留打码)。
    无 '*' 的名字(未打码)直接返回。
    """
    masked = str(masked).strip()
    if not masked or '*' not in masked:
        return masked
    candidates = [
        real for real in CANONICAL_BOOKMAKERS
        if len(real) == len(masked)
        and all(mc == '*' or mc == rc for mc, rc in zip(masked, real))
    ]
    return candidates[0] if len(candidates) == 1 else masked


# ═══════════════════════════════════════════════════════════
# 文字盘口解析 (独立函数·亚盘复用)
# ═══════════════════════════════════════════════════════════

def parse_line(s) -> float:
    """
    解析盘口文字 → 数值。支持 '平手/半球 升' 格式与数值直传。
    受让方(下盘)返回负数。无法识别返回 0。
    """
    s = str(s).strip()
    # 剥离升降后缀
    if '升' in s:
        s = s.replace('升', '').strip()
    elif '降' in s:
        s = s.replace('降', '').strip()

    # 数值直传 (avg 行是数值)
    try:
        return float(s)
    except (ValueError, TypeError):
        pass

    line_map = {
        '平手': 0.0,
        '平手/半球': 0.25, '平手／半球': 0.25,
        '半球': 0.5,
        '半球/一球': 0.75, '半球／一球': 0.75,
        '一球': 1.0,
        '一球/球半': 1.25, '一球／球半': 1.25,
        '球半': 1.5,
        '球半/两球': 1.75, '球半／两球': 1.75,
        '两球': 2.0,
        '两球/两球半': 2.25, '两球／两球半': 2.25,
        '两球半': 2.5,
        '两球半/三球': 2.75, '两球半／三球': 2.75,
        '三球': 3.0,
        '三球/三球半': 3.25, '三球／三球半': 3.25,
        '三球半': 3.5,
        '三球半/四球': 3.75, '三球半／四球': 3.75,
        '四球': 4.0,
        '四球/四球半': 4.25, '四球／四球半': 4.25,
        '四球半': 4.5,
        # 受让方(下盘)→负数
        '受平手/半球': -0.25, '受平手／半球': -0.25,
        '受半球': -0.5,
        '受半球/一球': -0.75, '受半球／一球': -0.75,
        '受一球': -1.0,
        '受一球/球半': -1.25, '受一球／球半': -1.25,
        '受球半': -1.5,
        '受球半/两球': -1.75, '受球半／两球': -1.75,
        '受两球': -2.0,
        '受两球/两球半': -2.25, '受两球／两球半': -2.25,
        '受两球半': -2.5,
        '受两球半/三球': -2.75, '受两球半／三球': -2.75,
        '受三球': -3.0,
        '受三球/三球半': -3.25, '受三球／三球半': -3.25,
        '受三球半': -3.5,
    }
    return line_map.get(s, 0)


# ═══════════════════════════════════════════════════════════
# 亚盘
# ═══════════════════════════════════════════════════════════

def parse_asian_handicap(sheet) -> Dict[str, Any]:
    """
    解析亚盘。结构:
      0 表头 · 1 子表头 · 2 平均值 · 3 最高值 · 4 最低值 · 5+ 各公司
      列: 0公司 1即时主水 2即时盘 3即时客水 4变化时间 5初盘主水 6初盘盘 7初盘客水 8初始时间
    """
    result = {'companies': [], 'summary': {}, 'row_count': sheet.nrows}

    if sheet.nrows > 2:
        result['summary']['avg'] = {
            'instant_water_home': str(sheet.cell_value(2, 1)),
            'instant_line': str(sheet.cell_value(2, 2)),
            'instant_water_away': str(sheet.cell_value(2, 3)),
            'init_water_home': str(sheet.cell_value(2, 5)),
            'init_line': str(sheet.cell_value(2, 6)),
            'init_water_away': str(sheet.cell_value(2, 7)),
        }

    for i in range(5, sheet.nrows):
        cells = [str(sheet.cell_value(i, c)) for c in range(min(9, sheet.ncols))]
        name = cells[0].strip()
        if not name or name in ['平均值', '最高值', '最低值']:
            continue
        result['companies'].append({
            'name': name,
            'instant_water_home': cells[1] if len(cells) > 1 else '',
            'instant_line': cells[2] if len(cells) > 2 else '',
            'instant_water_away': cells[3] if len(cells) > 3 else '',
            'change_time': cells[4] if len(cells) > 4 else '',
            'init_water_home': cells[5] if len(cells) > 5 else '',
            'init_line': cells[6] if len(cells) > 6 else '',
            'init_water_away': cells[7] if len(cells) > 7 else '',
            'init_time': cells[8] if len(cells) > 8 else '',
        })

    # 盘口众数 + 方向 (聚合摘要·供查询参考)
    lines_init, lines_inst, direction_tags = [], [], []
    for comp in result['companies']:
        il = parse_line(comp.get('init_line', ''))
        cl = parse_line(comp.get('instant_line', ''))
        lines_init.append(il)
        lines_inst.append(cl)
        cl_str = str(comp.get('instant_line', ''))
        if cl != 0 and il != 0:
            if abs(cl) > abs(il):
                direction_tags.append('up')
            elif abs(cl) < abs(il):
                direction_tags.append('down')
        elif '升' in cl_str:
            direction_tags.append('up')
        elif '降' in cl_str:
            direction_tags.append('down')

    init_counter = Counter(lines_init)
    inst_counter = Counter(lines_inst)
    init_line_val = init_counter.most_common(1)[0][0] if init_counter else 0
    inst_line_val = inst_counter.most_common(1)[0][0] if inst_counter else 0

    total = len(result['companies'])
    min_dir = max(3, total * 0.25)
    dir_counter = Counter(direction_tags)
    most_dir = 'stable'
    if dir_counter:
        top_dir, top_count = dir_counter.most_common(1)[0]
        if top_count >= min_dir:
            most_dir = top_dir

    result['line_analysis'] = {
        'init_line': init_line_val,
        'instant_line': inst_line_val,
        'change': round(abs(inst_line_val) - abs(init_line_val), 3),
        'direction': most_dir,
    }
    return result


# ═══════════════════════════════════════════════════════════
# 大小球
# ═══════════════════════════════════════════════════════════

def parse_totals(sheet) -> Dict[str, Any]:
    """
    解析大小球。结构同亚盘。
      列: 0公司 1即时大 2即时盘 3即时小 5初盘大 6初盘盘 7初盘小
    """
    result = {'companies': [], 'summary': {}, 'row_count': sheet.nrows}

    if sheet.nrows > 2:
        result['summary']['avg'] = {
            'instant_over_water': str(sheet.cell_value(2, 1)),
            'instant_line': str(sheet.cell_value(2, 2)),
            'instant_under_water': str(sheet.cell_value(2, 3)),
            'init_over_water': str(sheet.cell_value(2, 5)),
            'init_line': str(sheet.cell_value(2, 6)),
            'init_under_water': str(sheet.cell_value(2, 7)),
        }

    for i in range(5, sheet.nrows):
        cells = [str(sheet.cell_value(i, c)) for c in range(min(9, sheet.ncols))]
        name = cells[0].strip()
        if not name or name in ['平均值', '最高值', '最低值']:
            continue
        result['companies'].append({
            'name': name,
            'instant_over': cells[1] if len(cells) > 1 else '',
            'instant_line': cells[2] if len(cells) > 2 else '',
            'instant_under': cells[3] if len(cells) > 3 else '',
            'init_over': cells[5] if len(cells) > 5 else '',
            'init_line': cells[6] if len(cells) > 6 else '',
            'init_under': cells[7] if len(cells) > 7 else '',
        })

    avg = result['summary'].get('avg', {})
    init_line_str = avg.get('init_line', '2.5')
    inst_line_str = avg.get('instant_line', '2.5')
    try:
        init_val = float(init_line_str.replace(' ', '').replace('球', '').split('/')[0]) if init_line_str else 2.5
    except (ValueError, AttributeError):
        init_val = 2.5
    try:
        inst_val = float(inst_line_str.replace(' ', '').replace('球', '').split('/')[0]) if inst_line_str else 2.5
    except (ValueError, AttributeError):
        inst_val = 2.5

    result['line_analysis'] = {
        'init_line': init_val,
        'instant_line': inst_val,
        'change': round(inst_val - init_val, 3),
        'direction': 'up' if inst_val > init_val else ('down' if inst_val < init_val else 'stable'),
    }
    return result


# ═══════════════════════════════════════════════════════════
# 让球指数 (双格式·同公司多档位)
# ═══════════════════════════════════════════════════════════

def parse_handicap_index(sheet) -> Dict[str, Any]:
    """
    解析让球指数·"左右结构"sheet。

    新格式 (POST /fenxi1/rangqiu_xls.php·2026-07-13):
      每公司2行交替 — 初盘行 + 即时行。
      初盘行: 0公司 1初盘胜赔 2-4初盘胜/平/负 5-7初盘概率 8初盘返还率 9-11初盘凯利
      即时行: 0公司 1让球档位 2-4即时胜/平/负 5-7即时概率 8即时返还率 9-11即时凯利

    旧格式 (Playwright下载·已废弃):
      22列一行(一公司一档位)·初盘即时并列。

    companies[] 为逐 (公司,档位) 原始行·可直接逐行入库。
    """
    def g(r, c):
        return str(sheet.cell_value(r, c)) if c < sheet.ncols else ''

    result = {'companies': [], 'row_count': sheet.nrows, 'lines_available': []}

    # 新格式检测: 12列 → 每公司2行交替 (初盘行+即时行)
    if sheet.ncols <= 13:
        r = 2  # 跳过 R0-R1 (header rows)
        while r + 1 < sheet.nrows:
            name_init = g(r, 0).strip()
            name_inst = g(r + 1, 0).strip()
            line = g(r + 1, 1).strip()   # 让球档位 (从即时行取)

            # 优先用非'0'的公司名
            name = name_inst if name_inst and name_inst != '0' else name_init
            name = name if name and name != '0' else '0'

            if not line:
                r += 2
                continue

            result['companies'].append({
                'name': name,
                'line': line,
                # 初盘数据 (r)
                'init_win_odds': g(r, 2), 'init_draw_odds': g(r, 3), 'init_lose_odds': g(r, 4),
                'init_win_prob': g(r, 5), 'init_draw_prob': g(r, 6), 'init_lose_prob': g(r, 7),
                'init_return_rate': g(r, 8),
                # 即时数据 (r+1)
                'win_odds': g(r + 1, 2), 'draw_odds': g(r + 1, 3), 'lose_odds': g(r + 1, 4),
                'win_prob': g(r + 1, 5), 'draw_prob': g(r + 1, 6), 'lose_prob': g(r + 1, 7),
                'return_rate': g(r + 1, 8),
            })
            if line and line not in result['lines_available']:
                result['lines_available'].append(line)
            r += 2
    else:
        # 旧格式 (22列·Playwright下载·已废弃·保留兼容)
        for r in range(2, sheet.nrows):
            name = g(r, 0).strip()
            line = g(r, 1).strip()
            if not name or name in ('最高值', '最低值', '平均值', '离散值', ''):
                continue
            result['companies'].append({
                'name': name,
                'line': line,
                'init_win_odds': g(r, 2), 'init_draw_odds': g(r, 3), 'init_lose_odds': g(r, 4),
                'init_win_prob': g(r, 5), 'init_draw_prob': g(r, 6), 'init_lose_prob': g(r, 7),
                'init_return_rate': g(r, 8),
                'win_odds': g(r, 12), 'draw_odds': g(r, 13), 'lose_odds': g(r, 14),
                'win_prob': g(r, 15), 'draw_prob': g(r, 16), 'lose_prob': g(r, 17),
                'return_rate': g(r, 18),
            })
            if line and line not in result['lines_available']:
                result['lines_available'].append(line)

    # 逐行入库前的完整性断言: 有名公司同档位不应重复 (500.com XLS 将部分公司名伪装为'0'→跳过)
    named = [(c['name'], c['line']) for c in result['companies'] if c['name'] != '0']
    assert len(named) == len(set(named)), \
        f'让球指数出现重复(公司,档位): {[k for k in named if named.count(k) > 1][:3]}'

    # 按档位分组统计 (聚合参考)
    by_line = defaultdict(list)
    for comp in result['companies']:
        by_line[comp['line']].append(comp)
    result['by_line'] = {}
    for line, comps in by_line.items():
        win_probs = []
        for c in comps:
            try:
                win_probs.append(float(c['win_prob'].replace('%', '')))
            except (ValueError, AttributeError):
                pass
        result['by_line'][line] = {
            'count': len(comps),
            'avg_win_prob': round(sum(win_probs) / len(win_probs), 2) if win_probs else None,
        }

    # 主让球档位: 优先 -2.0, 否则绝对值最小
    if result['lines_available']:
        lines_float = []
        for l in result['lines_available']:
            try:
                lines_float.append((abs(float(l)), float(l)))
            except ValueError:
                pass
        if lines_float:
            exact = [lf for lf in lines_float if lf[1] == -2.0]
            if exact:
                result['primary_line'] = '-2.0'
            else:
                lines_float.sort()
                result['primary_line'] = str(lines_float[0][1])

    return result
