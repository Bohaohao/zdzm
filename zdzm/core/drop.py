# -*- coding: utf-8 -*-
"""
掉落与结算。

结构来自策划案，数值 provisional：
  profile 划分与保底池  —— tables/drop-and-pity.json
  四字段分离            —— item-growth.json proposal_constraints
  12 字段结算信封        —— drop-and-pity.json settlement_receipt
"""
from collections import Counter
from functools import lru_cache

from zdzm.data.artifacts import TIGER_STAFF_KEYS
from zdzm.data import monsters as MS
from zdzm.data import zones as Z


# ---------------------------------------------------------------- profile 表
# tier 决定品质分布；drop_pct / rare_pct 是我填的 provisional
PROFILES = {
    "HG_DROP_MOUNTAIN_COMMON":    {"tier": "COMMON", "drop": 15, "rare": 1},
    "HG_DROP_MOUNTAIN_ELITE":     {"tier": "ELITE",  "drop": 45, "rare": 8},
    "HG_DROP_MOUNTAIN_MAJOR":     {"tier": "MAJOR",  "drop": 70, "rare": 20},
    "HG_DROP_WATERFALL_COMMON":   {"tier": "COMMON", "drop": 15, "rare": 1},
    "HG_DROP_WATERFALL_ELITE":    {"tier": "ELITE",  "drop": 45, "rare": 8},
    "HG_DROP_MACAQUE_PUBLIC":     {"tier": "PUBLIC", "drop": 100, "rare": 100, "count": 2},
    "HG_DROP_PEACH_COMMON":       {"tier": "COMMON", "drop": 15, "rare": 1},
    "HG_DROP_PEACH_MAJOR":        {"tier": "MAJOR",  "drop": 70, "rare": 20},
    "HG_DROP_CAVE_COMMON":        {"tier": "COMMON", "drop": 15, "rare": 1},
    "HG_DROP_CAVE_MAJOR":         {"tier": "MAJOR",  "drop": 70, "rare": 20},
    "HG_DROP_SEVENSTAR_COMMON":   {"tier": "COMMON", "drop": 15, "rare": 1},
    "HG_DROP_SEVENSTAR_ELITE":    {"tier": "ELITE",  "drop": 45, "rare": 8},
    "HG_DROP_SEVENSTAR_MAJOR":    {"tier": "MAJOR",  "drop": 70, "rare": 20},
    "HG_DROP_PENG_OPTIONAL":      {"tier": "PUBLIC", "drop": 100, "rare": 100, "count": 2},
    "HG_DROP_EASTSEA_COMMON":     {"tier": "COMMON", "drop": 15, "rare": 1},
    "HG_DROP_EASTSEA_ELITE":      {"tier": "ELITE",  "drop": 45, "rare": 8},
    "HG_DROP_JIAO_PUBLIC":        {"tier": "PUBLIC", "drop": 100, "rare": 100, "count": 2},
    "HG_DROP_SHARK_PUBLIC":       {"tier": "PUBLIC", "drop": 100, "rare": 100, "count": 2},
    "HG_DROP_DRAGON_OLD":         {"tier": "DUNGEON", "drop": 100, "rare": 100, "count": 3},
    "HG_DROP_DRAGON_REVERSE":     {"tier": "DUNGEON", "drop": 100, "rare": 100, "count": 3},
}

QUALITY_NAMES = ["普通", "精良", "稀有", "史诗", "传说"]

# 各档次的品质权重（provisional）
QUALITY_WEIGHTS = {
    "COMMON":  [45, 33, 16, 5, 1],
    "ELITE":   [25, 38, 25, 10, 2],
    "MAJOR":   [15, 35, 32, 15, 3],
    "PUBLIC":  [10, 32, 35, 18, 5],
    "DUNGEON": [5, 25, 38, 25, 7],
}

# 保底池：显式登记，禁止静默共用（策划案约束）
PITY = {
    "PITY_HG_COMMON": {"pool": "COMMON", "need": 12, "min_quality": 0},
    "PITY_HG_ELITE":  {"pool": "ELITE",  "need": 4,  "min_quality": 1},
    "PITY_HG_MAJOR":  {"pool": "MAJOR",  "need": 2,  "min_quality": 2},
}

# 部位与基础属性（provisional）
SLOTS = {
    "weapon":   {"name": "武器", "main": "atk", "base": 26, "scale": 0.075},
    "helm":     {"name": "头盔", "main": "def", "base": 12, "scale": 0.070},
    "body":     {"name": "护甲", "main": "def", "base": 20, "scale": 0.070},
    "bracer":   {"name": "护腕", "main": "def", "base": 8,  "scale": 0.060},
    "belt":     {"name": "腰带", "main": "def", "base": 7,  "scale": 0.060},
    "boots":    {"name": "靴",   "main": "def", "base": 9,  "scale": 0.060},
    "amulet":   {"name": "项链", "main": "hp",  "base": 40, "scale": 0.080},
    "ring":     {"name": "戒指", "main": "crit", "base": 2, "scale": 0.030},
}

