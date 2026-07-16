# -*- coding: utf-8 -*-
"""
赛前高频赔率拉取 —— 智能包装器 (V3.4: 频率10分钟·窗口2h)

每10分钟触发一次，自动判断是否有比赛在2h内即将开始或正在进行。
仅在"临近比赛"窗口内实际拉取赔率，避免非赛时浪费API额度。

用法:
  定时任务(cron/任务计划程序)每10分钟执行:
  PYTHONIOENCODING=utf-8 python "赛前高频赔率.py"
"""

import subprocess
import sys
from datetime import datetime, timedelta, timezone

# 🆕 V3.4: 比赛时间均为北京时间(UTC+8), 明确时区避免本地时区误判
BJT = timezone(timedelta(hours=8))


# ── 比赛时间表 (北京时间·可动态维护) ──
# 格式: (日期, 时间, 主队, 客队)
MATCH_SCHEDULE = [
    # 06月24日
    (6, 24,  1, 0, "葡萄牙", "乌兹别克斯坦"),
    (6, 24,  4, 0, "英格兰", "加纳"),
    (6, 24,  7, 0, "巴拿马", "克罗地亚"),
    (6, 24, 10, 0, "哥伦比亚", "民主刚果"),
    # 06月25日
    (6, 25,  3, 0, "波黑", "卡塔尔"),
    (6, 25,  3, 0, "瑞士", "加拿大"),
    (6, 25,  6, 0, "摩洛哥", "海地"),
    (6, 25,  6, 0, "苏格兰", "巴西"),
    (6, 25,  9, 0, "捷克", "墨西哥"),
    (6, 25,  9, 0, "南非", "韩国"),
    # 06月26日
    (6, 26,  4, 0, "库拉索", "科特迪瓦"),
    (6, 26,  4, 0, "厄瓜多尔", "德国"),
    (6, 26,  7, 0, "日本", "瑞典"),
    (6, 26,  7, 0, "突尼斯", "荷兰"),
    (6, 26, 10, 0, "巴拉圭", "澳大利亚"),
    (6, 26, 10, 0, "土耳其", "美国"),
    # 06月27日
    (6, 27,  3, 0, "挪威", "法国"),
    (6, 27,  3, 0, "塞内加尔", "伊拉克"),
    (6, 27,  8, 0, "佛得角", "沙特"),
    (6, 27,  8, 0, "乌拉圭", "西班牙"),
    (6, 27, 11, 0, "埃及", "伊朗"),
    (6, 27, 11, 0, "新西兰", "比利时"),
    # 06月28日
    (6, 28,  5, 0, "克罗地亚", "加纳"),
    (6, 28,  5, 0, "巴拿马", "英格兰"),
    (6, 28,  7, 30, "哥伦比亚", "葡萄牙"),
    (6, 28,  7, 30, "民主刚果", "乌兹别克斯坦"),
    (6, 28, 10, 0, "阿尔及利亚", "奥地利"),
    (6, 28, 10, 0, "约旦", "阿根廷"),
    # ═══ 1/16决赛 (R32) ═══
    # 06月29日
    (6, 29,  3, 0, "南非", "加拿大"),
    # 06月30日
    (6, 30,  1, 0, "巴西", "日本"),
    (6, 30,  4, 30, "德国", "巴拉圭"),
    (6, 30,  9, 0, "荷兰", "摩洛哥"),
    # 07月01日
    (7,  1,  1, 0, "科特迪瓦", "挪威"),
    (7,  1,  5, 0, "法国", "瑞典"),
    (7,  1,  9, 0, "墨西哥", "厄瓜多尔"),
    # 07月02日
    (7,  2,  0, 0, "英格兰", "民主刚果"),
    (7,  2,  4, 0, "比利时", "塞内加尔"),
    (7,  2,  8, 0, "美国", "波黑"),
    # 07月03日
    (7,  3,  3, 0, "西班牙", "奥地利"),
    (7,  3,  7, 0, "葡萄牙", "克罗地亚"),
    (7,  3, 11, 0, "瑞士", "阿尔及利亚"),
    # 07月04日
    (7,  4,  2, 0, "澳大利亚", "埃及"),
    (7,  4,  6, 0, "阿根廷", "佛得角"),
    (7,  4,  9, 30, "哥伦比亚", "加纳"),
    # ═══ 1/8决赛 ═══ (R16胜者对阵·赛果后自动补全)
    (7,  5,  1, 0, "M1胜者", "M4胜者"),   # 加拿大 VS 摩洛哥
    (7,  5,  5, 0, "M3胜者", "M6胜者"),   # 巴拉圭 VS 法国
    (7,  6,  4, 0, "M2胜者", "M5胜者"),   # 巴西 VS 挪威
    (7,  6,  8, 0, "M7胜者", "M8胜者"),   # 墨西哥 VS 英格兰
    (7,  7,  3, 0, "M12胜者", "M11胜者"),  # 葡萄牙 VS 西班牙 (500.com主客顺序)
    (7,  7,  8, 0, "M10胜者", "M9胜者"),   # 美国 VS 比利时 (500.com主客顺序)
    (7,  8,  0, 0, "M15胜者", "M14胜者"),  # 阿根廷 VS 埃及
    (7,  8,  4, 0, "M13胜者", "M16胜者"),  # 瑞士 VS 哥伦比亚
    # ═══ 1/4决赛 ═══
    (7, 10,  4, 0, "Q1胜者", "Q2胜者"),
    (7, 11,  3, 0, "Q5胜者", "Q6胜者"),
    (7, 12,  5, 0, "Q3胜者", "Q4胜者"),
    (7, 12,  9, 0, "Q7胜者", "Q8胜者"),
    # ═══ 半决赛 ═══
    (7, 15,  3, 0, "S1胜者", "S2胜者"),
    (7, 16,  3, 0, "S3胜者", "S4胜者"),
    # ═══ 季军赛 ═══
    (7, 19,  5, 0, "S1败者", "S3败者"),  # 🆕 V4.10: S1败者=SF1败者(法国) S3败者=SF2败者(英格兰)
    # ═══ 决赛 ═══
    (7, 20,  3, 0, "F1胜者", "F2胜者"),  # 🆕 V4.10: F1=SF1胜者(西班牙) F2=SF2胜者(阿根廷)
]

