# -*- coding: utf-8 -*-
"""
auto_fetch 管道健康检查守护进程
监控: XLS下载·必发获取·数据新鲜度·管道心跳·磁盘空间

用法:
  python auto_fetch_health.py              # 单次健康检查
  python auto_fetch_health.py --daemon     # 守护进程·每30min检查
"""
import sys, time, logging, json, os
from datetime import datetime, timedelta
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional
import requests

# ═══════════════════════════════════════════════════════════
# 配置
# ═══════════════════════════════════════════════════════════

CHECK_INTERVAL_MINUTES = 30
CONFIG_FILE = 'auto_fetch_config.json'
LOG_FILE = 'auto_fetch_data/auto_fetch_health.log'
MIN_DISK_SPACE_GB = 1

# 测试用 match_id (西班牙VS比利时·已知有效的 500.com ID)
TEST_MATCH_ID = '1359166'

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Referer': 'https://live.500.com/',
}

# 日志
Path(LOG_FILE).parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%m/%d %H:%M:%S',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger('health')


# ═══════════════════════════════════════════════════════════
# 健康检查结果
# ═══════════════════════════════════════════════════════════

@dataclass
class HealthResult:
    check_name: str
    passed: bool
    detail: str = ''
    severity: str = 'ok'  # 'ok' | 'warning' | 'critical'


# ═══════════════════════════════════════════════════════════
# 五项检查
# ═══════════════════════════════════════════════════════════

