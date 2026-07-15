# -*- coding: utf-8 -*-
"""
竞彩 match_num → 500.com xls_match_id 自动发现 (A方案·精确·零误配)

原理: 500.com 分析页 ouzhi-{500id}.shtml 的主场行带 class="hd_box_this",
其内 span.gray = 本场竞彩编号 (如 周六100)。与 match_info.match_num 等值匹配。
侧边栏相关比赛是普通 <tr>·不含 hd_box_this·天然排除。

流程:
  1. 取缺 xls_match_id 的在售/未开盘场
  2. live.500.com/?e=TODAY → 当天页面含全部在售场次(含未来2-3天)
  3. 逐 500id 抓 ouzhi 页 → hd_box_this span.gray → 竞彩编号
  4. 编号命中 → UPDATE xls_match_id·xls_id_source='auto'

用法:
  python -m jingcai.discover --dry-run   # 只打印拟映射·不写库
  python -m jingcai.discover             # 写库
"""
import requests, re, json, time, sys, logging
from bs4 import BeautifulSoup

from jingcai.db import get_db, init_db
from jingcai.config import NO_PROXY

log = logging.getLogger('jingcai.discover')

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
    'Referer': 'https://live.500.com/',
}
LIVE_URL = 'https://live.500.com/?e={date}'
OUZHI_URL = 'https://odds.500.com/fenxi/ouzhi-{mid}.shtml'
REQUEST_TIMEOUT = 20
FETCH_DELAY = 0.25          # 逐 id 抓页礼貌间隔


def _fetch_500_ids_by_date(date: str) -> list:
    """live.500.com/?e=DATE → 该日 500.com 比赛 id 列表 (liveOddsList 的 key)"""
    try:
        r = requests.get(LIVE_URL.format(date=date), headers=HEADERS,
                         proxies=NO_PROXY, timeout=REQUEST_TIMEOUT)
        html = r.content.decode('gb2312', errors='ignore')
    except Exception as e:
        log.warning(f'{date}: live.500 获取失败 {e}')
        return []
    m = re.search(r'var liveOddsList = (\{.*?\});', html, re.DOTALL)
    if not m:
        return []
    try:
        return list(json.loads(m.group(1)).keys())
    except json.JSONDecodeError:
        return []


def _extract_jingcai_num(mid: str) -> str:
    """
    ouzhi-{mid}.shtml → 本场竞彩编号 (周X\\d{3})·失败返回 ''。

    页面有多个 tr.hd_box_this (队名行/编号行/其他)·编号只在"编号行"。
    优先取带自指链接 ouzhi-{mid} 的 hd_box_this 行·回退任意含编号的 hd_box_this 行。
    WC页与联赛页模板不同·此法两者通用。
    """
    try:
        r = requests.get(OUZHI_URL.format(mid=mid), headers=HEADERS,
                        proxies=NO_PROXY, timeout=REQUEST_TIMEOUT)
        html = r.content.decode('gb2312', errors='ignore')
    except Exception:
        return ''
    soup = BeautifulSoup(html, 'html.parser')
    trs = soup.find_all('tr', class_='hd_box_this')
    num_re = re.compile(r'周[一二三四五六日]\d{3}')
    self_re = re.compile(rf'ouzhi-{mid}\.shtml')

    # 优先: 含本场自指链接的行
    for tr in trs:
        if tr.find('a', href=self_re):
            m = num_re.search(tr.get_text(' ', strip=True))
            if m:
                return m.group()
    # 回退: 任意含编号的 hd_box_this 行 (均属本场高亮)
    for tr in trs:
        m = num_re.search(tr.get_text(' ', strip=True))
        if m:
            return m.group()
    return ''


def _unmapped_matches(conn) -> list:
    """缺 xls_match_id 的在售/未开盘场: [(match_id, match_num, home, away, kdate)]"""
    rows = conn.execute("""
        SELECT match_id, match_num, home_team, away_team, SUBSTR(kickoff, 1, 10)
        FROM match_info
        WHERE (xls_match_id IS NULL OR xls_match_id = '')
          AND status IN ('Selling', 'Define')
          AND match_num IS NOT NULL AND match_num != ''
        ORDER BY kickoff_unix ASC
    """).fetchall()
    return [tuple(r) for r in rows]


def _today_str() -> str:
    """返回北京时间今天的日期字符串 YYYY-MM-DD"""
    from datetime import datetime, timezone, timedelta
    cst = timezone(timedelta(hours=8))
    return datetime.now(cst).strftime('%Y-%m-%d')


def discover_xls_ids(conn, dry_run: bool = False) -> list:
    """
    自动发现并回填 xls_match_id。返回命中列表 [(match_id, match_num, 500id, home, away)]。
    dry_run=True 只返回/打印·不写库。

    500.com 的 ?e=DATE 返回当天全部在售场次(含未来2-3天开球的比赛)，
    因此从当天页面即可获取所有 fids，无需按开球日期逐页查询。
    """
    from datetime import datetime, timezone, timedelta

    unmapped = _unmapped_matches(conn)
    if not unmapped:
        return []

    # 全局索引: match_num → (match_id, home, away)
    targets = {}
    for mid_, num, home, away, _ in unmapped:
        targets[num] = (mid_, home, away)

    # 当天页面 + 未来 2 天兜底
    cst = timezone(timedelta(hours=8))
    dates_to_try = [_today_str()]
    for i in range(1, 3):
        dates_to_try.append(
            (datetime.now(cst) + timedelta(days=i)).strftime('%Y-%m-%d'))

    results = []
    seen_fids = set()  # 同一 fid 可能出现在多日页面·去重
    for date in dates_to_try:
        if not targets:
            break
        ids = _fetch_500_ids_by_date(date)
        if not ids:
            log.info(f'{date}: live.500 无 id (未上架?)')
            continue
        for sid in ids:
            if sid in seen_fids:
                continue
            seen_fids.add(sid)
            if not targets:
                break
            num = _extract_jingcai_num(sid)
            if num and num in targets:
                mid_, home, away = targets.pop(num)
                results.append((mid_, num, sid, home, away))
            time.sleep(FETCH_DELAY)

    if targets:
        log.info(f'{len(targets)}场未在500.com命中: {list(targets.keys())}')

    for mid_, num, sid, home, away in results:
        if dry_run:
            print(f'[DRY-RUN] {num} {home}VS{away} → 500id {sid}')
        else:
            conn.execute(
                "UPDATE match_info SET xls_match_id=?, xls_id_source='auto' WHERE match_id=?",
                (sid, mid_))
            log.info(f'映射: {num} {home}VS{away} → 500id {sid}')
    if not dry_run:
        conn.commit()
    return results


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO,
                        format='%(asctime)s [%(levelname)s] %(message)s',
                        datefmt='%m/%d %H:%M:%S')
    init_db()
    conn = get_db()
    dry = '--dry-run' in sys.argv
    results = discover_xls_ids(conn, dry_run=dry)
    tag = '[DRY-RUN] ' if dry else ''
    print(f'\n{tag}{"拟映射" if dry else "已映射"}: {len(results)} 场')
    conn.close()