# 🆕 V4.7: R32比赛编号 → 比赛名称映射 (用于淘汰赛占位符自动解析)
R32_MATCH_MAP = {
    'M1':  '南非VS加拿大',
    'M2':  '巴西VS日本',
    'M3':  '德国VS巴拉圭',
    'M4':  '荷兰VS摩洛哥',
    'M5':  '科特迪瓦VS挪威',
    'M6':  '法国VS瑞典',
    'M7':  '墨西哥VS厄瓜多尔',
    'M8':  '英格兰VS民主刚果',
    'M9':  '比利时VS塞内加尔',
    'M10': '美国VS波黑',
    'M11': '西班牙VS奥地利',
    'M12': '葡萄牙VS克罗地亚',
    'M13': '瑞士VS阿尔及利亚',
    'M14': '澳大利亚VS埃及',
    'M15': '阿根廷VS佛得角',
    'M16': '哥伦比亚VS加纳',
}

# 窗口设置 (小时)
PRE_MATCH_WINDOW = 2.0    # 赛前拉取窗口 (赛前2h开始)
IN_MATCH_WINDOW = 0       # 赛中不拉取 (比赛开始即停止)
FETCH_COOLDOWN = 9.5      # 两次拉取最小间隔(分钟) - 略小于10分钟cron
AUTO_FETCH_COOLDOWN = 20  # auto_fetch 最小间隔(分钟) - XLS/必发变化慢


# 🆕 V4.7: 淘汰赛完整对阵树 (递归解析)
# format: upper_label → (lower_label_a, lower_label_b)
KO_TREE = {
    # QF: Q标签 → R16对阵的两个M标签
    'Q1': ('M1', 'M4'),   'Q2': ('M3', 'M6'),
    'Q3': ('M2', 'M5'),   'Q4': ('M7', 'M8'),
    'Q5': ('M11', 'M12'), 'Q6': ('M9', 'M10'),
    'Q7': ('M15', 'M14'), 'Q8': ('M13', 'M16'),
    # SF: S标签 → QF对阵的两个Q标签
    'S1': ('Q1', 'Q2'),   'S2': ('Q5', 'Q6'),
    'S3': ('Q3', 'Q4'),   'S4': ('Q7', 'Q8'),
    # 🆕 V4.10: Final/F: F标签 → SF对阵的两个S标签
    'F1': ('S1', 'S2'),   'F2': ('S3', 'S4'),
}


