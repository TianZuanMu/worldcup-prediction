# -*- coding: utf-8 -*-
"""
nowscore (捷报比分) 数据获取器 · V4.9 🆕
替代500.com XLS下载 · 纯GET请求 · 零Playwright

端点:
  欧赔: https://1x2.nowscore.com/{nowscore_id}.js
  亚盘+大小球: https://live.nowscore.com/odds/match/{nowscore_id}.htm

输出: 等价于 xls_reader_xlrd 解析XLS后的数据结构
"""

import re, json, hashlib, time, os
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field

import requests
from bs4 import BeautifulSoup

# ═══════════════════════════════════════════════════════════
# 配置
# ═══════════════════════════════════════════════════════════

XLS_DIR = Path(r'D:')
NOWSCORE_JSON_DIR = Path(r'D:')  # 与XLS同目录·方便xls_reader查找
MAX_VERSIONS = 20  # 最大保留版本数

HEADERS_NOWSCORE = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept-Language': 'zh-CN,zh;q=0.9',
    'Referer': 'https://live.nowscore.com/',
}

# ═══════════════════════════════════════════════════════════
# 公司名映射 (nowscore缩写 → 标准全名) · 182条
# ═══════════════════════════════════════════════════════════

NOWSCORE_NAME_MAP = {
    '10': '10BET',
    '12': '12BET (壹贰博)',
    '18': '18Bet',
    '1Be': '1Bet',
    '1x': '1xBet',
    '1xBi': '1xBet',
    '888Sp': '888Sport',
    '888': '888Starz',
    '888spor': '888Sport',
    '36': 'Bet365',
    'bet-at-h': 'Bet-at-home',
    'Bet300': 'Bet3000',
    'BetVi': '伟德',
    'Betfla': 'Betflag',
    'Betsso': 'Betsson',
    'Betwa': 'Betway(必威)',
    'Boyle': 'Boylesports',
    'Bwi': 'Bwin',
    'CoolB': 'CoolBet',
    'Cora': 'Coral',
    'Crow': '皇冠',
    'Dafa': 'Dafabet (大发)',
    '易': '易胜博',
    'Fonb': 'Fonbet',
    'Germa': 'Germania Sport',
    '香港马': '香港马会',
    'Hrvat': 'Hrvatska Lutrija',
    'IBC': 'IBCBET (沙巴)',
    'Intertop': 'Intertops',
    'Interwet': 'Interwetten',
    '立': 'Ladbrokes',
    '竞彩官': '竞彩官方',
    '澳': '澳门',
    '明': 'Mansion88 (明升)',
    'Marat': 'Marathon(马博)',
    'Marathonb俄': 'Marathon(马博)',
    'Marathon.r': 'Marathon(马博)',
    'Merid': 'MeridianBet',
    'Norw': 'Norway',
    'Paddy': 'Paddy Power',
    '平': 'Pinnacle平博',
    '利': '利记',
    'Sisa': 'Sisal',
    'Skyb': 'Skybet',
    '博天': 'SportingBet (博天堂)',
    'Stanl': 'Stanleybet',
    'Tipic': 'Tipico',
    'Tipsp': 'Tipsport',
    'Tipsport斯洛': 'Tipsport',
    'Tony': 'TonyBet',
    'Unibet': 'Unibet (优胜客)',
    '伟': '伟德',
    '盈': 'Wewbet (盈禾)',
    '威': 'William Hill',
    'Winam': 'Winamax.com',
    'sky*(英国)': 'Skybet',
    # 扩展映射 (非锚点公司·用于共识统计)
    '20Be*': '20Bet',
    '22Be*': '22Bet',
    '4rabe*': '4rabet',
    'Admiralbe*': 'Admiralbet IT',
    'All Britis': 'All British Casino',
    'Amonbe*': 'Amonbet',
    'BC.Gam*': 'BC.Game',
    'Bater*': 'Batery',
    'BeOnBe*': 'BeOnBet',
    'Bet Sensat': 'Bet Sensation',
    'Bet2*': 'Bet25',
    'Bet9j* (尼日': 'Bet9ja',
    'BetAndYo*': 'BetAndYou',
    'BetInA*': 'BetInAsia',
    'BetK*': 'BetKing',
    'BetMG*': 'BetMGM',
    'BetPla*': 'BetPlay',
    'BetReb*': 'BetRebels',
    'BetSo*': 'BetSonic',
    'Be*UK': 'BetUK',
    'Betan*': 'Betano',
    'Betb*': 'Betboro',
    'Betc*(俄罗斯)': 'Betcity',
    'Betfai*(英国': 'Betfair',
    'Betfair AU': 'Betfair AUS',
    'Betfair Ex': 'Betfair Exchange',
    'Betfair S*': 'Betfair SB',
    'Betibe*': 'Betibet',
    'Betlabe* E': 'Betlabel ES',
    'Betonl*': 'Betonline',
    'Betov*': 'Betovo',
    'Boomerang-': 'Boomerang-bet',
    'Bov*': 'Bovada',
    'CMD*.com': 'CMD368.com',
    'Campobe*': 'Campobet',
    'Casumo Spo': 'Casumo Sport',
    'Cloudbe*': 'Cloudbet',
    'Com*': 'ComeOn',
    'Cosmobe*': 'Cosmobet',
    'Dansk Tips': 'Dansk Tipstjeneste',
    'Denm*(丹麦)': 'Denmark',
    'DraftKing*': 'DraftKings',
    'Efbe*(马耳他)': 'Efbet',
    'Euro*.it(意': 'Eurobet.it',
    'FEZ*': 'FEZbet',
    'Fairpar*': 'Fairpari',
    'Fand*': 'Fanduel',
    'Fav*': 'FavBet',
    'Freshbe*': 'Freshbet',
    'GGBE*': 'GGBET',
    'GGBe*.ua(乌': 'GGBet.ua',
    'Gold*(马耳它)': 'GoldBet',
    'Goldenbe*': 'Goldenbet',
    'Goldenplay': 'Goldenplay',
    'Goldzin*': 'Goldzino',
    'Granawi*': 'Granawin',
    'Igobe*': 'Igobet',
    'Ivibe*': 'Ivibet',
    'Jackbi*': 'Jackbit',
    'LSbe*': 'LSbet',
    'Ladbro*.au': 'Ladbrokes.au',
    'Ladbro*.be': 'Ladbrokes.be',
    'Leove*': 'Leovegas',
    'Liga Sta*': 'Liga Stavok',
    'Luc*.es': 'Luckia.es',
    'Lunube*': 'Lunubet',
    'Matchb*(安提': 'Matchbook',
    'Megapar*': 'Megapari',
    'Melbe*': 'Melbet',
    'Most*': 'Mostbet',
    'Mozz*': 'Mozzart',
    'Mystak*': 'Mystake',
    'N1 BE*': 'N1 BET',
    'N1BE*.de(德': 'N1BET.de',
    'N1BE*.it(意': 'N1BET.it',
    'N1BE*.se(瑞': 'N1BET.se',
    'Net*.fr': 'Netbet.fr',
    'Net*.it': 'Netbet.it',
    'Nine Casin': 'Nine Casino',
    'Oscarspi*': 'Oscarspin',
    'PA*.es': 'PAF.es',
    'PariMa*(俄罗': 'PariMatch',
    'Parions*': 'Parionsweb',
    'Paripes*': 'Paripesa',
    'Paripes* E': 'Paripesa Europe',
    'Pin-U*': 'Pin-Up',
    'PlanetWin*': 'PlanetWin365',
    'Powbe*': 'Powbet',
    'Rainbe*': 'Rainbe',
    'Rocketpla*': 'Rocketplay',
    'Rodeoslot': 'Rodeoslot',
    'Roobe*': 'Roobet',
    'Roosterbe*': 'Roosterbet',
    'Spinaur*': 'Spinaura',
    'Spingrann*': 'Spingranny',
    'Sports*.co': 'Sportsbet.com.au',
    'Sporty*': 'SportyBet',
    'Stak*': 'Stake',
    'Stoixi*(希腊': 'Stoiximan',
    'Svenska S*': 'Svenska Spel',
    'Ta*.co.nz': 'Tab.co.nz',
    'ToonieBe*': 'ToonieBet',
    'Uni*.se(瑞典': 'Unibet.se',
    'VBe*(库拉索)': 'VBet',
    'Vavad*': 'Vavad',
    'Vbe*(加拿大)': 'Vbet.CAN',
    'Vbe*(乌克兰)': 'Vbet.UKR',
    'Vbe*(法国)': 'Vbet.fr',
    'Veikk*(芬兰)': 'Veikkaus',
    'Velobe*': 'Velobet',
    'WPla*': 'WPlay',
    'WinWi*': 'WinWin',
    'Wina*.com': 'Winamax',
    'Wina*.fr': 'Winamax.fr',
    'Winba*': 'Winbay',
    'Winlin*.ru': 'Winline.ru',
    'Winline*': 'WinlineBet',
    'Winner*': 'Winnerz',
    'Winspiri*': 'Winspirit',
    'Wonac*': 'Wonaco',
    'idda*(土耳其)': 'iddaa',
    'novi*': 'novibet',
    'pris*(俄罗斯)': 'prism',
    'spinbette*': 'spinbetter',
    'Фонбе*': 'Фонбет',
}

