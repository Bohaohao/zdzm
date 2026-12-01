# -*- coding: utf-8 -*-
"""
法宝与套装。

⚠️ 法宝效果是【终端版偏离设计】，已获作者授权（方案 B）。

策划案原始设计（三篇法宝详细设计与材料来源包 §2 §3）：
  定潮玄印 = 信息辅助：保留正确侧的潮线预警，玩家仍自行走位
  熔脉劫核 = 信息辅助：让团队看到已确认的破韧进压/撤离方向
  两者都明确禁止「伤害、护盾、无敌、延长破韧、生成伤害」

终端版没有空间方位、没有走位、没有队伍语音，这类信息辅助无对应物，
因此改写为同一主题下的数值表达：
  定潮玄印「识潮→定界→回澜」 → 资源循环强化（涨得更快、门槛更低）
  熔脉劫核「识势→成线→裂阵」 → 洞明窗口爆发（看准时机打更痛）

名称、单槽约束和不可叠加沿用策划案；定潮玄印改由龙王五件合成。
"""

TIDE_SEAL = "ART_HG_TIDE_SEAL"
FLAME_CORE = "ART_HG_FLAME_CORE"
TIDE_DUST = "MAT_ARTIFACT_DUST"
TIDE_CORE = "MAT_HG_SEA_EYE_CORE"
TIGER_STAFF_KEY = "EQ_HG_DRAGON_TIGER"
TIGER_STAFF_KEYS = (TIGER_STAFF_KEY, TIGER_STAFF_KEY + "_FORGED")
DRAGON_PIECES = (
    ("EQ_HG_DRAGON_AZURE", "青龙刀", "weapon"),
    (TIGER_STAFF_KEY, "白虎杖", "weapon"),
    ("EQ_HG_DRAGON_TORTOISE", "玄武甲", "body"),
    ("EQ_HG_DRAGON_VERMILION", "朱雀戒", "ring"),
    ("EQ_HG_DRAGON_KIRIN", "麒麟袍", "body"),
)
AFFINITIES = {
    # 相性：(数值字段, Lv1 基值, 每级增量)
    "金": ("atk", 4, 2),
    "木": ("skill_pct", 3, 1),
    "水": ("resource_pct", 4, 1),
    "火": ("hp", 60, 20),
    "土": ("def", 6, 2),
}
ELEMENTS = tuple(AFFINITIES)
MAX_LEVEL = 12


ARTIFACTS = {
    TIDE_SEAL: {
        "key": TIDE_SEAL,
        "name": "定潮玄印",
        "tier": "high",
        "quality": 4,
        "source": "多宝道人合成（龙宫旧潮五件）",
        "desc": "识潮、定界、回澜。潮起潮落，先看清水往哪边走",
        "effect": {
            "resource_gain_mult": 1.15,     # 生势 +15%
            "realm_threshold_delta": -5,    # 洞明阈值 80 → 75
        },
        "deviation": "原为潮线预警提示；终端版无空间方位，改为资源循环强化",
    },
    FLAME_CORE: {
        "key": FLAME_CORE,
        "name": "熔脉劫核",
        "tier": "low_high",
        "quality": 2,
        "source": "牛魔旧战场稀有",
        "desc": "识势、成线、裂阵。看准了那道缝，一击就够",
        "effect": {
            "realm_damage_mult": 1.12,      # 洞明期间伤害 +12%
            "cost_refund": 5,               # 耗势技能返还 5 战势
        },
        "deviation": "原为团队破韧窗口共享；终端版单人无队友，改为洞明爆发",
    },
}

SETS = {
    "EQ_HG_SET_GUARD_T1": {
        "key": "EQ_HG_SET_GUARD_T1",
        "name": "镇守",
        "source": "牛魔旧战场首通",
        "pieces": ["weapon", "helm", "body", "boots"],
        # 2 / 4 件加成（provisional，策划案待决）
        "bonus2": {"def": 40},
        "bonus4": {"hp": 300, "atk": 30},
    },
}


def artifact(key):
    return ARTIFACTS.get(key)


def set_def(key):
    return SETS.get(key)


def active_item(p):
    index = p["active_artifact"]
    return p["artifacts"][index] if index is not None else None


def owns(p, key):
    return any(it["key"] == key for it in p["artifacts"])


def effect_of(p):
    item = active_item(p)
    a = ARTIFACTS.get(item["key"]) if item else None
    return (a or {}).get("effect") or {}


def affinity_bonus(growth):
    """没有培养记录的旧法宝保留原有效果，直到玩家主动升级。"""
    if not growth:
        return None, 0
    stat, base, step = AFFINITIES[growth["element"]]
    scaled = (base + step * (growth["level"] - 1)) * growth["growth"]
    return stat, (scaled + 5) // 10


def active_affinity(p):
    item = active_item(p)
    return affinity_bonus(item.get("growth") if item else None)


def resource_gain_mult(p):
    stat, amount = active_affinity(p)
    base = effect_of(p).get("resource_gain_mult", 1.0)
    return base + amount / 100 if stat == "resource_pct" else base


def skill_damage_mult(p):
    stat, amount = active_affinity(p)
    return 1 + amount / 100 if stat == "skill_pct" else 1.0


def realm_threshold_delta(p):
    return effect_of(p).get("realm_threshold_delta", 0)


def realm_damage_mult(p):
    return effect_of(p).get("realm_damage_mult", 1.0)


def cost_refund(p):
    return effect_of(p).get("cost_refund", 0)


def set_bonus(p):
    """统计身上套装件数，返回 (防御, 生命, 攻击) 加成。"""
    counts = {}
    for it in (p.get("equipped") or {}).values():
        if not it:
            continue
        sk = it.get("set_key")
        if sk:
            counts[sk] = counts.get(sk, 0) + 1
    d = h = a = 0
    for sk, n in counts.items():
        sd = SETS.get(sk)
        if not sd:
            continue
        if n >= 2:
            d += sd["bonus2"].get("def", 0)
            h += sd["bonus2"].get("hp", 0)
            a += sd["bonus2"].get("atk", 0)
        if n >= 4:
            d += sd["bonus4"].get("def", 0)
            h += sd["bonus4"].get("hp", 0)
            a += sd["bonus4"].get("atk", 0)
    return d, h, a