# 🆕 V4.7: 淘汰赛占位符自动解析 (支持M/Q/S递归)
def _resolve_placeholder(label: str) -> str:
    """
    解析淘汰赛占位符为真实队名。递归支持 M→Q→S 全链路。

    M1胜者 → 查R32赛果 → 返回晋级队名
    Q1胜者 → 递归M1+M3 → 查R16赛果 → 返回晋级队名
    S1胜者 → 递归Q1+Q2 → 查QF赛果 → 返回晋级队名
    S1败者 → 🆕 V4.10: 查SF赛果 (S1胜者 VS S2胜者) → 返回SF1败者
    """
    import re
    import json
    from pathlib import Path

    match = re.match(r'([MQSF]\d+)(胜者|败者)', label)
    if not match:
        return label

    key = match.group(1)   # 'M1' / 'Q1' / 'S1'
    is_loser = (match.group(2) == '败者')

    # 🆕 V4.10: S级别败者 → 查SF赛果 (而非QF赛果)
    # SF pairs: (S1,S2)→SF1, (S3,S4)→SF2
    # 3rd place: S1败者+S2败者 = SF1败者+SF2败者
    SF_PAIRS = {'S1': 'S2', 'S2': 'S1', 'S3': 'S4', 'S4': 'S3'}
    if is_loser and key in SF_PAIRS:
        partner_key = SF_PAIRS[key]
        team_self = _resolve_placeholder(f'{key}胜者')
        team_partner = _resolve_placeholder(f'{partner_key}胜者')
        if '胜者' not in team_self and '胜者' not in team_partner:
            # Build SF match name and look up result
            sf_source = f'{team_self}VS{team_partner}'
            # Try to find SF result
            try:
                bf = Path(__file__).parent / 'backtest' / 'matches.json'
                if bf.exists():
                    with open(bf, 'r', encoding='utf-8') as f:
                        all_matches = json.load(f)
                    rev_sf = f'{team_partner}VS{team_self}'
                    for m in all_matches:
                        mn = m.get('match_name', '')
                        if mn == sf_source or mn == rev_sf:
                            actual = m.get('actual', {})
                            result = actual.get('result', '')
                            notes = m.get('notes', '')
                            if result:
                                home = mn.split('VS')[0]
                                away = mn.split('VS')[1]
                                if result == 'home':
                                    return away  # 主胜→客败
                                elif result == 'away':
                                    return home  # 客胜→主败
                                else:  # draw → 加时/点球
                                    for team in [home, away]:
                                        if re.search(team + r'[\d\-]*(晋级|胜出|点球胜|加时胜|加时点球)', notes):
                                            return home if team == away else away
                            break
            except Exception:
                pass

    # 确定来源比赛名
    source_name = None

    if key.startswith('M'):
        # M级别: 直接查R32映射
        source_name = R32_MATCH_MAP.get(key)
    elif key in KO_TREE:
        # Q/S级别: 递归解析两个下级 → 拼出比赛名
        a_key, b_key = KO_TREE[key]
        team_a = _resolve_placeholder(f'{a_key}胜者')
        team_b = _resolve_placeholder(f'{b_key}胜者')
        if '胜者' not in team_a and '胜者' not in team_b:
            source_name = f'{team_a}VS{team_b}'

    if not source_name:
        return label

    # 查找赛果
    try:
        bf = Path(__file__).parent / 'backtest' / 'matches.json'
        if not bf.exists():
            return label
        with open(bf, 'r', encoding='utf-8') as f:
            all_matches = json.load(f)

        # 🆕 V4.8: 500.com命名优先 — 正向+反向双重查找
        matched = None
        rev_source = None
        if 'VS' in source_name:
            parts = source_name.split('VS')
            rev_source = f'{parts[1].strip()}VS{parts[0].strip()}'
        for m in all_matches:
            mn = m.get('match_name', '')
            if mn == source_name or (rev_source and mn == rev_source):
                matched = m
                break
        if matched:
            m = matched
            actual = m.get('actual', {})
            result = actual.get('result', '')
            notes = m.get('notes', '')
            # 以matches.json中的实际名称为准 (500.com命名)
            source_name = m.get('match_name', source_name)

            if not result:
                return label  # 赛果未录入

            home_team = source_name.split('VS')[0]
            away_team = source_name.split('VS')[1] if 'VS' in source_name else ''

            if is_loser:
                advancing = away_team if result == 'home' else home_team
            else:
                if result == 'home':
                    advancing = home_team
                elif result == 'away':
                    advancing = away_team
                else:  # draw → 点球/加时
                    advancing = None
                    for team in [home_team, away_team]:
                        # 🆕 V4.8: [\d\-]* 允许队名与关键词之间有比分数字 (如 "瑞士4-3晋级")
                        # 不匹配跨队名场景 (如 "德国...罚失·巴拉圭晋级" 中的德国)
                        if re.search(team + r'[\d\-]*(晋级|胜出|点球胜|加时胜|加时点球)', notes):
                            advancing = team
                            break
                    if not advancing:
                        score_match = re.match(r'(\D+?)(\d+)-(\d+)(\D+)', notes)
                        if score_match:
                            h_score = int(score_match.group(2))
                            a_score = int(score_match.group(3))
                            advancing = home_team if h_score > a_score else away_team
                    if not advancing:
                        return label

            return advancing
        return label
    except Exception:
        return label