# 锚点公司关键词 (V4.7.1庄家分歧检测用)
ANCHOR_KEYWORDS = {
    'ladbrokes': ['立博', 'Ladbrokes'],
    'william_hill': ['威廉希尔', 'William Hill'],
    'wellbet': ['伟德', '韦德'],
    'macau': ['澳门', '澳彩', '澳*'],
    'jingcai': ['竞彩官方', '竞彩'],
}


def map_company_name(nowscore_cn: str) -> str:
    """将nowscore中文缩写映射为标准全名"""
    # 精确匹配
    if nowscore_cn in NOWSCORE_NAME_MAP:
        return NOWSCORE_NAME_MAP[nowscore_cn]
    # 前缀匹配 (去除末尾通配符的匹配)
    for cn_key, full_name in NOWSCORE_NAME_MAP.items():
        clean_key = cn_key.rstrip('*')
        if clean_key and nowscore_cn.startswith(clean_key):
            return full_name
    # 兜底: 返回原名
    return nowscore_cn


# ═══════════════════════════════════════════════════════════
# 数据获取
# ═══════════════════════════════════════════════════════════

def fetch_european_odds(nowscore_id: str) -> dict:
    """
    获取欧赔数据 → 等价于 parse_european_odds() 输出

    URL: https://1x2.nowscore.com/{nowscore_id}.js
    """
    url = f'https://1x2.nowscore.com/{nowscore_id}.js'
    r = requests.get(url, headers=HEADERS_NOWSCORE, timeout=30)
    r.encoding = 'utf-8'

    # 提取 Array 内容
    m = re.search(r'var game=Array\((.*?)\);', r.text, re.DOTALL)
    if not m:
        return {'error': '无法解析JS数据', 'bookmakers': [], 'summary': {}, 'stats': {}}

    items = re.findall(r'"([^"]*)"', m.group(1))

    bookmakers = []
    win_changes, draw_changes, lose_changes = [], [], []
    win_down, win_up = 0, 0

    # 聚合值
    init_wins, init_draws, init_loses = [], [], []
    now_wins, now_draws, now_loses = [], [], []

    for item in items:
        parts = item.split('|')
        if len(parts) < 20:
            continue

        try:
            company_cn = parts[21] if len(parts) > 21 else parts[2]
            company_name = map_company_name(company_cn)

            init_win = float(parts[3])
            init_draw = float(parts[4])
            init_lose = float(parts[5])
            now_win = float(parts[10])
            now_draw = float(parts[11])
            now_lose = float(parts[12])

            win_chg = ((now_win - init_win) / init_win * 100) if init_win else 0
            draw_chg = ((now_draw - init_draw) / init_draw * 100) if init_draw else 0
            lose_chg = ((now_lose - init_lose) / init_lose * 100) if init_lose else 0

            bm = {
                'name': company_name,
                'init_win': init_win, 'init_draw': init_draw, 'init_lose': init_lose,
                'now_win': now_win, 'now_draw': now_draw, 'now_lose': now_lose,
                'win_change': win_chg, 'draw_change': draw_chg, 'lose_change': lose_chg,
            }
            bookmakers.append(bm)

            win_changes.append(win_chg)
            draw_changes.append(draw_chg)
            lose_changes.append(lose_chg)
            if win_chg < -0.5: win_down += 1
            elif win_chg > 0.5: win_up += 1

            init_wins.append(init_win)
            init_draws.append(init_draw)
            init_loses.append(init_lose)
            now_wins.append(now_win)
            now_draws.append(now_draw)
            now_loses.append(now_lose)
        except (ValueError, IndexError):
            continue

    if not bookmakers:
        return {'error': '无有效赔率数据', 'bookmakers': [], 'summary': {}, 'stats': {}}

    # 聚合统计
    inst_win = sum(now_wins)/len(now_wins)
    inst_draw = sum(now_draws)/len(now_draws)
    inst_lose = sum(now_loses)/len(now_loses)
    # 隐含概率 (去 vig, 归一化)
    total_imp = 1/inst_win + 1/inst_draw + 1/inst_lose
    prob_win = round((1/inst_win)/total_imp*100, 1)
    prob_draw = round((1/inst_draw)/total_imp*100, 1)
    prob_lose = round((1/inst_lose)/total_imp*100, 1)

    summary = {
        'max': {
            'win': max(now_wins), 'draw': max(now_draws), 'lose': max(now_loses),
            'win_prob': str(round((1/max(now_wins))/total_imp*100, 1))+'%',
        },
        'min': {
            'win': min(now_wins), 'draw': min(now_draws), 'lose': min(now_loses),
            'win_prob': str(round((1/min(now_wins))/total_imp*100, 1))+'%',
        },
        'initial': {
            'win': sum(init_wins)/len(init_wins),
            'draw': sum(init_draws)/len(init_draws),
            'lose': sum(init_loses)/len(init_loses),
        },
        'instant': {
            'win': inst_win, 'draw': inst_draw, 'lose': inst_lose,
            'win_prob': f'{prob_win}%', 'draw_prob': f'{prob_draw}%', 'lose_prob': f'{prob_lose}%',
        },
    }

    win_chg_val = sum(win_changes)/len(win_changes)
    draw_chg_val = sum(draw_changes)/len(draw_changes)
    lose_chg_val = sum(lose_changes)/len(lose_changes)
    stats = {
        'win_chg_avg': win_chg_val, 'win_avg_change': win_chg_val,
        'draw_chg_avg': draw_chg_val, 'draw_avg_change': draw_chg_val,
        'lose_chg_avg': lose_chg_val, 'lose_avg_change': lose_chg_val,
        'win_down_count': win_down,
        'win_up_count': win_up,
    }

    return {
        'bookmakers': bookmakers,
        'summary': summary,
        'stats': stats,
        'total_companies': len(bookmakers),
    }