def check_500_reachable() -> HealthResult:
    """500.com 主页 + XLS 下载端点可达性"""
    # 1) 主页可达
    try:
        r = requests.get('https://live.500.com/', headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return HealthResult('500.com主页', False,
                f'HTTP {r.status_code}', 'critical')
        # 验证内容非空 (实际管道用 errors='ignore'·不做 strict 校验)
        if len(r.content) < 1000:
            return HealthResult('500.com主页', False,
                f'响应过短·{len(r.content)} bytes', 'critical')
    except requests.RequestException as e:
        return HealthResult('500.com主页', False,
            f'无法连接: {e}', 'critical')

    # 2) XLS 下载端点
    try:
        url = f'https://live.500.com/wanchang.php?matchid={TEST_MATCH_ID}&type=1'
        r = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
        content = r.content

        # XLS 文件头: OLE2 复合文档 = b'\xd0\xcf\x11\xe0'
        if len(content) > 1000 and content[:4] == b'\xd0\xcf\x11\xe0':
            return HealthResult('XLS下载端点', True,
                f'正常·XLS {len(content)} bytes', 'ok')
        elif b'<html' in content[:200].lower() or b'<!DOCTYPE' in content[:200]:
            return HealthResult('XLS下载端点', False,
                '500.com 返回 HTML 而非 XLS (下载接口被封或改版)', 'critical')
        else:
            return HealthResult('XLS下载端点', False,
                f'未知响应格式·{len(content)} bytes·头部: {content[:50]}', 'warning')
    except requests.RequestException as e:
        return HealthResult('XLS下载端点', False,
            f'无法连接: {e}', 'critical')


def check_betfair_reachable() -> HealthResult:
    """必发 API 可达性"""
    # 轻量探测: 不拉取全量数据·仅验证 DNS + TCP
    try:
        r = requests.get('https://www.betfair.com/', headers=HEADERS, timeout=10)
        return HealthResult('必发可达性', True,
            f'HTTP {r.status_code}', 'ok')
    except requests.RequestException as e:
        return HealthResult('必发可达性', False,
            f'无法连接: {e}', 'critical')


def check_data_freshness() -> HealthResult:
    """
    检查最近 48h 内至少有一场比赛有 XLS 数据更新。
    从 auto_fetch_config.json 读取各场比赛的 last_xls_fetched_at。
    """
    try:
        config = _load_config()
    except Exception as e:
        return HealthResult('数据新鲜度', False,
            f'无法读取配置: {e}', 'critical')

    matches = config.get('matches', {})
    if not matches:
        return HealthResult('数据新鲜度', False,
            'matches 为空·未配置任何比赛', 'warning')

    now = datetime.now()
    recent_count = 0
    stale_count = 0
    latest_time = None

    for name, info in matches.items():
        fetched_str = info.get('last_xls_fetched_at') or info.get('last_fetch')
        if not fetched_str:
            stale_count += 1
            continue
        try:
            fetched = datetime.fromisoformat(fetched_str)
        except ValueError:
            stale_count += 1
            continue

        hours_ago = (now - fetched).total_seconds() / 3600
        if hours_ago < 48:
            recent_count += 1
            if latest_time is None or fetched > latest_time:
                latest_time = fetched
        else:
            stale_count += 1

    total = len(matches)
    if recent_count == 0:
        return HealthResult('数据新鲜度', False,
            f'{total} 场比赛·最近 48h 内零更新 (全部过期)', 'critical')
    if stale_count > total * 0.7:
        return HealthResult('数据新鲜度', False,
            f'仅 {recent_count}/{total} 场在 48h 内有更新·{stale_count} 场过期', 'warning')

    return HealthResult('数据新鲜度', True,
        f'{recent_count}/{total} 场在 48h 内有更新·最近: {latest_time.strftime("%m/%d %H:%M") if latest_time else "N/A"}', 'ok')


def check_pipeline_errors() -> HealthResult:
    """
    管道心跳 + 错误率检测。
    读取 fetch_history·检查最近 24h 的记录。
    """
    try:
        config = _load_config()
    except Exception as e:
        return HealthResult('管道心跳', False,
            f'无法读取配置: {e}', 'critical')

    history = config.get('fetch_history', {})
    now = datetime.now()

    # 最近 24h 的记录
    recent = {}
    for k, v in history.items():
        try:
            t = datetime.fromisoformat(v['last_fetch'])
        except (ValueError, KeyError):
            continue
        if (now - t).total_seconds() < 86400:
            recent[k] = v

    # 🆕 心跳检测: 无任何记录 → 管道可能卡死
    if not recent:
        return HealthResult('管道心跳', False,
            '最近 24h 内无任何 fetch 记录——管道可能已卡死或 cron 未运行', 'critical')

    total = len(recent)
    ok_count = sum(1 for v in recent.values() if not v.get('errors'))
    rate = ok_count / total if total > 0 else 0

    if rate < 0.5:
        return HealthResult('管道错误率', False,
            f'最近 {total} 次 fetch·成功率 {rate:.0%} (< 50%)', 'critical')
    elif rate < 0.8:
        return HealthResult('管道错误率', False,
            f'最近 {total} 次 fetch·成功率 {rate:.0%} (< 80%)', 'warning')

    return HealthResult('管道错误率', True,
        f'最近 {total} 次 fetch·成功率 {rate:.0%}', 'ok')


def check_disk_space() -> HealthResult:
    """D: 盘剩余空间"""
    try:
        import shutil
        usage = shutil.disk_usage('D:')
        free_gb = usage.free / (1024 ** 3)
        if free_gb < MIN_DISK_SPACE_GB:
            return HealthResult('磁盘空间', False,
                f'D: 盘仅剩 {free_gb:.1f}GB (< {MIN_DISK_SPACE_GB}GB)', 'critical')
        return HealthResult('磁盘空间', True,
            f'D: 盘剩余 {free_gb:.1f}GB', 'ok')
    except Exception as e:
        return HealthResult('磁盘空间', False,
            f'无法检查: {e}', 'warning')


# ═══════════════════════════════════════════════════════════
# 汇总
# ═══════════════════════════════════════════════════════════

def run_all_checks() -> List[HealthResult]:
    return [
        check_500_reachable(),
        check_betfair_reachable(),
        check_data_freshness(),
        check_pipeline_errors(),
        check_disk_space(),
    ]


def health_summary(results: List[HealthResult]) -> str:
    criticals = [r for r in results if r.severity == 'critical']
    warnings = [r for r in results if r.severity == 'warning']
    if criticals:
        return f'🚨 {len(criticals)} 项严重 + {len(warnings)} 项警告'
    if warnings:
        return f'⚠️ {len(warnings)} 项警告'
    return '✅ 全部通过'


# ═══════════════════════════════════════════════════════════
# 守护进程
# ═══════════════════════════════════════════════════════════

def daemon_loop():
    log.info(f'健康检查守护启动 (间隔={CHECK_INTERVAL_MINUTES}min)')
    while True:
        try:
            results = run_all_checks()
            summary = health_summary(results)
            log.info(summary)

            # 异常时打印详情
            if '🚨' in summary or '⚠️' in summary:
                for r in results:
                    if r.severity != 'ok':
                        log.warning(f'  [{r.severity}] {r.check_name}: {r.detail}')
        except Exception as e:
            log.error(f'健康检查异常: {e}')

        time.sleep(CHECK_INTERVAL_MINUTES * 60)


# ═══════════════════════════════════════════════════════════
# 工具
# ═══════════════════════════════════════════════════════════

def _load_config() -> dict:
    with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

if __name__ == '__main__':
    if '--daemon' in sys.argv:
        daemon_loop()
    else:
        print(f'🏥 auto_fetch 健康检查 @ {datetime.now().strftime("%m/%d %H:%M:%S")}')
        print('=' * 50)
        results = run_all_checks()
        for r in results:
            icon = '✅' if r.passed else ('🚨' if r.severity == 'critical' else '⚠️')
            print(f'  {icon} {r.check_name}: {r.detail}')
        print('=' * 50)
        print(f'  {health_summary(results)}')
