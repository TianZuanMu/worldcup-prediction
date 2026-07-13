# 部署与常驻运维 (Windows 计划任务)

竞彩采集系统的 24/7 常驻靠 **Windows 计划任务(schtasks)** 定时触发单次执行,
而非无限循环守护——每次运行短、崩溃不影响下次、无 72h 超时、重启自动重新武装。

换机重建照本文档即可。

---

## 1. 前置

```bash
pip install requests beautifulsoup4 lxml xlrd playwright
# 三盘 XLS 下载依赖本机 Edge (Playwright 用 msedge·无需装 chromium)
```

记录本机路径(下方 .bat / 任务都要用绝对路径):
- Python: `C:\Users\A\AppData\Local\Programs\Python\Python314\python.exe`
- 项目根: `C:\Users\A\PyCharmMiscProject`(含 `jingcai/` 包)

---

## 2. 启动器 .bat (放 `jingcai/data/`·gitignore·机器专属)

`jingcai/data/` 未纳入 git,换机需按下方模板重建三个 .bat(替换成本机路径)。

**run_collect.bat** — 同步比赛列表 + 采一次赔率/轮询赛果
```bat
@echo off
set PYTHONIOENCODING=utf-8
cd /d C:\Users\A\PyCharmMiscProject
"C:\Users\A\AppData\Local\Programs\Python\Python314\python.exe" -m jingcai.collector --sync >> "C:\Users\A\PyCharmMiscProject\jingcai\data\collector.log" 2>&1
"C:\Users\A\AppData\Local\Programs\Python\Python314\python.exe" -m jingcai.collector >> "C:\Users\A\PyCharmMiscProject\jingcai\data\collector.log" 2>&1
```

**run_result.bat** — 500.com 赛果回填(昨天+今天)
```bat
@echo off
set PYTHONIOENCODING=utf-8
cd /d C:\Users\A\PyCharmMiscProject
"C:\Users\A\AppData\Local\Programs\Python\Python314\python.exe" -m jingcai.result >> "C:\Users\A\PyCharmMiscProject\jingcai\data\result.log" 2>&1
```

**run_xls.bat** — 四盘 XLS 特征(欧赔 POST + 亚盘/大小球/让球 Playwright)
```bat
@echo off
set PYTHONIOENCODING=utf-8
cd /d C:\Users\A\PyCharmMiscProject
"C:\Users\A\AppData\Local\Programs\Python\Python314\python.exe" -m jingcai.xls --tick >> "C:\Users\A\PyCharmMiscProject\jingcai\data\xls.log" 2>&1
```

**run_betfair.bat** — 必发资金面变频调度 tick（与赔率同频·仅到期场采集）
```bat
@echo off
set PYTHONIOENCODING=utf-8
cd /d C:\Users\A\PyCharmMiscProject
"C:\Users\A\AppData\Local\Programs\Python\Python314\python.exe" -m jingcai.betfair --tick >> "C:\Users\A\PyCharmMiscProject\jingcai\data\betfair.log" 2>&1
```

**run_discover.bat** — xls_match_id 自动发现（竞彩编号精确匹配·回填 500.com id）
```bat
@echo off
set PYTHONIOENCODING=utf-8
cd /d C:\Users\A\PyCharmMiscProject
"C:\Users\A\AppData\Local\Programs\Python\Python314\python.exe" -m jingcai.discover >> "C:\Users\A\PyCharmMiscProject\jingcai\data\discover.log" 2>&1
```

---

## 3. 创建计划任务

> Git Bash 里 schtasks 命令前须加 `export MSYS_NO_PATHCONV=1`,
> 否则 `/SC` 等参数会被误当路径转换。CMD/PowerShell 无此问题。

```bash
export MSYS_NO_PATHCONV=1
D='C:\Users\A\PyCharmMiscProject\jingcai\data'
schtasks /Create /TN "jingcai_collect" /TR "$D\\run_collect.bat" /SC MINUTE /MO 5 /F
schtasks /Create /TN "jingcai_result"  /TR "$D\\run_result.bat"  /SC HOURLY /MO 4 /F
schtasks /Create /TN "jingcai_xls"     /TR "$D\\run_xls.bat"     /SC MINUTE /MO 5 /F
schtasks /Create /TN "jingcai_betfair" /TR "$D\\run_betfair.bat" /SC MINUTE /MO 5 /F
schtasks /Create /TN "jingcai_discover" /TR "$D\\run_discover.bat" /SC MINUTE /MO 30 /F
```

| 任务 | 频率 | 作用 |
|------|:--:|------|
| jingcai_collect | 每 5min | 同步比赛列表 + 按距开球四级频率采赔率 + 赛后轮询 |
| jingcai_result | 每 4h | 500.com 开奖页赛果回填(耐久路径) |
| jingcai_xls | 每 5min | 四盘 XLS 变频调度 tick（`--tick`·与赔率同频：72h/6h·48h/2h·24h/1h·6h/15min·开球停·仅到期场下载） |
| jingcai_betfair | 每 5min | 必发资金面变频调度 tick（`--tick`·与赔率同频·冷热/庄亏/成交量时间序列） |
| jingcai_discover | 每 30min | xls_match_id 自动发现（竞彩编号 `tr.hd_box_this` 精确匹配·回填 500.com id·未上架场 retry-until-found） |

---

## 4. 管理 / 监控

```bash
export MSYS_NO_PATHCONV=1
schtasks /Query  /TN jingcai_collect /FO LIST   # 状态/上次/下次
schtasks /Run    /TN jingcai_result             # 立即手动触发
schtasks /End    /TN jingcai_xls                # 停止当前运行实例
schtasks /Change /TN jingcai_collect /DISABLE   # 暂停
schtasks /Change /TN jingcai_collect /ENABLE    # 恢复
schtasks /Delete /TN jingcai_collect /F         # 删除

# 日志
tail jingcai/data/collector.log jingcai/data/result.log jingcai/data/xls.log

# 带标签样本进度 (Phase 3b 门槛)
python -c "from jingcai.db import get_db; print('带赛果:', get_db().execute('SELECT COUNT(*) FROM match_info WHERE home_score IS NOT NULL').fetchone()[0])"
```

---

## 5. 关键注意事项

- **登录态限制**:默认 schtasks 任务"只使用交互方式"——**仅 Windows 登录时运行**,登出/注销不跑。
  要真正登出也跑,重建时加 `/RU <user> /RP <password>`(存密码·更敏感)。
- **网络分流**:竞彩 API / 500.com 是**境内站**,需直连。
  - requests 侧:xls 下载已用 `proxies={'http':None,'https':None}` 绕过代理;collector/result 依赖系统直连(Clash 等须规则模式,境内直连)。
  - Playwright Edge 默认不走系统代理,直连境内。
  - GitHub push 反之需**开代理**(境外)。
- **不要同时手动 `--daemon`**:计划任务已在跑,再手动起无限循环守护会重复采集(DB 去重能兜底但浪费)。
- **XLS 三盘公司名打码**:500.com 硬限制,`unmask_bookmaker` 按固定清单还原(锚点公司全中),多义保留原文。详见 `CLAUDE.md`。