def _parse_line_text(text: str) -> float:
    """盘口文本→数值"""
    text = text.strip()
    mapping = {
        '平手': 0, '平/半': 0.25, '平手/半球': 0.25,
        '半球': 0.5, '半/一': 0.75, '半球/一球': 0.75,
        '一球': 1.0, '一/半': 1.25, '一球/球半': 1.25,
        '球半': 1.5, '球半/两': 1.75, '球半/两球': 1.75,
        '两球': 2.0, '两/半': 2.25, '两球/两球半': 2.25,
        '两球半': 2.5, '两半/三': 2.75, '两球半/三球': 2.75,
        '三球': 3.0, '三/半': 3.25, '三球/三球半': 3.25,
        '三球半': 3.5, '三半/四': 3.75, '三球半/四球': 3.75,
        '四球': 4.0,
    }
    # 先尝试直接转数字
    try:
        return float(text)
    except ValueError:
        pass
    # 再查映射表
    cleaned = text.replace(' ', '').replace('\t', '')
    if cleaned in mapping:
        return mapping[cleaned]
    # 接收让球 (如 "受平/半" → -0.25, "受半球" → -0.5)
    if '受' in cleaned:
        base = cleaned.replace('受', '')
        if base in mapping:
            return -mapping[base]
    # 无法解析
    return 0.0


