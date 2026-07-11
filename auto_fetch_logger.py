# -*- coding: utf-8 -*-
"""
auto_fetch 统一日志 + fetch 历史持久化
所有 auto_fetch 模块在入口处调用 setup_logging() 即可启用。

用法:
  from auto_fetch_logger import setup_logging, log_fetch_result
  setup_logging()
"""
import sys, logging, json
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

LOG_FILE = 'auto_fetch_data/auto_fetch.log'
CONFIG_FILE = 'auto_fetch_config.json'

# fetch_history 保留策略:
#   - 最多 200 条 (存储上限)
#   - 健康检查窗口: 最近 24h 的时间窗口 (非条数)
#   - 200 条 > 任何单日 fetch 量 (按每场 4 种 XLS·每日 10 场 = 40 条/天)
#   - 保留上限 = 约 5 天数据·远大于 24h 检查窗口


def setup_logging():
    """配置全局日志·午夜轮转·保留 30 天"""
    Path(LOG_FILE).parent.mkdir(parents=True, exist_ok=True)

    handler = TimedRotatingFileHandler(
        LOG_FILE, when='midnight', interval=1,
        backupCount=30, encoding='utf-8',
    )
    handler.suffix = '%Y%m%d'

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        datefmt='%m/%d %H:%M:%S',
        handlers=[handler, logging.StreamHandler(sys.stdout)],
    )


def log_fetch_result(match_name: str, result):
    """
    持久化记录每次 fetch 的结果。
    在 fetch_all_for_match 末尾调用。
    写入 auto_fetch_config.json 的 'fetch_history' 字段。

    result 类型: FetchResult (match_name/xls/betfair/errors)
    """
    config = _load_config()
    if 'fetch_history' not in config:
        config['fetch_history'] = {}

    # 从 result.xls (dict of DownloadResult) 提取文件路径
    xls_files = {}
    for file_type, dr in (result.xls or {}).items():
        xls_files[file_type] = {
            'success': dr.success,
            'file_path': dr.file_path if dr.success else None,
            'error': dr.error if not dr.success else None,
        }

    config['fetch_history'][match_name] = {
        'last_fetch': datetime.now().isoformat(),
        'xls_ok': result.xls_ready,
        'betfair_ok': result.betfair is not None,
        'xls_files': xls_files,
        'errors': result.errors,
    }

    # 保留上限: 200 条·超出删最早 50 条
    if len(config['fetch_history']) > 200:
        oldest = sorted(config['fetch_history'].keys())[:50]
        for k in oldest:
            del config['fetch_history'][k]

    _save_config(config)


def _load_config():
    """内部加载·避免循环导入"""
    import json as _json
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            return _json.load(f)
    except (FileNotFoundError, _json.JSONDecodeError):
        return {}


def _save_config(config: dict):
    """内部保存"""
    import json as _json
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        _json.dump(config, f, ensure_ascii=False, indent=2)