PREFIX = ["锋锐的", "厚重的", "灵动的", "凶戾的", "沉稳的", "残缺的"]
WEAPON_NAME = "长兵"

# §7.2：装备品质只决定条数；每条独立抽类型、品质和档内幅度。
_AFFIX_COUNT = (0, 2, 3, 4, 5)
_AFFIX_QUALITY_WEIGHTS = (50, 30, 14, 5, 1)
_AFFIX_POOL = {
    "weapon": ("atk", "crit", "aps_pct", "lifesteal_pct"),
    "amulet": ("hp", "def", "crit", "lifesteal_pct", "dr_pct"),
    "ring": ("atk", "hp", "aps_pct", "lifesteal_pct"),
    **dict.fromkeys(("helm", "body", "belt"), ("hp", "def", "atk", "dr_pct")),
    **dict.fromkeys(("bracer", "boots"), ("aps_pct", "hp", "def", "crit")),
}
_STAFF_AFFIX_POOL = ("matk", "crit", "lifesteal_pct", "dr_pct")
_FLAT_AFFIX_RANGES = ((8, 10), (11, 14), (15, 20), (22, 28), (30, 38))
_PCT_AFFIX_RANGES = {
    "crit":         ((5, 9), (10, 14), (15, 19), (20, 24), (25, 30)),
    "aps_pct":      ((10, 14), (15, 19), (20, 25), (26, 32), (33, 40)),
    "lifesteal_pct": ((10, 14), (15, 19), (20, 24), (25, 29), (30, 35)),
    "dr_pct":       ((5, 8), (9, 12), (13, 16), (17, 20), (21, 25)),
}


def monster_profile(region, monster_key):
    monster = MS.get(monster_key)
    tier = monster["tier"]
    return monster.get("pool") if tier == "BOSS" else "HG_DROP_%s_%s" % (region, tier)


def _base_item_value(slot, level, quality):
    value = slot["base"] * (1 + slot["scale"] * max(0, level - 1)) * (1 + quality * 0.22)
    return int(round(value, 1))


def _affix_means(level, profile_counts):
    """按预期掉落件数加权，和玩家当前保底、实际掷出的装备无关。"""
    mass = [0.0] * len(QUALITY_NAMES)
    for profile, encounters in profile_counts.items():
        pf = PROFILES.get(profile)
        if pf is None:
            continue
        tier = pf["tier"]
        pity = PITY.get("PITY_HG_" + tier)
        forced = 1 / pity["need"] if pity else 0
        floor = pity["min_quality"] if pity else 0
        count = pf.get("count", 1)
        expected = encounters * (1 - forced) * pf["drop"] / 100 * count
        guaranteed = encounters * forced * max(1, count)
        weights = QUALITY_WEIGHTS[tier]
        total = sum(weights)
        for qi, weight in enumerate(weights):
            mass[qi] += expected * weight / total
            mass[max(floor, qi)] += guaranteed * weight / total

    total = sum(mass)
    sums, slots = Counter(), Counter()
    for slot in SLOTS.values():
        stat = slot["main"]
        if stat not in _PCT_AFFIX_RANGES:
            sums[stat] += sum(w * _base_item_value(slot, level, qi) for qi, w in enumerate(mass))
            slots[stat] += 1
    return {stat: value / (total * slots[stat]) for stat, value in sums.items()}


@lru_cache(maxsize=None)
def _stage_affix_means(stage_key):
    stage = Z.get(stage_key)
    counts = Counter(monster_profile(stage["region"], monster_key)
                     for wave in stage["waves"] for monster_key in wave)
    return _affix_means(stage["level"], counts)


@lru_cache(maxsize=64)
def _profile_affix_means(profile_key, level):
    return _affix_means(level, {profile_key: 1})


def _roll_affixes(pool, count, means, rng):
    rolls = []
    for _ in range(count):
        stat = rng.choice(pool)
        quality = quality_index(_AFFIX_QUALITY_WEIGHTS, rng)
        if stat in _PCT_AFFIX_RANGES:
            value = rng.randint(*_PCT_AFFIX_RANGES[stat][quality]) / 10
        else:
            # 法攻沿用同阶段的武器数值曲线，不写入物攻。
            mean = means["atk" if stat == "matk" else stat]
            value = max(1, round(mean * rng.randint(*_FLAT_AFFIX_RANGES[quality]) / 100))
        rolls.append({"stat": stat, "quality": quality, "value": value})
    return rolls


def quality_index(weights, rng):
    return rng.weighted([(i, w) for i, w in enumerate(weights)])