def fetch_asian_totals(nowscore_id: str) -> dict:
    """
    获取亚盘+大小球数据 → 等价于 parse_asian_handicap() + parse_totals() 输出

    URL: https://live.nowscore.com/odds/match/{nowscore_id}.htm
    """
    url = f'https://live.nowscore.com/odds/match/{nowscore_id}.htm'
    r = requests.get(url, headers=HEADERS_NOWSCORE, timeout=30)
    r.encoding = 'utf-8'

    soup = BeautifulSoup(r.text, 'html.parser')
    table = soup.find('table', class_='oddstablebox')

    if not table:
        return {'error': '未找到赔率表格', 'asian': {'companies': []}, 'totals': {'companies': []}}

    asian_companies = []
    totals_companies = []

    asian_init_lines = []
    asian_instant_lines = []
    totals_init_lines = []
    totals_instant_lines = []

    for tr in table.find_all('tr')[1:]:  # Skip header
        cells = tr.find_all('td')
        if len(cells) < 19:
            continue

        # 公司名
        name_el = cells[0].find('span', class_='cpy')
        company_cn = name_el.get_text(strip=True) if name_el else cells[0].get_text(strip=True)
        company_name = map_company_name(company_cn)

        texts = [c.get_text(strip=True) for c in cells]

        # 跳过汇总行
        if company_cn in ('最大值', '最小值'):
            continue

        # 亚盘 (col 1-6)
        try:
            asian = {
                'company': company_name,
                'init_water_home': texts[1],
                'init_line': _parse_line_text(texts[2]),
                'init_water_away': texts[3],
                'instant_water_home': texts[4],
                'instant_line': _parse_line_text(texts[5]),
                'instant_water_away': texts[6],
            }
            asian_companies.append(asian)
            asian_init_lines.append(asian['init_line'])
            asian_instant_lines.append(asian['instant_line'])
        except (ValueError, IndexError):
            pass

        # 大小球 (col 13-18)
        try:
            totals = {
                'company': company_name,
                'init_over': texts[13],
                'init_line': _parse_line_text(texts[14]),
                'init_under': texts[15],
                'instant_over': texts[16],
                'instant_line': _parse_line_text(texts[17]),
                'instant_under': texts[18],
            }
            totals_companies.append(totals)
            totals_init_lines.append(totals['init_line'])
            totals_instant_lines.append(totals['instant_line'])
        except (ValueError, IndexError):
            pass

    # 计算聚合
    def _avg_or_zero(lst):
        return sum(lst) / len(lst) if lst else 0.0

    asian_init_avg = _avg_or_zero(asian_init_lines)
    asian_now_avg = _avg_or_zero(asian_instant_lines)
    asian_change = asian_now_avg - asian_init_avg

    totals_init_avg = _avg_or_zero(totals_init_lines)
    totals_now_avg = _avg_or_zero(totals_instant_lines)
    totals_change = totals_now_avg - totals_init_avg

    def _direction(change):
        if change > 0.05: return 'up'
        if change < -0.05: return 'down'
        return 'stable'

    asian_result = {
        'companies': asian_companies,
        'summary': {
            'avg': {
                'init_line': asian_init_avg,
                'instant_line': asian_now_avg,
            }
        },
        'line_analysis': {
            'init_line': asian_init_avg,
            'instant_line': asian_now_avg,
            'change': asian_change,
            'direction': _direction(asian_change),
        }
    }

    totals_result = {
        'companies': totals_companies,
        'summary': {
            'avg': {
                'init_line': totals_init_avg,
                'instant_line': totals_now_avg,
            }
        },
        'line_analysis': {
            'init_line': totals_init_avg,
            'instant_line': totals_now_avg,
            'change': totals_change,
            'direction': _direction(totals_change),
        }
    }

    return {
        'asian': asian_result,
        'totals': totals_result,
    }


