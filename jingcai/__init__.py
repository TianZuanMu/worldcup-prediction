# -*- coding: utf-8 -*-
"""
竞彩数据采集与分析系统
独立于世界杯预测模型·闭环运行·双管道守护

用法:
  python -m jingcai.collector --daemon    # 赔率采集守护
  python -m jingcai.result --daemon        # 赛果管道守护
  python -m jingcai.probe --now            # 即时诊断
  python -m jingcai.collector --sync       # 同步比赛列表
"""