def get_active_matches() -> list:
    """返回当前在窗口内的比赛列表 (时区: 北京时间 UTC+8)"""
    now = datetime.now(tz=BJT)
    active = []

    for m in MATCH_SCHEDULE:
        month, day, hour, minute, home, away = m
        # 跳过"待更新"的占位
        if "待更新" in home or "待更新" in away:
            continue

        # 🆕 V4.7: 尝试解析"胜者/败者"占位符
        if "胜者" in home or "败者" in home:
            home = _resolve_placeholder(home)
            if "胜者" in home or "败者" in home:
                continue  # 解析失败·跳过
        if "胜者" in away or "败者" in away:
            away = _resolve_placeholder(away)
            if "胜者" in away or "败者" in away:
                continue  # 解析失败·跳过

        try:
            kickoff = datetime(2026, month, day, hour, minute, tzinfo=BJT)
        except ValueError:
            continue

        # 赛前窗口 到 比赛结束
        window_start = kickoff - timedelta(hours=PRE_MATCH_WINDOW)
        window_end = kickoff + timedelta(hours=IN_MATCH_WINDOW)

        if window_start <= now <= window_end:
            minutes_to_kickoff = (kickoff - now).total_seconds() / 60
            if minutes_to_kickoff > 0:
                status = f"赛前{minutes_to_kickoff:.0f}分钟"
            else:
                status = f"比赛中({-minutes_to_kickoff:.0f}分钟)"
            active.append((home, away, kickoff, status))

    return active


def should_fetch() -> bool:
    """检查是否应该拉取 (避免过于频繁)"""
    # 简单策略: 只要有活跃比赛就拉取
    # cron每5分钟触发, 不需要额外冷却检查
    return len(get_active_matches()) > 0


def main():
    active = get_active_matches()

    if not active:
        # 无活跃比赛, 静默跳过
        return

    print(f"[{datetime.now().strftime('%H:%M:%S')}] 🏟️ 活跃比赛窗口:")
    for home, away, ko, status in active:
        print(f"  {home} vs {away} ({ko.strftime('%m-%d %H:%M')}) — {status}")

    print("  → 拉取赔率...")
    try:
        result = subprocess.run(
            [sys.executable, "赔率获取.py"],
            capture_output=True, text=True, timeout=60,
            cwd=r"C:\Users\A\PyCharmMiscProject",
            encoding='utf-8',
        )
        if result.returncode == 0:
            # 提取保存的文件名
            for line in result.stdout.split('\n'):
                if 'Data saved' in line or 'saved to file' in line:
                    print(f"  ✅ {line.strip()}")
                    break
            else:
                print(f"  ✅ 完成")
        else:
            print(f"  ⚠️ 错误: {result.stderr[:100] if result.stderr else 'unknown'}")
    except Exception as e:
        print(f"  ❌ 异常: {e}")

    # 🆕 联动: 每隔15分钟检查XLS/必发是否需要刷新
    _maybe_trigger_auto_fetch()


# ── auto_fetch 联动 ──
_last_auto_fetch_time = None


def _maybe_trigger_auto_fetch():
    """每隔 AUTO_FETCH_COOLDOWN 分钟触发一次 auto_fetch 阶段检查"""
    global _last_auto_fetch_time
    now = datetime.now()

    if _last_auto_fetch_time:
        elapsed = (now - _last_auto_fetch_time).total_seconds() / 60
        if elapsed < AUTO_FETCH_COOLDOWN:
            return  # 冷却中

    _last_auto_fetch_time = now

    try:
        # 调用 auto_fetch 的 cron 模式 (内置新鲜度保护)
        import subprocess
        result = subprocess.run(
            [sys.executable, '-c',
             'from auto_fetch import auto_fetch_cron_wrapper; auto_fetch_cron_wrapper()'],
            capture_output=True, text=True, timeout=120,
            cwd=r"C:\Users\A\PyCharmMiscProject",
            encoding='utf-8',
        )
        if result.returncode == 0 and result.stdout.strip():
            # 简洁输出
            print(f"  🔄 {result.stdout.strip()}")
    except Exception:
        pass  # auto_fetch 失败不影响赔率管道


if __name__ == "__main__":
    main()
