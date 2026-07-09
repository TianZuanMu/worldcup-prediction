# -*- coding: utf-8 -*-
"""
V3.0 伤病追踪模块
位置级伤病影响评估 · 赛前首发确认

数据来源优先级:
  1. confirmed  — 官方确认 (FIFA/球队官宣)
  2. reported   — 媒体广泛报道
  3. doubtful   — 出战成疑
  4. expected   — 预期健康

用法:
  from injury_tracker import check_injuries, INJURY_DB
  impact = check_injuries('葡萄牙')
  # → {total_impact, position_loss, notes, confidence_adj}
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional


# ── 伤病状态枚举 ──

STATUS = {
    'out': '❌ 确认缺阵',
    'doubtful': '⚠️ 出战成疑',
    'minor': '🟡 轻伤·可能出战',
    'fit': '✅ 健康',
}


# ── 位置权重 (缺阵对球队的影响) ──

POSITION_WEIGHT = {
    'GK':  2.5,   # 主力门将缺阵影响大
    'CB':  2.0,   # 中后卫·防线核心
    'FB':  1.2,   # 边后卫
    'DM':  1.8,   # 防守中场
    'CM':  1.5,   # 中场组织
    'AM':  2.0,   # 进攻中场·创造力
    'WG':  1.8,   # 边锋·突破
    'FW':  2.5,   # 前锋·进球核心
}


# ══════════════════════════════════════════════════════════
# 伤病数据库
# ══════════════════════════════════════════════════════════

INJURY_DB: Dict[str, dict] = {
    # ── 6月22日 四场 (H+G组 MD3) ──
    '西班牙': {
        'confirmed_out': [
            {'name': 'Yeremy Pino', 'position': 'WG', 'status': 'out',
             'note': '锁骨骨折·队内主要伤病'},
            {'name': 'Robin Le Normand', 'position': 'CB', 'status': 'out',
             'note': '主力中卫·状态未知·预计缺阵'},
        ],
        'doubtful': [
            {'name': 'Nico Williams', 'position': 'WG', 'status': 'doubtful',
             'note': '🆕 内收肌伤愈恢复合练·确认可出战·可能不首发'},
        ],
        'notes': '🆕 尼科复出·拉波尔特+库巴西恢复合练·亚马尔可出战·皮诺+勒诺尔芒缺阵·罗德里+鲁伊斯有停赛风险',
        'last_updated': '2026-07-09',
    },
    '沙特阿拉伯': {
        'confirmed_out': [
            {'name': 'Nawaf Al Abed', 'position': 'WG', 'status': 'out',
             'note': '落选大名单'},
        ],
        'doubtful': [
            {'name': 'Nawaf Al-Aqidi', 'position': 'GK', 'status': 'doubtful',
             'note': '主力门将肌肉有伤·出战成疑·奥韦斯大概率首发'},
        ],
        'notes': '主力门将伤疑·防线不确定性增加',
        'last_updated': '2026-06-21',
    },
    '沙特': {  # alias
        'confirmed_out': [
            {'name': 'Nawaf Al Abed', 'position': 'WG', 'status': 'out',
             'note': '落选大名单'},
        ],
        'doubtful': [
            {'name': 'Nawaf Al-Aqidi', 'position': 'GK', 'status': 'doubtful',
             'note': '主力门将肌肉有伤·出战成疑·奥韦斯大概率首发'},
        ],
        'notes': '主力门将伤疑·防线不确定性增加',
        'last_updated': '2026-06-21',
    },
    '比利时': {
        'confirmed_out': [
            {'name': 'Amadou Onana', 'position': 'DM', 'status': 'out',
             'note': '🆕 主力后腰·1/8决赛右膝ACL撕裂·赛季报销·致命打击'},
            {'name': 'Nathan Ngoy', 'position': 'CB', 'status': 'out',
             'note': '停赛'},
        ],
        'doubtful': [
            {'name': 'Zeno Debast', 'position': 'CB', 'status': 'doubtful',
             'note': '🆕 中后卫·赛前最后一刻确定能否出场'},
            {'name': 'Romelu Lukaku', 'position': 'FW', 'status': 'doubtful',
             'note': '🆕 伤愈时间短·体能未恢复·预计替补'},
        ],
        'notes': '🆕 奥纳纳(主力后腰)ACL撕裂赛季报销·德巴斯特出战成疑·卢卡库体能不足替补·德布劳内充分休息首发',
        'last_updated': '2026-07-09',
    },
    '波黑': {
        'confirmed_out': [],
        'doubtful': [
            {'name': 'Amar Dedić', 'position': 'FB', 'status': 'doubtful',
             'note': '出战成疑'},
        ],
        'notes': '🆕 德迪奇存疑·穆哈雷莫维奇红牌解禁复出·防线一进一出',
        'last_updated': '2026-06-30',
    },
    '伊朗': {
        'confirmed_out': [
            {'name': 'Sardar Azmoun', 'position': 'FW', 'status': 'out',
             'note': '已告别本届赛事·锋线支柱缺阵'},
        ],
        'doubtful': [
            {'name': 'Alireza Jahanbakhsh', 'position': 'WG', 'status': 'doubtful',
             'note': '队长·出战成疑'},
        ],
        'notes': '阿兹蒙告别赛事·贾汉巴赫什存疑·进攻端双重打击',
        'last_updated': '2026-06-21',
    },
    '乌拉圭': {
        'confirmed_out': [
            {'name': 'Ronald Araújo', 'position': 'CB', 'status': 'out',
             'note': '肌肉/小腿伤势·确认缺席'},
            {'name': 'Giorgian de Arrascaeta', 'position': 'AM', 'status': 'out',
             'note': '因伤确认缺席'},
        ],
        'doubtful': [
            {'name': 'José Giménez', 'position': 'CB', 'status': 'doubtful',
             'note': '因伤出战成疑'},
        ],
        'notes': '🔴 后防伤病潮: 阿劳霍+德阿拉斯卡埃塔确认缺阵·希门尼斯存疑·双中卫可能同时缺席',
        'last_updated': '2026-06-21',
    },
    '佛得角': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '阵容齐整·无伤病困扰',
        'last_updated': '2026-06-21',
    },
    '新西兰': {
        'confirmed_out': [
            {'name': 'Matt Garbett', 'position': 'CM', 'status': 'out',
             'note': '腿筋伤势·确认无缘本届世界杯剩余比赛'},
        ],
        'doubtful': [],
        'notes': '加贝特缺阵·中场组织受损',
        'last_updated': '2026-06-21',
    },
    '埃及': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '阵容齐整·萨拉赫腿筋已康复·全员可用',
        'last_updated': '2026-06-21',
    },

    # ── 今晚四场 (6/18 K+L组 MD1) ──
    '葡萄牙': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '主力阵容齐整·C罗最后一届世界杯',
        'last_updated': '2026-06-17',
    },
    '民主刚果': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '无明确伤停信息·阵容预计完整',
        'last_updated': '2026-06-30',
    },
    '刚果(金)': {  # 别名
        'confirmed_out': [],
        'doubtful': [],
        'notes': '无明确伤停信息·阵容预计完整',
        'last_updated': '2026-06-30',
    },
    # ── R16 停赛+伤病 (6/28) ──
    '南非': {
        'confirmed_out': [
            {'name': 'Themba Zwane', 'position': 'AM', 'status': 'out',
             'note': '🔴 红牌·3场禁赛(最后一场)·进攻核心缺阵'},
            {'name': 'Sphephelo Sithole', 'position': 'CM', 'status': 'out',
             'note': '🔴 红牌·禁赛·中场屏障缺失'},
        ],
        'doubtful': [],
        'notes': '🆕 兹瓦内+西索尔红牌停赛·莫科纳黄牌解禁复出·中场一出一进·进攻端削弱·防反体系',
        'last_updated': '2026-06-28',
    },
    # ── MD2 伤病 (6/19) ──
    '加拿大': {
        'confirmed_out': [
            {'name': 'Ismael Kone', 'position': 'CM', 'status': 'out',
             'note': '腿部骨折·赛季报销·缺席剩余全部比赛'},
        ],
        'doubtful': [
            {'name': 'Alphonso Davies', 'position': 'LB', 'status': 'doubtful',
             'note': '🆕 队长·小组赛全程缺阵·仅替补复出1场·首发待定'},
            {'name': 'Moise Bombito', 'position': 'CB', 'status': 'doubtful',
             'note': '骨折恢复中·状态不明'},
            {'name': 'Stephen Eustaquio', 'position': 'DM', 'status': 'doubtful',
             'note': '肌肉伤势·minor doubt·出战成疑'},
            {'name': 'Alfie Jones', 'position': 'FB', 'status': 'doubtful',
             'note': '健康问题·出战成疑'},
        ],
        'notes': '🆕 科内骨折报销(中场核心)·戴维斯仅替补复出首发待定(队长)·欧斯塔基奥+邦比托+琼斯伤疑·中场+防线双重受损',
        'last_updated': '2026-07-04',
    },
    # ── R16 伤病 (6/29) ──
    '巴西': {
        'confirmed_out': [
            {'name': 'Raphinha', 'position': 'WG', 'status': 'out', 'note': '膝伤·缺席本场'},
        ],
        'doubtful': [],
        'notes': '拉菲尼亚伤缺·内马尔伤愈替补待命·边路火力略减',
        'last_updated': '2026-06-29',
    },
    '日本': {
        'confirmed_out': [],
        'doubtful': [
            {'name': 'Takefusa Kubo', 'position': 'AM', 'status': 'doubtful', 'note': '出战成疑'},
        ],
        'notes': '久保建英伤疑·板仓滉可登场·南野+三笘薰已无缘大名单',
        'last_updated': '2026-06-29',
    },
    '德国': {
        'confirmed_out': [
            {'name': 'Nico Schlotterbeck', 'position': 'CB', 'status': 'out', 'note': '伤缺·缺席剩余比赛'},
        ],
        'doubtful': [],
        'notes': '施洛特贝克伤缺·防线核心-1·布朗已复出',
        'last_updated': '2026-06-29',
    },
    '巴拉圭': {
        'confirmed_out': [
            {'name': 'Omar Alderete', 'position': 'CB', 'status': 'out', 'note': '🆕 主力中卫·小组赛膝盖受伤·确认缺席'},
        ],
        'doubtful': [
            {'name': 'Julio Enciso', 'position': 'FW', 'status': 'doubtful', 'note': '🆕 轻伤·预计带伤首发'},
            {'name': 'Gabriel Avalos', 'position': 'FW', 'status': 'doubtful', 'note': '🆕 轻伤·预计带伤首发'},
            {'name': 'Ramon Sosa', 'position': 'FW', 'status': 'doubtful', 'note': '出战成疑'},
        ],
        'notes': '🆕 阿尔德雷特(主力中卫)伤缺·戈麦斯解禁复出(中场加强)·恩西索+阿瓦洛斯带伤上阵·索萨伤疑',
        'last_updated': '2026-07-04',
    },
    '荷兰': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '廷贝尔有望复出·阵容接近完整',
        'last_updated': '2026-06-29',
    },
    '摩洛哥': {
        'confirmed_out': [
            {'name': 'Ismael Saibari', 'position': 'FW', 'status': 'out',
             'note': '🆕 头号射手(本届3球)·1/8决赛腿筋受伤·主帅确认缺席'},
        ],
        'doubtful': [
            {'name': 'Chadi Riad', 'position': 'CB', 'status': 'doubtful',
             'note': '🆕 主力中后卫·膝伤缺席上一场·本场出战成疑→哈尔哈尔顶替'},
        ],
        'notes': '🆕 塞巴里(头号射手3球)确认缺阵→拉希米顶替·里亚德(主力中卫)出战成疑·哈基米+哈努斯有停赛风险',
        'last_updated': '2026-07-09',
    },
    # ── R16 伤病 (6/30) ──
    '科特迪瓦': {
        'confirmed_out': [
            {'name': 'Evan Ndicka', 'position': 'CB', 'status': 'out',
             'note': '主力中卫·确认伤缺'},
            {'name': 'Akpa', 'position': 'CM', 'status': 'out',
             'note': '5月30日因伤退出名单·奥佩里入替'},
        ],
        'doubtful': [
            {'name': 'Wilfried Singo', 'position': 'FB', 'status': 'doubtful',
             'note': '主力右后卫·出战存疑'},
        ],
        'notes': '🔴 防线受损: 恩迪卡缺阵·辛戈存疑·阿克帕已退出·中后场三人受影响',
        'last_updated': '2026-06-30',
    },
    '瑞典': {
        'confirmed_out': [
            {'name': 'Isak Hien', 'position': 'CB', 'status': 'out',
             'note': '主力中卫·腿筋伤势·已退出本届世界杯'},
            {'name': 'Holm', 'position': 'FB', 'status': 'out',
             'note': '5月30日因伤退出名单·赫尔曼·约翰松入替'},
        ],
        'doubtful': [],
        'notes': '🔴 防线重创: 希恩+霍尔姆双双退出·中卫和边卫各缺一人',
        'last_updated': '2026-06-30',
    },
    '墨西哥': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '阵容齐整·塞萨尔·蒙特斯解禁复出·全员可用',
        'last_updated': '2026-06-30',
    },
    '厄瓜多尔': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '阵容完整·全员健康·无伤停影响',
        'last_updated': '2026-06-30',
    },
    '塞内加尔': {
        'confirmed_out': [],
        'doubtful': [
            {'name': 'Édouard Mendy', 'position': 'GK', 'status': 'doubtful',
             'note': '主力门将·小组赛膝盖受伤·大概率缺席'},
        ],
        'notes': '🔴 门将危机: 门迪大概率缺阵·防线最后一道屏障受损',
        'last_updated': '2026-06-30',
    },
    '英格兰': {
        'confirmed_out': [
            {'name': 'Jarell Quansah', 'position': 'CB', 'status': 'out',
             'note': '🆕 红牌停赛·缺席本场'},
            {'name': 'Jordan Henderson', 'position': 'CM', 'status': 'out',
             'note': '🆕 庆祝时翻越广告牌滑倒·手臂骨折手术·赛季报销'},
            {'name': 'Tino Livramento', 'position': 'FB', 'status': 'out',
             'note': '小腿伤势·已退出本届世界杯'},
        ],
        'doubtful': [
            {'name': 'Reece James', 'position': 'FB', 'status': 'doubtful',
             'note': '🆕 腿筋受伤·长期未参加合练·最多替补·右后卫告急'},
            {'name': 'Declan Rice', 'position': 'DM', 'status': 'doubtful',
             'note': '🆕 背部伤势困扰·缺席部分训练·预计可赶上'},
            {'name': 'Marc Guéhi', 'position': 'CB', 'status': 'doubtful',
             'note': '🆕 肌肉疲劳·缺席部分训练·预计可赶上'},
        ],
        'notes': '🆕 宽萨红牌停赛·亨德森骨折赛季报销·里斯-詹姆斯长期缺阵·赖斯+格希出战成疑·右后卫位置告急',
        'last_updated': '2026-07-09',
    },
    '克罗地亚': {
        'confirmed_out': [
            {'name': 'Perisic', 'position': 'WG', 'status': 'out',
             'note': '已从国家队退役·边路突破能力下降'}
        ],
        'doubtful': [
            {'name': 'Modric', 'position': 'CM', 'status': 'doubtful',
             'note': '39岁·体能存疑·可能无法打满全场'}
        ],
        'notes': '黄金一代老化·魔笛+佩剑时代终结',
        'last_updated': '2026-06-17',
    },
    '加纳': {
        'confirmed_out': [],
        'doubtful': [
            {'name': 'Partey', 'position': 'DM', 'status': 'doubtful',
             'note': '赛季末带伤·状态未确认'}
        ],
        'notes': 'Partey出战成疑可能影响中场硬度',
        'last_updated': '2026-06-17',
    },
    '巴拿马': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '无伤病报告·全员可用',
        'last_updated': '2026-06-17',
    },
    '乌兹别克斯坦': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '世界杯首秀·无伤病报告',
        'last_updated': '2026-06-17',
    },
    '哥伦比亚': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': 'J罗+Diaz双核健康·阵容齐整',
        'last_updated': '2026-06-17',
    },

    # ── 已完赛强队 ──
    '阿根廷': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '🆕 26人全员可出战·罗梅罗仅抽筋无碍·冈萨雷斯+梅迪纳已恢复·阵容齐整',
        'last_updated': '2026-07-09',
    },
    '瑞士': {
        'confirmed_out': [
            {'name': 'Johan Manzambi', 'position': 'FW', 'status': 'out',
             'note': '🆕 头号射手(本届3球)·膝盖伤势·主帅确认短期内无法康复'},
            {'name': 'Luca Jaquez', 'position': 'DF', 'status': 'out',
             'note': '🆕 后卫·因伤缺阵'},
            {'name': 'Michel Aebischer', 'position': 'MF', 'status': 'out',
             'note': '🆕 中场·因伤缺阵'},
        ],
        'doubtful': [],
        'notes': '🆕 曼赞比(头号射手3球)膝盖伤缺·雅克兹+阿比舍尔伤缺·锋线核心缺失',
        'last_updated': '2026-07-09',
    },
    '法国': {
        'confirmed_out': [
            {'name': 'Aurélien Tchouaméni', 'position': 'DM', 'status': 'out',
             'note': '中场核心·副队长·内收肌受伤·缺席赛前训练·确认缺席'},
            {'name': 'N\'Golo Kanté', 'position': 'DM', 'status': 'out',
             'note': '缺席合练·确认不出战'},
        ],
        'doubtful': [
            {'name': 'William Saliba', 'position': 'CB', 'status': 'doubtful',
             'note': '🆕 背伤困扰·专门恢复计划·预计带伤首发'},
        ],
        'notes': '🆕 楚阿梅尼(中场核心)缺阵→马努·科内顶替·坎特缺阵·萨利巴带伤出战·图拉姆伤愈复出进替补席',
        'last_updated': '2026-07-09',
    },
    '巴西': {
        'confirmed_out': [],
        'doubtful': [
            {'name': 'Neymar', 'position': 'FW', 'status': 'doubtful',
             'note': '伤病恢复中·出场时间受限'}
        ],
        'notes': '内马尔恢复中·维尼修斯+罗德里戈主力',
        'last_updated': '2026-06-17',
    },
    '德国': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '年轻阵容·全员健康·深度顶级',
        'last_updated': '2026-06-17',
    },
    '西班牙': {
        'confirmed_out': [
            {'name': 'Yeremy Pino', 'position': 'WG', 'status': 'out',
             'note': '锁骨骨折·队内主要伤病'},
            {'name': 'Robin Le Normand', 'position': 'CB', 'status': 'out',
             'note': '主力中卫·状态未知·预计缺阵'},
        ],
        'doubtful': [
            {'name': 'Nico Williams', 'position': 'WG', 'status': 'doubtful',
             'note': '🆕 内收肌伤愈恢复合练·确认可出战·可能不首发'},
        ],
        'notes': '🆕 尼科复出·拉波尔特+库巴西恢复合练·亚马尔可出战·皮诺+勒诺尔芒缺阵·罗德里+鲁伊斯有停赛风险',
        'last_updated': '2026-07-09',
    },
    '荷兰': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '范戴克+加克波·防线齐整',
        'last_updated': '2026-06-17',
    },
    '比利时': {
        'confirmed_out': [
            {'name': 'Amadou Onana', 'position': 'DM', 'status': 'out',
             'note': '🆕 主力后腰·1/8决赛右膝ACL撕裂·赛季报销·致命打击'},
            {'name': 'Nathan Ngoy', 'position': 'CB', 'status': 'out',
             'note': '停赛'},
        ],
        'doubtful': [
            {'name': 'Zeno Debast', 'position': 'CB', 'status': 'doubtful',
             'note': '🆕 中后卫·赛前最后一刻确定能否出场'},
            {'name': 'Romelu Lukaku', 'position': 'FW', 'status': 'doubtful',
             'note': '🆕 伤愈时间短·体能未恢复·预计替补'},
        ],
        'notes': '🆕 奥纳纳(主力后腰)ACL撕裂赛季报销·德巴斯特出战成疑·卢卡库体能不足替补·德布劳内充分休息首发',
        'last_updated': '2026-07-09',
    },
    '挪威': {
        'confirmed_out': [],
        'doubtful': [
            {'name': 'Jørgen Strand Larsen', 'position': 'FW', 'status': 'doubtful',
             'note': '🆕 流感·发烧·缺席首战·恢复中'},
            {'name': 'Marcus Holmgren Pedersen', 'position': 'FB', 'status': 'doubtful',
             'note': '🆕 流感·因病缺席1/8决赛·恢复中'},
        ],
        'notes': '🆕 队内流感传播·拉尔森+佩德森曾缺阵·厄德高+尼兰确认有疾病·主帅也咳嗽·队医称已好转(可能烟幕弹)',
        'last_updated': '2026-07-09',
    },
    '摩洛哥': {
        'confirmed_out': [
            {'name': 'Ismael Saibari', 'position': 'FW', 'status': 'out',
             'note': '🆕 头号射手(本届3球)·1/8决赛腿筋受伤·主帅确认缺席'},
        ],
        'doubtful': [
            {'name': 'Chadi Riad', 'position': 'CB', 'status': 'doubtful',
             'note': '🆕 主力中后卫·膝伤缺席上一场·本场出战成疑→哈尔哈尔顶替'},
        ],
        'notes': '🆕 塞巴里(头号射手3球)确认缺阵→拉希米顶替·里亚德(主力中卫)出战成疑·哈基米+哈努斯有停赛风险',
        'last_updated': '2026-07-09',
    },
    '日本': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '三笘薫+镰田大地健康·阵容完整',
        'last_updated': '2026-06-17',
    },
    '韩国': {
        'confirmed_out': [],
        'doubtful': [],
        'notes': '孙兴慜+金玟哉健康·士气正盛',
        'last_updated': '2026-06-17',
    },
    '美国': {
        'confirmed_out': [],
        'doubtful': [
            {'name': 'Christian Roldan', 'position': 'CM', 'status': 'doubtful',
             'note': '出战成疑'},
            {'name': 'Mark McKenzie', 'position': 'CB', 'status': 'doubtful',
             'note': '出战成疑'},
            {'name': 'Auston Trusty', 'position': 'CB', 'status': 'doubtful',
             'note': '出战成疑'},
        ],
        'notes': '🆕 罗尔丹+麦肯齐+特拉斯蒂存疑·罗宾逊/巴洛贡/理查兹/亚当斯无停赛风险·普利西奇+麦肯尼健康',
        'last_updated': '2026-06-30',
    },
}

# Default for untracked teams
DEFAULT_INJURY = {
    'confirmed_out': [],
    'doubtful': [],
    'notes': '无伤病数据·默认全员健康',
    'last_updated': '',
}


# ══════════════════════════════════════════════════════════
# 核心API
# ══════════════════════════════════════════════════════════

@dataclass
class InjuryImpact:
    team: str
    confirmed_out: List[dict] = field(default_factory=list)
    doubtful: List[dict] = field(default_factory=list)
    total_weight_loss: float = 0.0       # 累计位置权重损失
    max_confidence_adj: float = 0.0       # -20 to 0
    notes: List[str] = field(default_factory=list)
    overall: str = ''                     # 一句话摘要


def check_injuries(team: str) -> InjuryImpact:
    """
    检查一支球队的伤病情况。

    Returns:
        InjuryImpact with position-weighted severity assessment.
    """
    # Lookup with aliases
    data = INJURY_DB.get(team)
    if not data:
        from match_context import normalize_team_name
        canonical = normalize_team_name(team)
        data = INJURY_DB.get(canonical, DEFAULT_INJURY)

    impact = InjuryImpact(team=team)
    impact.confirmed_out = data.get('confirmed_out', [])
    impact.doubtful = data.get('doubtful', [])

    # Calculate position-weighted loss
    total_loss = 0.0
    for p in impact.confirmed_out:
        pos = p.get('position', 'CM')
        w = POSITION_WEIGHT.get(pos, 1.5)
        total_loss += w
        impact.notes.append(f"❌ {p['name']}({pos}): {p.get('note','缺阵')}")

    for p in impact.doubtful:
        pos = p.get('position', 'CM')
        w = POSITION_WEIGHT.get(pos, 1.5) * 0.5  # doubtful = half weight
        total_loss += w
        impact.notes.append(f"⚠️ {p['name']}({pos}): {p.get('note','出战成疑')}")

    impact.total_weight_loss = total_loss

    # Map to confidence adjustment (max -20%)
    if total_loss == 0:
        impact.confidence_adj = 0
        impact.overall = '全员健康·阵容齐整'
    elif total_loss <= 1.5:
        impact.confidence_adj = -3
        impact.overall = '轻微影响·替补可弥补'
    elif total_loss <= 3.0:
        impact.confidence_adj = -8
        impact.overall = '中度影响·战术需调整'
    elif total_loss <= 5.0:
        impact.confidence_adj = -12
        impact.overall = f'重要缺阵·{len(impact.confirmed_out)}人确认缺阵'
    else:
        impact.confidence_adj = -20
        impact.overall = f'核心缺阵·{len(impact.confirmed_out)}人确认缺阵·实力大减'

    # Add DB notes
    if data.get('notes'):
        impact.notes.append(f'📋 {data["notes"]}')

    return impact


def get_match_injury_impact(home: str, away: str,
                             hot_side: str = 'home',
                             hot_wins: bool = True) -> dict:
    """
    双方伤病对比 · V4.5.1 双向差分 (替代V3.4·统一入口)

    热方受损 → 负向惩罚 (复用 check_injuries 阈值分级)
    弱方受损 → 正向补偿 (仅 hot_wins=True·折半·锦上添花非翻盘)

    Args:
        home, away: 队伍名
        hot_side: 资金热方 ('home' or 'away')
        hot_wins: 模型预测热门获胜 (False→弱方补偿归零·避免方向冲突)

    阈值映射 (与 check_injuries 分级严格对应·单源维护):
        total_weight_loss → 0→0% | ≤1.5→-3% | ≤3.0→-8% | ≤5.0→-12% | >5.0→-20%
    """
    hi = check_injuries(home)
    ai = check_injuries(away)

    # 热方/弱方损失
    if hot_side == 'home':
        hot_loss = hi.total_weight_loss
        weak_loss = ai.total_weight_loss
    else:
        hot_loss = ai.total_weight_loss
        weak_loss = hi.total_weight_loss

    # ── 热方受损 → 负向 (复用 check_injuries 阈值) ──
    if hot_loss >= 5.0:       hot_penalty = -20
    elif hot_loss >= 3.0:     hot_penalty = -12
    elif hot_loss >= 1.5:     hot_penalty = -8
    elif hot_loss >= 0.5:     hot_penalty = -3
    else:                      hot_penalty = 0

    # ── 弱方受损 → 正向补偿 (折半·仅热门胜时生效) ──
    if hot_wins and weak_loss >= 3.0:      weak_bonus = +5
    elif hot_wins and weak_loss >= 1.5:    weak_bonus = +3
    elif hot_wins and weak_loss >= 0.5:    weak_bonus = +1
    else:                                   weak_bonus = 0

    adj = hot_penalty + weak_bonus
    adj = max(-20, min(+8, adj))

    # 差分 (正=客队更差·保留向后兼容)
    diff = ai.total_weight_loss - hi.total_weight_loss

    return {
        'home': {'loss': hi.total_weight_loss, 'adj': hi.confidence_adj, 'overall': hi.overall},
        'away': {'loss': ai.total_weight_loss, 'adj': ai.confidence_adj, 'overall': ai.overall},
        'differential': diff,
        'confidence_adj': adj,
        'notes': hi.notes + ai.notes,
        # 🆕 V4.5.1: 伤病trace·可追溯每个子项
        'trace': {
            'hot_loss': hot_loss,
            'weak_loss': weak_loss,
            'hot_penalty': hot_penalty,
            'weak_bonus': weak_bonus,
            'hot_wins': hot_wins,
            'final_adj': adj,
        },
    }


# ── CLI ──
if __name__ == '__main__':
    for team in ['葡萄牙', '民主刚果', '英格兰', '克罗地亚', '加纳', '巴拿马', '乌兹别克斯坦', '哥伦比亚']:
        impact = check_injuries(team)
        print(f'{team}: {impact.overall} (loss={impact.total_weight_loss:.1f}, adj={impact.confidence_adj})')