def fetch_all(match_name: str, nowscore_id: str) -> Dict[str, dict]:
    """
    获取全部数据 + 保存为JSON版本 (兼容xls_reader_xlrd)

    返回: {'european': {...}, 'asian': {...}, 'totals': {...}}
    """
    result = {'match_name': match_name, 'fetched_at': datetime.now().isoformat()}

    # 1. 欧赔
    try:
        euro = fetch_european_odds(nowscore_id)
        result['european'] = euro
    except Exception as e:
        result['european'] = {'error': str(e), 'bookmakers': []}

    # 2. 亚盘+大小球
    try:
        at_data = fetch_asian_totals(nowscore_id)
        result['asian'] = at_data.get('asian', {})
        result['totals'] = at_data.get('totals', {})
    except Exception as e:
        result['asian'] = {'error': str(e), 'companies': []}
        result['totals'] = {'error': str(e), 'companies': []}

    # 3. 保存版本
    _save_version(match_name, result)

    return result


def _save_version(match_name: str, data: dict):
    """保存JSON版本·自动轮转·MD5去重"""
    suffix_map = {
        'european': '(世界杯)欧洲数据',
        'asian': '(亚盘)',
        'totals': '(大小)',
    }

    saved = 0
    for key, suffix in suffix_map.items():
        if key not in data or 'error' in data.get(key, {}):
            continue

        base_name = f'{match_name}{suffix}'
        json_data = json.dumps(data[key], ensure_ascii=False, indent=2)
        new_hash = hashlib.md5(json_data.encode()).hexdigest()

        # 检查是否需要保存 (与最新版对比)
        base_file = XLS_DIR / f'{base_name}.nowscore.json'
        if base_file.exists():
            existing = json.loads(base_file.read_text(encoding='utf-8'))
            if isinstance(existing, dict):
                old_hash = hashlib.md5(json.dumps(existing, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
                if old_hash == new_hash:
                    continue  # 内容未变·跳过

        # 轮转旧版本
        _rotate_versions(base_name)

        # 保存新版
        base_file.write_text(json_data, encoding='utf-8')
        saved += 1


def _rotate_versions(base_name: str):
    """轮转版本文件: (N) → (N+1), 超过MAX_VERSIONS删除最旧"""
    base = XLS_DIR / f'{base_name}.nowscore.json'
    if not base.exists():
        return

    # 找到所有现有版本
    existing = sorted(
        XLS_DIR.glob(f'{base_name} (*).nowscore.json'),
        key=lambda p: int(re.search(r'\((\d+)\)', p.stem).group(1)) if re.search(r'\((\d+)\)', p.stem) else 0,
        reverse=True
    )

    # 超过上限·删除最旧
    while len(existing) >= MAX_VERSIONS:
        oldest = existing.pop()
        oldest.unlink(missing_ok=True)

    # 轮转: (N) → (N+1), 从高到低避免覆盖冲突
    for old_file in reversed(existing):
        m = re.search(r'\((\d+)\)', old_file.stem)
        if m:
            new_num = int(m.group(1)) + 1
            new_file = XLS_DIR / re.sub(r'\(\d+\)', f'({new_num})', old_file.name)
            # 若目标已存在·先删除
            if new_file.exists():
                new_file.unlink()
            old_file.rename(new_file)

    # 基础文件 → (1)
    target = XLS_DIR / f'{base_name} (1).nowscore.json'
    if target.exists():
        target.unlink()
    base.rename(target)


def get_match_name_from_page(nowscore_id: str) -> Optional[str]:
    """从odds页面提取比赛名"""
    try:
        r = requests.get(
            f'https://live.nowscore.com/odds/match/{nowscore_id}.htm',
            headers=HEADERS_NOWSCORE, timeout=15
        )
        soup = BeautifulSoup(r.text, 'html.parser')
        title = soup.find('title')
        if title:
            # "法国VS西班牙指数,亚指,欧指,进球数-捷报网指数"
            text = title.get_text(strip=True)
            m = re.match(r'(.+?VS.+?)[指数,]', text)
            if m:
                return m.group(1).strip()
            # Fallback: extract before first comma
            parts = text.split(',')
            for p in parts:
                if 'VS' in p:
                    return p.strip()
    except Exception:
        pass
    return None


# ═══════════════════════════════════════════════════════════
# 自检
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    # 测试: 法国VS西班牙 (2907404)
    print('=== 测试 nowscore 数据获取 ===')
    print()

    name = get_match_name_from_page('2907404')
    print(f'Match: {name}')
    print()

    print('1. 欧赔...')
    euro = fetch_european_odds('2907404')
    print(f'   公司数: {euro.get("total_companies", 0)}')
    s = euro.get('summary', {})
    inst = s.get('instant', {})
    print(f'   即时均值: W{inst.get("win",0):.2f}/D{inst.get("draw",0):.2f}/L{inst.get("lose",0):.2f}')
    st = euro.get('stats', {})
    print(f'   主胜变动: {st.get("win_chg_avg",0):.1f}% | 降{st.get("win_down_count",0)}家/升{st.get("win_up_count",0)}家')

    print()
    print('2. 亚盘+大小球...')
    at = fetch_asian_totals('2907404')
    asian = at.get('asian', {})
    totals = at.get('totals', {})
    print(f'   亚盘公司数: {len(asian.get("companies", []))}')
    la = asian.get('line_analysis', {})
    print(f'   亚盘: {la.get("init_line",0):.2f}→{la.get("instant_line",0):.2f} ({la.get("direction","?")})')
    print(f'   大小球公司数: {len(totals.get("companies", []))}')
    lt = totals.get('line_analysis', {})
    print(f'   大小球: {lt.get("init_line",0):.2f}→{lt.get("instant_line",0):.2f} ({lt.get("direction","?")})')

    print()
    print('3. 全量保存...')
    result = fetch_all('法国VS西班牙', '2907404')
    print(f'   欧赔: {"✅" if "error" not in result.get("european",{}) else "❌"}')
    print(f'   亚盘: {"✅" if "error" not in result.get("asian",{}) else "❌"}')
    print(f'   大小球: {"✅" if "error" not in result.get("totals",{}) else "❌"}')
