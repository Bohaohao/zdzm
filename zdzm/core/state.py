# -*- coding: utf-8 -*-
"""Actor 创建与属性重算。

重算顺序照策划案 `18-成长系统进度…契约.md` §三：
  等级裸装基础层 -> 装备 -> 强化/进阶 -> 套装/法宝/宠物 -> 临时战斗状态
M1 只有第一层。

取整规则照同一节：「先保留完整定点值，最终写入战斗属性时统一四舍五入」。
"""
from zdzm.data import classes as C
from zdzm.data import monsters as M

LIFESTEAL_CAP = 8.0
EQUIP_DR_CAP = 10.0


def make_player(cls_key="C01", level=1, actor_id="p1", nickname=""):
    cls = C.CLASSES[cls_key]
    disp = nickname.strip() or cls["name"]
    a = {
        "id": actor_id,
        "side": "player",
        "cls": cls_key,
        "name": disp,                   # 玩家显示名 = 昵称（战斗日志等全用这个）
        "nickname": disp,               # 存档列表用
        "level": level,

        # 战斗资源（临时态，不入存档）
        "ultimate": 0.0,
        "combo": 0,
        "combo_expire_at": 0.0,
        "last_valid_attack_at": 0.0,

        # 技能
        "skills": {},                   # {skill_key: level}
        "loadout": [],                  # 5 个主动槽（技能键）
        "passives": {},                 # {passive_key: level}
        "skill_points": 0,
        "cd": {},                       # {skill_key: ready_at}
        "casting": None,                # {"skill": key, "done_at": t}
        "dr_buff": None,                # {"until": t, "value": pct}
        "debuffs": {},                  # 施加给目标的（M2 只有 def_down）

        # P01 势行不滞
        "p01_until": 0.0,
        "p01_bonus": 0,
        # P05 守意归元
        "p05_meter": 0.0,
        "p05_icd_until": 0.0,

        # 时间轴
        "next_attack_at": 0.0,
        "gcd_ready_at": 0.0,

        "buffs": [],
        "damage_done": 0,
        "hits": 0,

        # 装备与背包
        "equipped": {},                 # {slot: item}
        "bag": [],                      # [item]
        "gold": 0,
        "xp": 0,

        # 法宝与进度
        "active_artifact": None,        # 下标；法宝只追加，不重新编号
        "artifacts": [],                # [{key, growth?}]
        "materials": {},
        "raid_marks": 0,
        "ox_receipts": [],
        "common": {},                   # 通用被动 {key: level}
        "unlocked": [],
        "instance_clears": [],
    }
    recalc(a)
    reset_vitals(a)
    return a


def reset_vitals(a):
    """恢复到新角色的生命和战斗资源起点。"""
    a.update(alive=True, hp=a["max_hp"], resource=0, realm=False)


def recalc(a):
    """幂等重算：任何一次重算都必须和初始化一次结果一致。

    顺序照 18 号契约 §三：等级裸装 -> 装备（强化主属性与词条）-> 套装 -> 临时。
    """
    cls = C.CLASSES[a["cls"]]
    lv = a["level"]
    stats = {
        "hp": cls["base_hp"] + cls["hp_per_lvl"] * (lv - 1),
        "atk": cls["base_atk"] + cls["atk_per_lvl"] * (lv - 1),
        "def": cls["base_def"] + cls["def_per_lvl"] * (lv - 1),
        "crit": float(cls["crit"]),
        "aps_pct": 0.0, "lifesteal_pct": 0.0, "dr_pct": 0.0,
    }
    mdf = cls["base_mdef"] + cls["mdef_per_lvl"] * (lv - 1)

    for it in (a.get("equipped") or {}).values():
        if not it:
            continue
        main = it["main"]
        if main in stats:
            stats[main] += it["value"] * (1 + it.get("plus", 0) * 0.04)
        if affixes := it.get("affixes"):
            for roll in affixes:
                stat = roll["stat"]
                if stat in stats:
                    stats[stat] += roll["value"]

    from zdzm.data import artifacts as A
    stat, bonus = A.active_affinity(a)
    if stat in ("atk", "def", "hp"):
        stats[stat] += bonus
    hp, atk, df, crit = stats["hp"], stats["atk"], stats["def"], stats["crit"]

    # 套装加成
    sd, sh, sa = A.set_bonus(a)
    df += sd
    hp += sh
    atk += sa

    # 通用被动（百分比，最后乘）——所有职业共享的面板属性
    from zdzm.data import common_passives as CP
    cm = CP.multipliers(a)
    hp *= cm["hp"]
    crit += cm["crit"]

    # 资源上限按职业兑现（破妄=战势）
    base_max = cls["resource_max"]
    a["resource_max"] = round(base_max * cm["res_max"])
    kind = cls.get("resource_kind", "pool")
    if kind == "threshold":
        # 阈值型：上限提高必须同步抬高阈值，否则等于变相降低触发难度
        a["realm_threshold"] = round(cls["realm_threshold"] * cm["res_max"])
    else:
        # 池型：上限就是可用量，没有阈值概念
        a["realm_threshold"] = cls.get("realm_threshold", 0)

    a["max_hp"] = round(hp)
    a["atk"] = round(atk)
    a["def"] = round(df)
    a["mdef"] = round(mdf)
    a["aps"] = cls["aps"] * (1 + stats["aps_pct"] / 100)
    a["lifesteal_pct"] = min(LIFESTEAL_CAP, round(stats["lifesteal_pct"], 1))
    a["dr_pct"] = min(EQUIP_DR_CAP, round(stats["dr_pct"], 1))
    a["crit"] = round(crit, 1)
    a["crit_mult"] = cls["crit_mult"]
    if a.get("hp", 0) > a["max_hp"]:
        a["hp"] = a["max_hp"]
    return a


def make_monster(key, actor_id="m1", level=None):
    """按等级生成怪物（数值走 data.monsters.scale）。"""
    a = M.scale(key, level or 1)
    a["id"] = actor_id
    return a


def is_player(a):
    return a.get("side") == "player"


def resource_pct(a):
    if not is_player(a):
        return 0.0
    return a["resource"] / float(C.CLASSES[a["cls"]]["resource_max"])