def migrate_tiger_staff(item):
    """纠正旧版白虎杖的属性，不改词条品质、顺序或抽取位置。"""
    if item.get("item_key") not in TIGER_STAFF_KEYS or item.get("main") != "atk":
        return
    item["main"] = "matk"
    for roll in item.get("affixes") or ():
        if roll["stat"] == "atk":
            roll["stat"] = "matk"
        elif roll["stat"] == "aps_pct":
            quality = roll["quality"]
            lo, hi = _PCT_AFFIX_RANGES["aps_pct"][quality]
            start, end = _PCT_AFFIX_RANGES["dr_pct"][quality]
            fraction = (roll["value"] * 10 - lo) / (hi - lo)
            roll["stat"] = "dr_pct"
            roll["value"] = round((start + fraction * (end - start)) / 10, 1)


def make_item(profile_key, level, rng, min_quality=0, *, stage_key=None, named=None):
    pf = PROFILES[profile_key]
    qi = quality_index(QUALITY_WEIGHTS[pf["tier"]], rng)
    if qi < min_quality:
        qi = min_quality
    slot = rng.choice(list(SLOTS.keys()))
    prefix = PREFIX[rng.randint(0, len(PREFIX) - 1)]
    serial = rng.randint(1, 999999)
    # 具名装备仍消耗原随机流的同一组抽取，不挪动后续掉落。
    if named is not None:
        item_key, name, slot, qi = named
    else:
        item_key = None
        name = prefix + (WEAPON_NAME if slot == "weapon" else SLOTS[slot]["name"])
    is_staff = item_key in TIGER_STAFF_KEYS
    sd = SLOTS[slot]
    item = {
        "instance_id": "itm_%06d" % serial,
        "name": name,
        "slot": slot,
        "slot_name": sd["name"],
        "quality": qi,
        "quality_name": QUALITY_NAMES[qi],
        "ilvl": level,
        "main": "matk" if is_staff else sd["main"],
        "value": _base_item_value(sd, level, qi),
    }
    if item_key is not None:
        item["item_key"] = item_key
    count = _AFFIX_COUNT[qi]
    if count:
        means = (_stage_affix_means(stage_key) if stage_key is not None
                 else _profile_affix_means(profile_key, level))
        # 只派生，不推进结算随机流；整数标签跨进程稳定。
        pool = _STAFF_AFFIX_POOL if is_staff else _AFFIX_POOL[slot]
        item["affixes"] = _roll_affixes(pool, count, means, rng.fork(serial))
    return item


def roll(state, profile_key, level, rng, *, stage_key=None, fixed_first=None):
    """返回 (settlements, receipts)。

    settlement 四字段：quality / rare_eligibility / pity_progress / ownership
    receipt 12 字段：结算信封，单人版也生成，为联机预留
    """
    pf = PROFILES.get(profile_key)
    if not pf:
        return [], []
    tier = pf["tier"]
    pool_key = "PITY_HG_" + tier if ("PITY_HG_" + tier) in PITY else None

    settlements, receipts = [], []

    # 1) 保底判定
    forced = False
    if pool_key:
        meta = PITY[pool_key]
        prog = state.setdefault("pity", {}).setdefault(pool_key, 0)
        prog += 1
        state["pity"][pool_key] = prog
        if prog >= meta["need"]:
            forced = True
            state["pity"][pool_key] = 0

    # 2) 概率判定
    hit = rng.chance(pf["drop"]) or forced
    count = pf.get("count", 1) if hit else 0
    if forced and count == 0:
        count = 1

    min_q = PITY[pool_key]["min_quality"] if (forced and pool_key) else 0

    for i in range(count):
        item = make_item(profile_key, level, rng, min_q, stage_key=stage_key,
                         named=fixed_first if i == 0 else None)
        rare_ok = rng.chance(pf["rare"])
        settlements.append({
            "quality": item["quality"],
            "rare_eligibility": {"eligible": rare_ok, "reason": profile_key},
            "pity_progress": {
                "pool": pool_key,
                "value": state["pity"].get(pool_key, 0) if pool_key else 0,
                "forced": forced,
            },
            "ownership": {"scope": "character", "owner_id": state.get("char_id", "local")},
            "item": item,
        })
        receipts.append({
            "source_profile": profile_key,
            "encounter_instance_id": state.get("encounter_id", "enc_local"),
            "actor_id": state.get("char_id", "local"),
            "qualification_snapshot_id": "qs_local",
            "drop_roll_id": "roll_%s" % item["instance_id"],
            "event_id": "evt_%s" % item["instance_id"],
            "resource_table_version": "v1",
            "schema_version": 1,
            "owner_scope": "character",
            "reward_slot_key": "slot_%d" % i,
            "pity_pool_key": pool_key,
            "receipt_id": "rc_%s" % item["instance_id"],
        })
    return settlements, receipts
