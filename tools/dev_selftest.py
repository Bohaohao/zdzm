# -*- coding: utf-8 -*-
"""M1 机制自检：验证策划案里的时间规则是否被正确实现。

    python3 selftest.py
"""
import json
import os
import sys
import tempfile

# 测试一律用临时 HOME：绝不读写真存档（DESIGN §13.5）
os.environ["HOME"] = tempfile.mkdtemp(prefix="zdzm-selftest-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


from zdzm.core.rng import Rng
from zdzm.core.state import make_player, make_monster
from zdzm.core.combat import Battle
from zdzm.data import classes as C

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("%s %-42s %s" % ("✓" if cond else "✗", name, detail if not cond else ""))


def new_battle(seed=1, mon="shan_hou"):
    p = make_player("C01", 1)
    b = Battle(p, lambda: make_monster(mon), Rng(seed))
    return p, b


def last_attack(b):
    return [e for e in b.events if e["kind"] == "attack"][-1]


# ---------------------------------------------------------------- 1. 属性重算
p = make_player("C01", 1)
check("Lv1 破妄 生命 = 620", p["max_hp"] == 620, "实际 %s" % p["max_hp"])
check("Lv1 破妄 物攻 = 48", p["atk"] == 48, "实际 %s" % p["atk"])
check("Lv1 破妄 物防 = 22", p["def"] == 22, "实际 %s" % p["def"])

p20 = make_player("C01", 20)
check("Lv20 破妄 生命 = 1912", p20["max_hp"] == 620 + 68 * 19,
      "实际 %s" % p20["max_hp"])
check("Lv20 破妄 物攻 = 156", p20["atk"] == round(48 + 5.7 * 19),
      "实际 %s" % p20["atk"])

# 幂等方面：重算两次结果必须相同
from zdzm.core.state import recalc
before = (p20["max_hp"], p20["atk"], p20["def"])
recalc(p20)
recalc(p20)
after = (p20["max_hp"], p20["atk"], p20["def"])
check("属性重算幂等", before == after, "%s != %s" % (before, after))

# 首只怪的下次行动尚在队列时，玩家击杀它，下一只同 ID 的怪出场。
first = make_monster("shan_hou")
first.update(hp=60, max_hp=60, aps=0.5)
second = make_monster("shi_pi")
second["aps"] = 1.0
enemies = iter((first, second))
starter = make_player("C01", 1)
starter["crit"] = 0
wave = Battle(starter, lambda: next(enemies, None), Rng(7))
events = wave.run(2.5)
check("首只怪出场即可攻击",
      [e["t"] for e in events if e["kind"] == "hurt" and e["name"] == first["name"]] == [0.0])
second_at = next(e["t"] for e in events if e["kind"] == "spawn" and e["name"] == second["name"])
second_hits = [e["t"] for e in events if e["kind"] == "hurt" and e["name"] == second["name"]]
check("下一只怪只按自己的攻速行动", second_hits == [second_at, round(second_at + 1, 3)],
      "实际 %s" % second_hits)

# ---------------------------------------------------------------- 2. 连段生势
p, b = new_battle(seed=1, mon="dummy")
gains = []
for i in range(6):
    b.tl.now = i * 0.83
    b._player_act(p)
    gains.append(last_attack(b)["gain"])
check("普攻生势序列 = 4/4/7 循环", gains == [4, 4, 7, 4, 4, 7], "实际 %s" % gains)

# ---------------------------------------------------------------- 3. 连段窗口
p, b = new_battle(seed=1, mon="dummy")
b.tl.now = 0.0
b._player_act(p)          # 1 段
b.tl.now = 0.83
b._player_act(p)          # 2 段
b.tl.now = 0.83 + 1.5     # 超过 1.4 秒窗口
b._player_act(p)
seg = last_attack(b)["combo"]
check("超过 1.4 秒窗口连段重置", seg == 1, "实际回到第 %d 段" % seg)

# ---------------------------------------------------------------- 4. 战势上限与溢出
p, b = new_battle(seed=1, mon="dummy")
p["resource"] = 98
b.tl.now = 0.0
b._player_act(p)
ev = last_attack(b)
check("战势不超过 100", p["resource"] == 100, "实际 %s" % p["resource"])
check("溢出部分被丢弃", ev["overflow"] == 2, "溢出 %s，应为 2（98+4-100）" % ev["overflow"])

# ---------------------------------------------------------------- 5. 断循环衰减
p, b = new_battle(seed=1)
p["resource"] = 50
p["last_valid_attack_at"] = 0.0
b.tl.now = 3.9
b._on_decay("p1")
check("3.9 秒未攻击不衰减", p["resource"] == 50, "实际 %s" % p["resource"])

p["last_valid_attack_at"] = 0.0
b.tl.now = 4.0
b._on_decay("p1")
check("4.0 秒开始衰减，每 0.5 秒 -6", p["resource"] == 44, "实际 %s" % p["resource"])

p["last_valid_attack_at"] = 0.0
b.tl.now = 4.5
b._on_decay("p1")
check("第二次衰减再 -6", p["resource"] == 38, "实际 %s" % p["resource"])

# 恢复攻击后停止衰减
p["resource"] = 30
p["last_valid_attack_at"] = 10.0
b.tl.now = 10.5
b._on_decay("p1")
check("攻击后不衰减", p["resource"] == 30, "实际 %s" % p["resource"])

# ---------------------------------------------------------------- 6. 洞明阈值
p, b = new_battle(seed=1, mon="dummy")
p["resource"] = 76
b.tl.now = 0.0
b._player_act(p)          # +4 → 80
check("战势到 80 进入洞明", p["realm"] is True, "战势 %s，realm %s" % (p["resource"], p["realm"]))
check("洞明事件已产出",
      any(e["kind"] == "realm" and e["state"] == "enter" for e in b.events))

# ---------------------------------------------------------------- 7. 时间轴精度
from zdzm.core.timeline import Timeline
tl = Timeline()
tl.now = 0.0
tl.push(1.0, "x")
tl.push(0.5, "y")
tl.push(0.5, "z")
order = []
while not tl.empty():
    k, _ = tl.pop()
    order.append((round(tl.now, 3), k))
check("事件按时间排序", order == [(0.5, "y"), (0.5, "z"), (1.0, "x")], str(order))

# ---------------------------------------------------------------- 8. 技能
from zdzm.core.ai import Ai
from zdzm.data.skills import SKILLS, PASSIVES

p, b = new_battle(seed=1, mon="dummy")
p["skills"]["C01_A02"] = 5
p["skills"]["C01_A06"] = 5
p["skills"]["C01_A01"] = 5
p["resource"] = 100
p["realm"] = True          # 直接构造洞明态（正常流程由 _check_realm 维护）
b.tl.now = 0.0
b._resolve_skill(p, "C01_A02")
ev = [e for e in b.events if e["kind"] == "skill"][-1]
check("贯心式 Lv5 主击系数 245%", SKILLS["C01_A02"]["mult"][4] == 2.45)
check("贯心式扣 30 战势", ev["cost"] == 30)
check("洞明时追加伤害", ev["add"] > 0, "追加 %s" % ev["add"])
check("洞明追加后退出洞明标记", p["realm"] is False)
check("技能进入冷却", p["cd"]["C01_A02"] > 0)

# 冷却期间不能再选
p["resource"] = 100
pick = Ai().choose(b, p)
check("冷却中不会被选中", pick != "C01_A02", "选中了 %s" % pick)

# ---------------------------------------------------------------- 9. P01 势行不滞
p, b = new_battle(seed=1, mon="dummy")
p["skills"]["C01_A02"] = 1
p["skills"]["C01_A01"] = 1
p["passives"]["C01_P01"] = 3
p["resource"] = 100
b.tl.now = 0.0
b._resolve_skill(p, "C01_A02")
check("P01 在耗势后挂上加值", p["p01_bonus"] == PASSIVES["C01_P01"]["extra_gain"][2],
      "bonus=%s" % p["p01_bonus"])
b.tl.now = 1.0
r_before = p["resource"]
b._resolve_skill(p, "C01_A01")
ev = [e for e in b.events if e["kind"] == "skill"][-1]
check("P01 让下一个生势技能多吃 4 点",
      ev["gain"] == SKILLS["C01_A01"]["gain"][0] + 4, "实际 +%s" % ev["gain"])
check("P01 加值用掉后清零", p["p01_bonus"] == 0)

# ---------------------------------------------------------------- 10. P05 守意归元
p, b = new_battle(seed=1)
p["passives"]["C01_P05"] = 5
p["hp"] = 1000
p["max_hp"] = 2592
b.tl.now = 0.0
b._apply_p05(p, 50)
check("P05 消耗满 50 触发回血", p["hp"] > 1000, "hp=%s" % p["hp"])
check("P05 触发后进入 8 秒内置冷却", p["p05_icd_until"] == 8.0)
r1 = p["hp"]
b.tl.now = 1.0
b._apply_p05(p, 50)
check("P05 冷却中不重复回血", p["hp"] == r1, "hp=%s" % p["hp"])

# ---------------------------------------------------------------- 11. 前摇
p, b = new_battle(seed=1, mon="dummy")
p["skills"]["C01_A03"] = 1
p["resource"] = 0
b.tl.now = 0.0
b._start_skill(p, "C01_A03")
check("叠锋三破前摇 0.80 秒", abs(p["casting"]["done_at"] - 0.80) < 1e-6,
      "done_at=%s" % p["casting"]["done_at"])
check("读条期间不会再行动", b._player_act(p) is None)

# ---------------------------------------------------------------- 12. 关卡结构
from zdzm.data import zones as Z
from zdzm.core import drop

check("花果山共 18 关", len(Z.ORDER) == 18, "实际 %d" % len(Z.ORDER))
check("首关是 1-1", Z.first_key() == "1-1")
check("末关是 6-4", Z.last_key() == "6-4")
check("每关波次非空",
      all(Z.STAGES[k]["waves"] for k in Z.ORDER))
boss_like = [k for k in Z.ORDER if Z.STAGES[k]["type"] in ("BOSS", "OPTIONAL")]
check("BOSS 级遭遇 4 个（含鹏魔王可选）", len(boss_like) == 4, str(boss_like))
major_stages = [k for k in Z.ORDER if Z.STAGES[k]["type"] == "MAJOR"]
check("MAJOR 关 4 个", len(major_stages) == 4, str(major_stages))

# ---------------------------------------------------------------- 13. 掉落
from zdzm.core.campaign import Campaign

boss_pools = {
    "mi_hou_wang": "HG_DROP_MACAQUE_PUBLIC",
    "peng_mo": "HG_DROP_PENG_OPTIONAL",
    "jiao_mo": "HG_DROP_JIAO_PUBLIC",
    "sha_mo": "HG_DROP_SHARK_PUBLIC",
}
wrong_sources = []
for stage in Z.STAGES.values():
    camp = Campaign(make_player("C01", 20), Rng(7), stage=stage["key"])
    mon = camp.battle.monster
    while mon is not None:
        tier = mon["tier"]
        if tier == "BOSS":
            expected = [(boss_pools[mon["key"]], None)] * 2
        else:
            pity_key = "PITY_HG_" + tier
            camp.p["pity"][pity_key] = drop.PITY[pity_key]["need"] - 1
            expected = [("HG_DROP_%s_%s" % (stage["region"], tier), pity_key)]
        start = len(camp.receipts)
        camp.on_kill(mon)
        actual = [(r["source_profile"], r["pity_pool_key"]) for r in camp.receipts[start:]]
        if actual != expected:
            wrong_sources.append("%s %s: %s" % (stage["key"], mon["key"], actual))
        mon = camp.spawn()
check("各关按实际击杀来源结算掉落", not wrong_sources, "; ".join(wrong_sources))

rng = Rng(7)
st = {"char_id": "t", "pity": {}}
settlements, receipts = drop.roll(st, "HG_DROP_MACAQUE_PUBLIC", 6, rng)
check("BOSS 必掉", len(settlements) >= 2, "实际 %d" % len(settlements))
check("四字段齐全",
      all(set(s.keys()) >= {"quality", "rare_eligibility", "pity_progress", "ownership"}
          for s in settlements))
check("品质与稀有资格是独立字段",
      settlements[0]["quality"] != settlements[0]["rare_eligibility"])
rc = receipts[0]
need = ["source_profile", "encounter_instance_id", "actor_id",
        "qualification_snapshot_id", "drop_roll_id", "event_id",
        "resource_table_version", "schema_version", "owner_scope",
        "reward_slot_key", "pity_pool_key", "receipt_id"]
check("结算信封 12 字段", all(k in rc for k in need),
      "缺 %s" % [k for k in need if k not in rc])

# 保底：COMMON 池 12 次必出
st2 = {"char_id": "t", "pity": {}}
hits = 0
for _ in range(12):
    s2, _ = drop.roll(st2, "HG_DROP_MOUNTAIN_COMMON", 1, rng)
    hits += len(s2)
check("12 次判定至少出 1 件（硬保底）", hits >= 1, "实际 %d" % hits)

# 不同池互不共用
st3 = {"char_id": "t", "pity": {}}
drop.roll(st3, "HG_DROP_MOUNTAIN_COMMON", 1, rng)
check("COMMON 与 ELITE 保底池分离",
      "PITY_HG_COMMON" in st3["pity"] and "PITY_HG_ELITE" not in st3["pity"])

# ---------------------------------------------------------------- 14. push 推进
pp = make_player("C01", 1)
camp = Campaign(pp, Rng(1), mode="push", stage="6-4")
camp.on_stage_clear()
check("最后一关 push 后停在城镇结算", camp.mode == "town", "实际 %s" % camp.mode)
camp2 = Campaign(pp, Rng(1), mode="push", stage="1-1")
camp2.on_stage_clear()
check("push 推进到下一关", camp2.stage == "1-2", "实际 %s" % camp2.stage)

# ---------------------------------------------------------------- 15. 装备
from zdzm.core import gear, storage, workshop
from zdzm.data import artifacts as A

pg = make_player("C01", 1)
base_atk = pg["atk"]
w = {"instance_id": "i1", "name": "测试长兵", "slot": "weapon", "quality": 2,
     "main": "atk", "value": 40, "ilvl": 1}
pg["equipped"]["weapon"] = w
recalc(pg)
check("装备加成进入攻击", pg["atk"] == base_atk + 40, "atk=%s" % pg["atk"])

p1 = make_player("C01", 1)
p2 = make_player("C01", 1)
p2["equipped"]["weapon"] = w
recalc(p2)
check("有武器战力更高", gear.power(p2) > gear.power(p1),
      "%.0f vs %.0f" % (gear.power(p2), gear.power(p1)))

# 自动装备：更好的才换
pg2 = make_player("C01", 1)
good = {"instance_id": "i2", "name": "好武器", "slot": "weapon", "quality": 4,
        "main": "atk", "value": 100, "ilvl": 1}
bad = {"instance_id": "i3", "name": "烂武器", "slot": "weapon", "quality": 0,
       "main": "atk", "value": 5, "ilvl": 1}
ok1, _ = gear.try_equip(pg2, good)
ok2, _ = gear.try_equip(pg2, bad)
check("好装备自动穿上", ok1 is True)
check("差装备不换", ok2 is False)
check("身上还是好武器", pg2["equipped"]["weapon"]["name"] == "好武器")

# 戒指两个槽
pg3 = make_player("C01", 1)
r1 = {"instance_id": "i4", "name": "戒指A", "slot": "ring", "quality": 2,
      "main": "crit", "value": 3, "ilvl": 1}
r2 = {"instance_id": "i5", "name": "戒指B", "slot": "ring", "quality": 3,
      "main": "crit", "value": 5, "ilvl": 1}
gear.equip(pg3, r1, "ring1")
gear.equip(pg3, r2, "ring2")
check("两个戒指槽都能用",
      pg3["equipped"]["ring1"]["name"] == "戒指A" and pg3["equipped"]["ring2"]["name"] == "戒指B")

# 强化安全
pg4 = make_player("C01", 1)
pg4["gold"] = 10 ** 6
item = {"instance_id": "i6", "name": "强化测试", "slot": "weapon", "quality": 2,
        "main": "atk", "value": 50, "ilvl": 1}
pg4["equipped"]["weapon"] = item
for _ in range(20):
    gear.strengthen(pg4, item)
check("强化上限 15", item["plus"] == 15, "plus=%s" % item["plus"])
check("强化不会降级或归零", item["plus"] == 15)

# 分解收益按部位、物品等级、品质计算。
salvage_p = make_player()
quoted = []
for slot, lv, q in (
        ("weapon", 1, 0), ("helm", 8, 1), ("body", 5, 2), ("ring", 12, 3),
        ("bracer", 1, 4), ("belt", 16, 0), ("boots", 20, 1), ("amulet", 4, 2)):
    part = dict(good, slot=slot, ilvl=lv, quality=q)
    salvage_p["bag"] = [part]
    quoted.append(workshop.salvage_quote(salvage_p, part)[1])
iron, silk = workshop.MAT_IRON, workshop.MAT_SILK
check("各槽分解按等级和品质给精铁或灵绸，史诗 1 尘、传说 2 尘",
      quoted == [{iron: 1}, {iron: 3}, {iron: 4}, {iron: 6, A.TIDE_DUST: 1},
                 {silk: 5, A.TIDE_DUST: 2}, {silk: 4}, {silk: 6}, {silk: 3}])

dragon = dict(good, item_key=A.DRAGON_PIECES[0][0], ilvl=12, quality=3)
enhanced = dict(dragon, instance_id="salvage_plus", plus=2)
locked = dict(bad, instance_id="salvage_locked", locked=True)
salvage_p.update(bag=[enhanced, bad, locked, dragon], equipped={"weapon": good},
                 gold=100, materials={A.TIDE_DUST: 5})
workshop.salvage(salvage_p, workshop.salvage_quote(salvage_p))
check("批量分解跳过锁定和强化，消耗普通装备与龙王原件，不给金币",
      salvage_p["bag"] == [enhanced, locked] and salvage_p["gold"] == 100
      and salvage_p["materials"] == {iron: 7, A.TIDE_DUST: 6})
refused = not any(workshop.salvage_quote(salvage_p, it)[0] for it in (locked, good))
workshop.salvage(salvage_p, workshop.salvage_quote(salvage_p, enhanced))
check("可单拆已强化的合成原件，单拆不能消耗已锁或已穿装备",
      refused and salvage_p["bag"] == [locked] and salvage_p["equipped"] == {"weapon": good}
      and salvage_p["materials"] == {iron: 13, A.TIDE_DUST: 7})

# 存档往返
ps = make_player("C01", 5)
ps["gold"] = 1234
ps["equipped"]["weapon"] = dict(w)
ps["bag"].append(dict(bad))
ps["char_id"] = "selftest_char"
path = storage.save(ps)
data = storage.load("selftest_char")
p6 = make_player("C01", 1)
storage.apply(p6, data)
recalc(p6)
check("存档读回等级", p6["level"] == 5, "level=%s" % p6["level"])
check("存档读回金币", p6["gold"] == 1234)
check("存档读回装备", p6["equipped"]["weapon"]["name"] == "测试长兵")
check("存档读回背包", len(p6["bag"]) == 1)
import os as _os
_os.remove(path)

# ---------------------------------------------------------------- 16. 连败暂停
pp2 = make_player("C01", 1)
pp2["gold"] = 10000
pp2["xp"] = 10000
# 用必死场景：Lv1 刷东海，退回的仍是东海入口。
camp3 = Campaign(pp2, Rng(1), mode="town")
camp3.farm_region("EASTSEA")
camp3.run(180)
check("连续死亡 5 次触发暂停", camp3.paused is True,
      "死亡 %d 次 streak %d" % (camp3.deaths, camp3.death_streak))
# 第 5 次死亡不能只喊损失不扣钱：单独构造一次确定性死亡
pz = make_player("C01", 1)
pz["gold"] = 10000
pz["xp"] = 0
pz["alive"] = False
cz = Campaign(pz, Rng(1), mode="town")
cz.farm_region("MOUNTAIN")
cz.death_streak = 4
cz.on_death()
check("第 5 次死亡也结算惩罚并复活",
      pz["alive"] and pz["gold"] == 9500 and cz.paused,
      "alive=%s gold=%s paused=%s" % (pz["alive"], pz["gold"], cz.paused))
t_before = camp3.t
camp3.run(t_before + 600)
check("暂停后不再推进", camp3.t == t_before, "%s -> %s" % (t_before, camp3.t))
camp3.resume()
check("resume 清零连败", camp3.paused is False and camp3.death_streak == 0)

# 通关要重置连败
camp4 = Campaign(make_player("C01", 20), Rng(2), mode="town")
camp4.farm_region("MOUNTAIN")
camp4.death_streak = 3
for _ in range(2):
    camp4.on_stage_clear()
before_round_end = camp4.death_streak
camp4.on_stage_clear()
check("整轮通过才重置刷图连败",
      before_round_end == 3 and camp4.death_streak == 0 and camp4.stage == "1-1")

retry_p = make_player()
retry_p.update(char_id="push_retry", gold=1000, hp=0, alive=False, resource=72, realm=True)
retry_camp = Campaign(retry_p, Rng(3), mode="push", stage="1-3")
retry_camp.on_death()
check("推图 1-3 阵亡后满状态从 1-1 第一波开始，立刻保存回退点",
      retry_camp.stage == "1-1" and retry_camp.battle.monster["key"] == "shan_hou"
      and retry_p["hp"] == retry_p["max_hp"] and retry_p["resource"] == 0
      and not retry_p["realm"] and retry_p["gold"] == 950
      and storage.load("push_retry")["stage"] == "1-1")
streaks = []
for _ in range(4):
    retry_camp.on_stage_clear()
    retry_camp.on_stage_clear()
    streaks.append((retry_camp.stage, retry_camp.death_streak))
    retry_p["alive"] = False
    retry_camp.on_death()
check("推图重打前两关不冲掉连败，第五死仍在区域入口暂停",
      streaks == [("1-3", n) for n in range(1, 5)]
      and retry_camp.stage == "1-1" and retry_camp.paused and retry_camp.deaths == 5)
later = Campaign(make_player(), Rng(3), mode="push", stage="2-3")
later.on_death()
entry = later.stage
for _ in range(3):
    later.on_stage_clear()
check("后续区域只退到本区入口；通过原失败关才清零",
      entry == "2-1" and later.stage == "3-1" and later.death_streak == 0
      and camp3.stage == "6-1")

# ---------------------------------------------------------------- 17. 进阶与 lineage
pa = make_player("C01", 10)
pa["gold"] = 50000
pa["materials"] = {gear.MAT_ADVANCE: 10}
old_item = {"instance_id": "i_old", "name": "测试长兵", "slot": "weapon",
            "quality": 1, "quality_name": "精良", "main": "atk", "value": 60,
            "ilvl": 10, "plus": 3}

# 即使金币、材料充足且装备可升级，角色升级也不替玩家消费。
pu = make_player("C01", 10)
pu.update(char_id="manual_growth", gold=50000, materials={gear.MAT_ADVANCE: 10},
          equipped={"weapon": dict(old_item)})
Campaign(pu, Rng(1)).gain_xp(C.xp_to_next(10))
saved = storage.load("manual_growth")
check("角色升级不自动花金币或材料，不改变装备",
      saved is not None and saved["level"] == 11 and saved["gold"] == 50000
      and saved["materials"] == {gear.MAT_ADVANCE: 10}
      and saved["equipped"]["weapon"] == old_item)

new_item = gear.advance(pa, old_item)
check("进阶提升物品等级", new_item["ilvl"] == 14, "ilvl=%s" % new_item["ilvl"])
check("进阶提升品质", new_item["quality"] == 2)
check("进阶保留强化等级", new_item["plus"] == 3)
check("进阶记录源实例", new_item["source_instance_id"] == "i_old")
check("进阶记录旧强化", new_item["previous_strengthen"] == 3)
check("进阶代数 +1", new_item["generation"] == 2)
check("旧实例标记 superseded", old_item["superseded_by"] == new_item["instance_id"])
check("消耗进阶材料", pa["materials"][gear.MAT_ADVANCE] == 10 - gear.ADVANCE_MATERIALS)
check("传说品质不再进阶",
      gear.can_advance(pa, dict(old_item, quality=4)) is False)

# ---------------------------------------------------------------- 18. 副本
from zdzm.core.progress import auto_learn
from zdzm.core import raid
from zdzm.data import instances as I

check("有龙宫与牛魔两个副本", set(I.INSTANCES) == {"dragon_old", "ox"})
check("龙宫是单人本", I.get("dragon_old")["type"] == "solo")
check("牛魔是团队本", I.get("ox")["type"] == "raid")
check("牛魔首通给套装",
      I.get("ox")["first_clear_reward"] == "EQ_HG_SET_GUARD_T1")
check("副本不参与 push 链",
      not any(k in Z.STAGES for k in I.INSTANCES))

def leave_battle_state(p):
    p.update(hp=37, resource=88, realm=True, combo=2,
             casting={"skill": "C01_A05", "done_at": 7})


def starts_fresh(p):
    return (p["hp"] == p["max_hp"] and p["resource"] == 0 and not p["realm"]
            and p["combo"] == 0 and p["casting"] is None)


pd = make_player("C01", 10)
gear.equip(pd, dict(w, slot="amulet", main="hp", value=75), "amulet")
cd = Campaign(pd, Rng(1), mode="town")
leave_battle_state(pd)
cd.enter_region("MOUNTAIN")
first_entry = starts_fresh(pd)
pd.update(hp=37, resource=35)
cd.on_stage_clear()
check("同一趟主线副本换关不补血、不重置战势",
      cd.stage == "1-2" and pd["hp"] == 37 and pd["resource"] == 35)
leave_battle_state(pd)
cd.enter_region("MOUNTAIN")
check("主线副本每次从入口满血开局并重置战势",
      first_entry and starts_fresh(pd) and cd.stage == "1-1")

leave_battle_state(pd)
cd.farm_region("MOUNTAIN")
first_round = starts_fresh(pd)
cd.on_stage_clear()
leave_battle_state(pd)
pd.update(hp=0, alive=False)
cd.on_death()
check("整区循环中途阵亡从第一波重来，失败不计通关",
      cd.stage == "1-1" and cd.battle.monster["key"] == "shan_hou"
      and starts_fresh(pd) and not pd.get("region_clears") and cd.death_streak == 1)
for _ in cd.region_stages[:-1]:
    cd.on_stage_clear()
leave_battle_state(pd)
cd.on_stage_clear()
check("打完最后一关才结算整区轮次，并回入口重置状态与连败数",
      first_round and starts_fresh(pd) and cd.stage == "1-1"
      and pd["region_clears"] == {"MOUNTAIN": 1} and cd.death_streak == 0
      and storage.load(pd["char_id"])["stage"] == "1-1")

legacy = make_player()
legacy.update(stage="1-3", mode="stage_loop", gold=123)
storage.apply(legacy, dict(legacy))
check("旧单关循环读档回城，角色数据保留，不恢复半轮",
      legacy["mode"] == "town" and legacy["stage"] == "1-3" and legacy["gold"] == 123)

# 副本通关发奖
pc = make_player("C01", 15)
pc["char_id"] = "x"
camp5 = Campaign(pc, Rng(1), mode="push")
leave_battle_state(pc)
camp5.paused = True
camp5.enter_instance("dragon_old")
check("重新进入隐藏副本满血开局、战势归零，不延续暂停",
      camp5.mode == "instance" and starts_fresh(pc) and not camp5.paused)
pc.update(hp=0, alive=False, resource=88, realm=True)
camp5.battle.tl.now += 7
left_before = camp5.instance_left()
camp5.on_death()
check("隐藏副本死亡重开恢复生命和战势，限时继续走",
      pc["alive"] and starts_fresh(pc) and camp5.instance_left() < left_before)
camp5.on_instance_clear()
check("龙宫首通不发法宝，固定一件具名史诗和两件随机装备",
      not pc["artifacts"] and pc["active_artifact"] is None and len(camp5.loot) == 3
      and camp5.loot[0]["item"]["name"] == "青龙刀"
      and len(camp5.loot[0]["item"]["affixes"]) == 4
      and all("item_key" not in s["item"] for s in camp5.loot[1:]))
check("副本通关后回城", camp5.mode == "town")
for _ in range(4):
    camp5.enter_instance("dragon_old")
    camp5.on_instance_clear()
saved_dragon = storage.load(pc["char_id"])
named_loot = [s["item"] for s in camp5.loot if "item_key" in s["item"]]
check("龙宫五次产齐五种专属，还是三件一轮，灵尘和通关次数一起保存",
      [it["name"] for it in named_loot] == ["青龙刀", "白虎杖", "玄武甲", "朱雀戒", "麒麟袍"]
      and all(it["quality"] == 3 and it["ilvl"] == 12 and it["src"] == "龙宫旧潮"
              for it in named_loot)
      and len(camp5.loot) == len(camp5.receipts) == 15
      and saved_dragon["materials"][A.TIDE_DUST] == 25
      and saved_dragon["instance_counts"]["dragon_old"] == 5)
plain_rng, fixed_rng = Rng(99), Rng(99)
plain, _ = drop.roll(pc, "HG_DROP_DRAGON_OLD", 12, plain_rng)
fixed, _ = drop.roll(pc, "HG_DROP_DRAGON_OLD", 12, fixed_rng,
                     fixed_first=(*A.DRAGON_PIECES[0], 3))
check("具名掉落只替换第一件，其他两件与后续随机流不变",
      fixed[1:] == plain[1:] and fixed_rng.rand() == plain_rng.rand())

tiger = named_loot[1]
tiger_pool = {"matk", "crit", "lifesteal_pct", "dr_pct"}
tiger_samples = [drop.make_item("HG_DROP_DRAGON_OLD", 12, Rng(seed), named=(*A.DRAGON_PIECES[1], 3))
                 for seed in range(12)]
check("白虎杖结算为史诗法杖，随机四条来自法系池",
      tiger in pc["bag"] and tiger["main"] == "matk" and len(tiger["affixes"]) == 4
      and {roll["stat"] for it in tiger_samples for roll in it["affixes"]} == tiger_pool)

tiger_user = make_player("C01", 1)
tiger_user["bag"] = [tiger]
auto = gear.try_equip(tiger_user, tiger)
direct = gear.equip(tiger_user, tiger, "weapon")
check("破妄空槽也不能自动、强制或一键穿白虎杖，物品可留作合成",
      auto == (False, None) and direct is None and not gear.equip_best(tiger_user)
      and gear.best_slot(tiger_user, tiger)[0] is None
      and not tiger_user["equipped"] and tiger_user["bag"] == [tiger]
      and gear.targets_for({"cls": "C03"}, tiger) == ["weapon"])

tiger_user["bag"].append(dict(tiger, instance_id="tiger_spare"))
tiger_user.update(gold=650, materials={gear.MAT_ADVANCE: 2})
forged_tiger = workshop.craft_dragon_gear(tiger_user, A.TIGER_STAFF_KEY, Rng(401))
check("锻造龙纹白虎杖继承法攻和职业限制，抽五条法系词条",
      forged_tiger and forged_tiger["main"] == "matk" and len(forged_tiger["affixes"]) == 5
      and {roll["stat"] for roll in forged_tiger["affixes"]} <= tiger_pool
      and gear.try_equip(tiger_user, forged_tiger) == (False, None)
      and tiger_user["bag"] == [forged_tiger] and not tiger_user["equipped"])

tiger_user.update(char_id="legacy_tiger", gold=1234)
old_tiger = dict(tiger, main="atk", locked=True, plus=7, affixes=[
    {"stat": "atk", "quality": 2, "value": 10}, {"stat": "aps_pct", "quality": 3, "value": 2.9},
    {"stat": "atk", "quality": 0, "value": 5}, {"stat": "crit", "quality": 1, "value": 1.2},
])
tiger_user["equipped"]["weapon"] = old_tiger
tiger_user["bag"] = [dict(forged_tiger, main="atk", affixes=old_tiger["affixes"]),
                     *(dict(w, instance_id=f"filler_{i}") for i in range(gear.BAG_MAX - 1))]
storage.save(tiger_user)
storage.apply(tiger_user, storage.load("legacy_tiger"))
recalc(tiger_user)
storage.save(tiger_user)
restored_tiger = storage.load("legacy_tiger")
corrected = [
    {"stat": "matk", "quality": 2, "value": 10}, {"stat": "dr_pct", "quality": 3, "value": 1.9},
    {"stat": "matk", "quality": 0, "value": 5}, {"stat": "crit", "quality": 1, "value": 1.2},
]
check("旧白虎杖不补抽；误穿的保留强化、锁定和编号，满包也退回",
      not restored_tiger["equipped"] and restored_tiger["gold"] == 1234 and tiger_user["atk"] == 48
      and len(restored_tiger["bag"]) == gear.BAG_MAX + 1
      and restored_tiger["bag"][-1] == dict(old_tiger, main="matk", affixes=corrected)
      and restored_tiger["bag"][0] == dict(forged_tiger, affixes=corrected))

for slot, piece in list(pc["equipped"].items()):
    if piece and piece.get("item_key"):
        pc["bag"].append(pc["equipped"].pop(slot))
recalc(pc)
pc["gold"] = 30000
piece = named_loot[0]
piece["locked"] = True
before = (pc["bag"][:], dict(pc["materials"]), pc["gold"])
seal_rng = Rng(17)
blocked_lock = workshop.craft_seal(pc, seal_rng) is None
piece["locked"] = False
piece["plus"] = 1
blocked_plus = workshop.craft_seal(pc, seal_rng) is None
piece["plus"] = 0
check("锁定或已强化的原件不参与合成，失败不消耗金币、材料或随机数",
      blocked_lock and blocked_plus and (pc["bag"], pc["materials"], pc["gold"]) == before
      and seal_rng.rand() == Rng(17).rand())
pc["bag"].append(dict(piece, instance_id="spare_locked", locked=True))
seal = workshop.craft_seal(pc, Rng(17))
check("五件合成仅消耗各一件原件、对应材料和金币，锁件保留",
      seal and seal["level"] == 1 and seal["element"] in "金木水火土" and 10 <= seal["growth"] <= 18
      and pc["gold"] == 28800 and pc["materials"][A.TIDE_DUST] == 17
      and [it["instance_id"] for it in pc["bag"] if it.get("item_key")] == ["spare_locked"]
      and pc["active_artifact"] == 0 and pc["artifacts"] == [{"key": A.TIDE_SEAL, "growth": seal}])

promoted = all(workshop.upgrade_artifact(pc, 0) for _ in range(8))
wallet_before = pc["gold"]
check("前八级仅扣金币；9 升 10 缺高阶材料不会扣金币或升级",
      promoted and pc["artifacts"][0]["growth"]["level"] == 9
      and workshop.upgrade_artifact(pc, 0) is None and pc["gold"] == wallet_before
      and pc["materials"][A.TIDE_DUST] == 17)
refined = workshop.refine_tide_core(pc)
grown = workshop.upgrade_artifact(pc, 0)
check("五份灵尘炼为一个定纹，升级消耗定纹且不重抽相性和成长",
      refined and grown == dict(seal, level=10) and pc["materials"][A.TIDE_DUST] == 12
      and pc["materials"][A.TIDE_CORE] == 0 and wallet_before - pc["gold"] == 3220
      and workshop.artifact_upgrade_quote(pc, 0)[1][1][A.TIDE_CORE] == 2)
storage.save(pc, camp5)
from_save = make_player("C01", 15)
storage.apply(from_save, storage.load(pc["char_id"]))
recalc(from_save)
check("已培养的法宝往返保持穿戴、成长与生效属性",
      from_save["artifacts"] == [{"key": A.TIDE_SEAL, "growth": grown}]
      and from_save["active_artifact"] == 0
      and A.active_affinity(from_save) == A.active_affinity(pc))

pc["materials"][A.TIDE_CORE] = 5
at_eleven = workshop.upgrade_artifact(pc, 0)
at_cap = workshop.upgrade_artifact(pc, 0)
cap_gold = pc["gold"]
check("高等级分别消耗 2、3 个定纹，到 Lv12 后不能继续扣费",
      at_eleven == dict(seal, level=11) and at_cap == dict(seal, level=12)
      and workshop.upgrade_artifact(pc, 0) is None
      and pc["materials"][A.TIDE_CORE] == 0 and pc["gold"] == cap_gold)

pc["bag"].extend(dict(piece, instance_id=uid) for uid in ("forge_a", "forge_b"))
pc["materials"][gear.MAT_ADVANCE] = 4
gold_before_forge = pc["gold"]
forged = workshop.craft_dragon_gear(pc, piece["item_key"], Rng(14))
check("两件同款原件和材料合成可穿戴的传说龙纹装备",
      forged and forged in pc["bag"] and forged["quality"] == 4 and forged["slot"] == "weapon"
      and forged["ilvl"] == 16 and len(forged["affixes"]) == 5
      and set(forged["source_instance_ids"]) == {"forge_a", "forge_b"}
      and all(it["instance_id"] not in forged["source_instance_ids"] for it in pc["bag"])
      and pc["materials"][gear.MAT_ADVANCE] == 2 and pc["gold"] == gold_before_forge - 650)

pc["bag"].extend(dict(it, instance_id=f"second_{n}", locked=False)
                 for n, it in enumerate(named_loot))
before_recraft = pc["gold"]
second_seal = workshop.craft_seal(pc, Rng(1))
check("重复合成每次扣料且独立掷相性，旧件和当前活动槽不变",
      second_seal and second_seal != seal and second_seal["level"] == 1
      and pc["gold"] == before_recraft - 1200 and pc["materials"][A.TIDE_DUST] == 4
      and pc["active_artifact"] == 0 and pc["artifacts"] ==
          [{"key": A.TIDE_SEAL, "growth": at_cap}, {"key": A.TIDE_SEAL, "growth": second_seal}])
grown_second = workshop.upgrade_artifact(pc, 1)
pc["active_artifact"] = 1
storage.save(pc, camp5)
storage.apply(from_save, storage.load(pc["char_id"]))
recalc(from_save)
check("同名件按各自编号培养、穿戴与读档，仍仅一槽生效",
      grown_second == dict(second_seal, level=2) and from_save["active_artifact"] == 1
      and [it["growth"] for it in from_save["artifacts"]] == [at_cap, grown_second]
      and A.active_affinity(from_save) == A.affinity_bonus(grown_second))


def artifact_attacks(element):
    p, battle = new_battle()
    p.update(active_artifact=0, artifacts=[
        {"key": A.TIDE_SEAL, "growth": {"level": 10, "element": element, "growth": 18}}])
    p["resource"] = 55
    battle._do_normal(p)
    battle._resolve_skill(p, "C01_A01")
    return last_attack(battle), next(e for e in battle.events if e["kind"] == "skill")


metal, fire, earth = [make_player() for _ in range(3)]
for p_element, element in zip((metal, fire, earth), "金火土"):
    p_element.update(active_artifact=0, artifacts=[
        {"key": A.TIDE_SEAL, "growth": {"level": 3, "element": element, "growth": 15}}])
    recalc(p_element)
wood_normal, wood_skill = artifact_attacks("木")
water_normal, water_skill = artifact_attacks("水")
check("五行实际进入面板或战斗：金攻、木技能、水生势、火血、土防",
      metal["atk"] == 60 and fire["max_hp"] == 770 and earth["def"] == 37
      and wood_normal["value"] == water_normal["value"] and wood_skill["value"] > water_skill["value"]
      and water_normal["gain"] > wood_normal["gain"])


# 套装加成
ps1 = make_player("C01", 10)
ps2 = make_player("C01", 10)
for slot in ("weapon", "body"):
    ps2["equipped"][slot] = {
        "instance_id": "s_" + slot, "name": "镇守", "slot": slot,
        "quality": 3, "quality_name": "史诗", "main": "def", "value": 0,
        "ilvl": 20, "set_key": "EQ_HG_SET_GUARD_T1"}
recalc(ps2)
check("2 件套给防御加成", ps2["def"] > ps1["def"], "%d vs %d" % (ps2["def"], ps1["def"]))

ps3 = make_player("C01", 10)
for slot in ("weapon", "helm", "body", "boots"):
    ps3["equipped"][slot] = {
        "instance_id": "s2_" + slot, "name": "镇守", "slot": slot,
        "quality": 3, "quality_name": "史诗", "main": "def", "value": 0,
        "ilvl": 20, "set_key": "EQ_HG_SET_GUARD_T1"}
recalc(ps3)
check("4 件套比 2 件套更强", ps3["max_hp"] > ps2["max_hp"],
      "%d vs %d" % (ps3["max_hp"], ps2["max_hp"]))

# 法宝效果（终端版偏离设计，见 data/artifacts.py 顶部说明）
pt1 = make_player("C01", 10)
pt2 = make_player("C01", 10)
pt2.update(active_artifact=0, artifacts=[{"key": A.TIDE_SEAL}])
check("定潮玄印：生势 +15%", A.resource_gain_mult(pt2) == 1.15)
check("定潮玄印：洞明阈值 -5", A.realm_threshold_delta(pt2) == -5)
check("无装备法时生势倍率为 1", A.resource_gain_mult(pt1) == 1.0)

pf = make_player("C01", 10)
pf.update(active_artifact=0, artifacts=[{"key": A.FLAME_CORE}])
check("熔脉劫核：洞明伤害 +12%", A.realm_damage_mult(pf) == 1.12)
check("熔脉劫核：耗势返还 5", A.cost_refund(pf) == 5)

# 定潮玄印在战斗里把洞明阈值降到 75
pb = make_player("C01", 20)
auto_learn(pb)
pb["char_id"] = "x"
pb.update(active_artifact=0, artifacts=[{"key": A.TIDE_SEAL}])
recalc(pb)
pb["resource"] = 75
camp7 = Campaign(pb, Rng(1), mode="town", stage="5-3")
camp7.battle._check_realm()
check("战势 75 即可进入洞明", pb["realm"] is True, "realm=%s" % pb["realm"])

# 熔火核吃到耗势返还
pc2 = make_player("C01", 20)
auto_learn(pc2)
pc2["char_id"] = "x"
pc2.update(active_artifact=0, artifacts=[{"key": A.FLAME_CORE}])
recalc(pc2)
pc2["skills"]["C01_A02"] = 1
pc2["resource"] = 100
camp8 = Campaign(pc2, Rng(1), mode="town", stage="5-3")
camp8.battle._resolve_skill(pc2, "C01_A02")
check("耗势 30 返还 5 → 净消耗 25", pc2["resource"] == 75,
      "resource=%s" % pc2["resource"])

# ---------------------------------------------------------------- 19. 破韧
from zdzm.data import monsters as MS2
from zdzm.data.skills import SKILLS as SK2

check("技能带破韧系数", all(SK2[k].get("poise") is not None for k in SK2))
check("龙王韧性阈值 = 11（策划案）", MS2.POISE_BY_KEY["long_wang"] == 11)
check("牛魔人形阈值 = 20（策划案）", MS2.POISE_BY_KEY["niu_ren"] == 20)
check("白牛阈值 = 24（策划案）", MS2.POISE_BY_KEY["niu_bai"] == 24)
check("破韧窗口 4 秒", MS2.BROKEN_DURATION == 4.0)

pk = make_player("C01", 20)
auto_learn(pk)
pk["char_id"] = "x"
camp9 = Campaign(pk, Rng(3), mode="town", stage="1-1")
mk2 = camp9.battle.monster
mk2["poise"] = 2.0
camp9.battle._apply_poise(pk, mk2, 3.0, 100)
check("破韧：韧性归零即触发", mk2.get("broken_until", 0) > 0,
      "broken_until=%s" % mk2.get("broken_until"))
check("破韧后韧性重置", mk2["poise"] == mk2["poise_max"])

# ---------------------------------------------------------------- 20. 六个被动
from zdzm.data.skills import PASSIVES as PS2

check("P02 有战势档位加成", PS2["C01_P02"]["dmg_mid"][0] == 2)
check("P03 标注了终端改造", "位移" in PS2["C01_P03"].get("deviation", ""))
check("P04 对显妄加破韧", PS2["C01_P04"]["break_bonus"][0] == 8)
check("P06 破隙有伤害与返还", PS2["C01_P06"]["dmg"][0] == 6 and PS2["C01_P06"]["refund"][0] == 2)
check("P07 标注了终端改造", "位移" in PS2["C01_P07"].get("deviation", ""))
check("P08 标注了队友改自身", "队友" in PS2["C01_P08"].get("deviation", ""))

# P02 实际生效：战势 40-79 时伤害更高
pm1 = make_player("C01", 20)
auto_learn(pm1)
pm1["char_id"] = "x"
pm1["passives"]["C01_P02"] = 5
pm1["resource"] = 60
campA = Campaign(pm1, Rng(1), mode="town", stage="1-1")
m1 = campA.battle.monster
mult_mid = campA.battle._passive_dmg_mult(pm1, m1)
pm1["resource"] = 0
mult_none = campA.battle._passive_dmg_mult(pm1, m1)
check("P02 战势 40-79 有伤害加成", mult_mid > mult_none,
      "%.2f vs %.2f" % (mult_mid, mult_none))

# P03 攻速窗口
ph = make_player("C01", 20)
auto_learn(ph)
ph["char_id"] = "x"
ph["passives"]["C01_P03"] = 5
campB = Campaign(ph, Rng(1), mode="town", stage="1-1")
h0 = campB.battle._haste_mult(ph)
ph["p03_until"] = 100.0
campB.battle.tl.now = 1.0
h1 = campB.battle._haste_mult(ph)
check("P03 窗口内攻速提升", h1 > h0, "%.2f vs %.2f" % (h1, h0))

# P08 显妄降防增强
pd = make_player("C01", 20)
auto_learn(pd)
pd["char_id"] = "x"
campC = Campaign(pd, Rng(1), mode="town", stage="1-1")
mk = campC.battle.monster
pd["passives"]["C01_P08"] = 5
pd["skills"]["C01_A05"] = 5
pd["resource"] = 100
campC.battle._resolve_skill(pd, "C01_A05")
check("P08 让显妄降防更高", mk.get("def_down", 0) > 6,
      "def_down=%s" % mk.get("def_down"))

# ---------------------------------------------------------------- 21. 技能加点与装配
from zdzm.core.progress import auto_spend, upgrade_skill, set_loadout, auto_learn

pl = make_player("C01", 20)
auto_learn(pl)
check("只自动学 Lv1 初始技能", list(pl["skills"].keys()) == ["C01_A01"],
      str(list(pl["skills"])))
check("条件满足但未学的技能不算已学",
      "C01_A02" not in pl["skills"])
check("解锁免费，点数未被消耗", pl["skill_points"] == 19,
      "points=%d" % pl["skill_points"])
from zdzm.core.progress import learn_active as _LA
for _k in list(SKILLS):
    _LA(pl, _k)
check("学满后装配 5 个主动", len(pl["loadout"]) == 5, str(pl["loadout"]))

# 手动升级
before = pl["skills"].get("C01_A01", 1)
n = upgrade_skill(pl, "C01_A01", 4)
check("手动加点生效", pl["skills"]["C01_A01"] > before, "now %d" % pl["skills"]["C01_A01"])

# 学习是玩家动作：条件满足才可学、且免费
from zdzm.core.progress import learn_active as _LA, learn_passive as _LP0
pts_before = pl["skill_points"]
ok_learn = _LP0(pl, "C01_P01")
check("条件满足可学习", ok_learn is True)
check("学习消耗 1 点", pl["skill_points"] == pts_before - 1,
      "%d → %d" % (pts_before, pl["skill_points"]))

# 装配上限 5
set_loadout(pl, ["C01_A01", "C01_A02", "C01_A03", "C01_A04", "C01_A05", "C01_A06"])
check("装配最多 5 个", len(pl["loadout"]) == 5, str(pl["loadout"]))

# 没学过的技能不能装配
set_loadout(pl, ["C01_A06", "C01_A07"])
check("未学技能不能装配", all(k in pl["skills"] for k in pl["loadout"]),
      str(pl["loadout"]))

# AI 只用装配的技能
pq = make_player("C01", 20)
auto_learn(pq)
pq["char_id"] = "x"
auto_spend(pq)
pq["resource"] = 100
pq["realm"] = True
set_loadout(pq, ["C01_A01"])
campD = Campaign(pq, Rng(1), mode="town", stage="1-1")
picked = []
for _ in range(20):
    pq["cd"] = {}
    k = campD.battle.ai.choose(campD.battle, pq)
    picked.append(k)
check("AI 不会选未装配的技能",
      all(k in ("C01_A01", None) for k in picked), str(set(picked)))

# 一键加点
pa2 = make_player("C01", 30)
auto_learn(pa2)
for _k in list(SKILLS):
    _LA(pa2, _k)
from zdzm.core.progress import learn_passive as _LP
for _k in list(PASSIVES):
    _LP(pa2, _k)
pts = pa2["skill_points"]
auto_spend(pa2)
check("一键加点会消耗点数", pa2["skill_points"] < pts, "剩 %d（原 %d）" % (pa2["skill_points"], pts))
check("一键加点后技能数变多",
      sum(pa2["skills"].values()) + sum(pa2["passives"].values()) > 8)

# ---------------------------------------------------------------- 22. 收集
from zdzm.core import collect as COLX
from zdzm.data import collect as COLD

check("花果山九项收集", len(COLD.COLLECTIONS) == 9)
check("前 3 项不依赖隐藏副本（龙宫/牛魔）",
      all(COLD.BY_KEY[k]["type"] not in ("instance_clear", "instance_count", "artifact")
          for k in ("C_HG_01", "C_HG_02", "C_HG_03")))

pc3 = make_player("C01", 1)
pc3["char_id"] = "x"
pc3["kill_region"] = {"MOUNTAIN": 50}
got = COLX.check(pc3)
check("击杀达标解锁收集", any(c["key"] == "C_HG_01" for c in got),
      str([c["key"] for c in got]))
check("解锁收集给称号", len(pc3.get("titles") or []) >= 1)

pc4 = make_player("C01", 1)
pc4["char_id"] = "x"
pc4["instance_counts"] = {"dragon_old": 3}
got4 = COLX.check(pc4)
check("副本次数达标解锁", any(c["key"] == "C_HG_05" for c in got4))

# 达标后不重复解锁
got5 = COLX.check(pc3)
check("已完成不重复解锁", len(got5) == 0)

# ---------------------------------------------------------------- 23. 存档回归
import json as _json

pz = make_player("C01", 12)
pz["char_id"] = "regress_char"
pz["nickname"] = pz["name"] = "回归猴"
pz["materials"] = {gear.MAT_ADVANCE: 5}
pz["skills"]["C01_A02"] = 3
pz["loadout"] = ["C01_A01", "C01_A02"]
pz["loadout_locked"] = True
pz["instance_clears"] = ["dragon_old"]
pz["instance_counts"] = {"dragon_old": 2}
pz["kill_region"] = {"MOUNTAIN": 12}
pz["boss_kills"] = {"niu_ren": 1}
pz["cleared"] = ["1-1", "1-2"]
pz["titles"] = ["称号：山野初行"]

campz = Campaign(pz, Rng(1), mode="push", stage="2-1")
campz.enter_instance("dragon_old")
pathz = storage.save(pz, campz)
legacy = storage.load("regress_char")
del legacy["artifacts"], legacy["active_artifact"]
legacy.update(schema_version=3, artifact=A.TIDE_SEAL, artifacts_owned=[A.TIDE_SEAL])
with open(pathz, "w", encoding="utf-8") as f:
    _json.dump(legacy, f)
dataz = storage.load("regress_char")
check("副本中存档把 mode 归一化为 town", dataz["mode"] == "town",
      "mode=%s" % dataz.get("mode"))

pz2 = make_player("C01", 1)
storage.apply(pz2, dataz)
check("旧档恢复指定法宝到活动槽", A.active_item(pz2) == {"key": A.TIDE_SEAL})
check("旧定潮玄印不用重刷，保持原有战势效果并可直接培养",
      A.resource_gain_mult(pz2) == 1.15 and A.realm_threshold_delta(pz2) == -5
      and workshop.artifact_upgrade_quote(pz2, 0) ==
          ({"level": 2, "element": "水", "growth": 10}, (180, {})))
old_growth = {"level": 9, "element": "火", "growth": 17}
storage.apply(pz2, dict(dataz, artifact_growth={A.TIDE_SEAL: old_growth}))
recalc(pz2)
check("旧档已培养法宝保留等级、相性、成长和实际加成",
      pz2["artifacts"] == [{"key": A.TIDE_SEAL, "growth": old_growth}]
      and pz2["active_artifact"] == 0 and A.active_affinity(pz2) == ("hp", 374))
check("读档恢复材料", pz2.get("materials", {}).get(gear.MAT_ADVANCE) == 5)
check("读档恢复装配", pz2.get("loadout") == ["C01_A01", "C01_A02"])
check("读档恢复装配锁", pz2.get("loadout_locked") is True)
check("读档恢复副本记录", pz2.get("instance_clears") == ["dragon_old"]
      and pz2.get("instance_counts", {}).get("dragon_old") == 2)
check("读档恢复击杀/首领", pz2.get("kill_region", {}).get("MOUNTAIN") == 12
      and pz2.get("boss_kills", {}).get("niu_ren") == 1)
check("读档恢复昵称到 name", pz2.get("name") == "回归猴")
check("读档恢复通关列表", pz2.get("cleared") == ["1-1", "1-2"])

# 用读档后的数据重建 Campaign：不允许抛异常
try:
    campz2 = Campaign(pz2, Rng(1), mode=dataz["mode"], stage=dataz["stage"])
    ok_reload = True
except Exception as e:
    ok_reload = False
    campz2 = None
check("副本中存档重开不崩", ok_reload)

# 老档最坏情况：mode=instance 但没有 instance 字段
pbad = make_player("C01", 5)
pbad["char_id"] = "regress_bad"
storage.save(pbad)
bad_data = storage.load("regress_bad")
bad_data["mode"] = "instance"
with open(storage.save_path("regress_bad"), "w", encoding="utf-8") as f:
    _json.dump(bad_data, f)
bad_data = storage.load("regress_bad")
pbad2 = make_player("C01", 1)
storage.apply(pbad2, bad_data)
check("坏档 mode=instance 被归一化", pbad2["mode"] == "town", pbad2["mode"])
try:
    badcamp = Campaign(pbad2, Rng(1), mode=pbad2["mode"], stage="1-1")
    badcamp.mode = "instance"
    badcamp.instance = None
    got = badcamp.spawn()
    ok_bad = got is None and badcamp.mode == "town"
except Exception:
    ok_bad = False
check("spawn 不会 I.get(None)", ok_bad)
for _cid in ("regress_char", "regress_bad"):
    storage.delete(_cid)

# 副本限时：超时判失败
pt = make_player("C01", 20)
ct = Campaign(pt, Rng(1), mode="push", stage="1-1")
ct.enter_instance("dragon_old")
ct.battle.over = True          # 冻结战斗，只验证计时判定
ct.battle.tl.now = ct.instance_t0 + ct.instance_limit + 1
ct.t = ct.battle.tl.now
ct.run(ct.t + 1)
check("副本超时判失败并回城", ct.mode == "town" and ct.instance is None,
      "mode=%s" % ct.mode)

# 满级经验折金币
plc = make_player("C01", 20)
plc["char_id"] = "x"
campcap = Campaign(plc, Rng(1), mode="push", stage="1-1")
g0 = plc["gold"]
campcap.gain_xp(10 ** 7)
check("满级不再升级", plc["level"] == 20, "level=%s" % plc["level"])
check("满级经验折金币", plc["gold"] > g0 and plc["xp"] == 0,
      "gold %d→%d xp=%d" % (g0, plc["gold"], plc["xp"]))

# ---------------------------------------------------------------- 24. 掉落可追溯
import io
import time as _time
from contextlib import redirect_stdout
import zdzm.cli as CLI

print()
print("=== 24. 掉落提示与背包「新」标记 ===")

c24 = Campaign(make_player("C01", 3), Rng(1), mode="push", stage="1-1")
c24.p["char_id"] = "drop_char"
c24.p["bag"] = []
_it = drop.make_item("HG_DROP_MOUNTAIN_COMMON", 3, Rng(2), min_quality=3)
c24.put_bag(_it)
check("入包记录获得时刻", _it.get("got", 0) > 0, "got=%s" % _it.get("got"))


def mk(name, q, ilvl):
    return {"name": name, "quality": q, "quality_name": gear.QUALITY_NAMES[q],
            "ilvl": ilvl, "main": "atk", "value": 40, "plus": 0, "slot": "ring"}


lg24 = CLI.BattleLogger([c24])
buf = io.StringIO()
with redirect_stdout(buf):
    lg24.kill({"name": "大猩猩", "xp": 843}, 134,
              [{"item": mk("锋锐的戒指", 3, 3), "equipped": True},
               {"item": mk("凶戾的靴", 1, 2)}])
line = buf.getvalue().strip()
check("掉落行写清去处", "换上" in line and "入包" in line, line[-34:])
check("掉落行带 ilvl", "·3" in line and "·2" in line, line[-26:])

buf = io.StringIO()
with redirect_stdout(buf):
    lg24.kill({"name": "大猩猩", "xp": 1}, 1,
              [{"item": mk("甲", 1, 1)}, {"item": mk("乙", 1, 1)},
               {"item": mk("丙", 1, 1)}])
check("多件掉落折叠", "等 1 件" in buf.getvalue(), buf.getvalue().strip()[-14:])

# 背包「新」= got 晚于上次查看时刻
seen0 = _time.time() - 3600
c24.p["bag_seen"] = seen0
fresh = [x for x in c24.p["bag"] if x.get("got", 0) > seen0]
check("旧时刻看背包判新", len(fresh) == len(c24.p["bag"]), "新 %d" % len(fresh))
c24.p["bag_seen"] = _time.time() + 0.01   # 留余量：避免与 got 落在同一瞬时
fresh2 = [x for x in c24.p["bag"] if x.get("got", 0) > c24.p["bag_seen"]]
check("看完后不再判新", not fresh2, "新 %d" % len(fresh2))
try:
    storage.delete("drop_char")
except Exception:
    pass

# ---------------------------------------------------------------- 25. 装备词条
print()
print("=== 25. 装备词条 ===")
from math import isclose

mountain_pool = "HG_DROP_MOUNTAIN_COMMON"
affix_samples = [drop.make_item(mountain_pool, 1, Rng(seed), floor)
                 for floor in range(5) for seed in range(48)]
part_affixes = {
    "weapon": {"atk", "crit", "aps_pct", "lifesteal_pct"},
    "amulet": {"hp", "def", "crit", "lifesteal_pct", "dr_pct"},
    "ring": {"atk", "hp", "aps_pct", "lifesteal_pct"},
    **dict.fromkeys(("helm", "body", "belt"), {"hp", "def", "atk", "dr_pct"}),
    **dict.fromkeys(("bracer", "boots"), {"aps_pct", "hp", "def", "crit"}),
}
check("装备品质决定条数，各条只从对应部位的候选抽取",
      all(len(it.get("affixes", ())) == (0, 2, 3, 4, 5)[it["quality"]]
          and all(roll["stat"] in part_affixes[it["slot"]] for roll in it.get("affixes", ()))
          for it in affix_samples))
check("同件可混合词条品质，精良装备可出更高品质词条",
      any(len({a["quality"] for a in it.get("affixes", ())}) > 1 for it in affix_samples)
      and any(it["quality"] == 1 and any(a["quality"] > 1 for a in it["affixes"])
              for it in affix_samples))
epic_samples = (drop.make_item(mountain_pool, 1, Rng(seed), 3) for seed in range(8192))
check("史诗可掉四条攻击且品质可不同",
      any(it["quality"] == 3 and len(rolls := it["affixes"]) == 4
          and all(a["stat"] == "atk" for a in rolls) and len({a["quality"] for a in rolls}) > 1
          for it in epic_samples))

base_rng, affix_rng = Rng(1), Rng(1)
plain_drop = drop.make_item(mountain_pool, 1, base_rng)
rich_drop = drop.make_item(mountain_pool, 1, affix_rng, 4)
check("生成词条不消耗原掉落随机流",
      plain_drop["quality"] == 0 and rich_drop["quality"] == 4
      and plain_drop["instance_id"] == rich_drop["instance_id"] and base_rng.rand() == affix_rng.rand())

early_rolls = [drop.make_item(mountain_pool, 1, Rng(seed), 4, stage_key="1-1")["affixes"]
               for seed in range(96)]
late_rolls = [drop.make_item("HG_DROP_EASTSEA_COMMON", 20, Rng(seed), 4, stage_key="6-4")["affixes"]
              for seed in range(96)]
boss_rolls = [drop.make_item("HG_DROP_SHARK_PUBLIC", 20, Rng(seed), 4, stage_key="6-4")["affixes"]
              for seed in range(96)]
attack_pairs = [(a, b) for early, late in zip(early_rolls, late_rolls)
                for a, b in zip(early, late) if a["stat"] == "atk"]
attack_rolls = [{(round(30.48 * i / 100), round(84.61 * i / 100))
                 for i in range(low, high + 1)}
                for low, high in ((8, 10), (11, 14), (15, 20), (22, 28), (30, 38))]
check("平值按阶段同属性的掉落均值缩放",
      attack_pairs and all(b["stat"] == "atk" and a["quality"] == b["quality"]
                           and (a["value"], b["value"]) in attack_rolls[a["quality"]]
                           for a, b in attack_pairs))
check("同关不同掉落池共用均值，百分比跨关不放大",
      late_rolls == boss_rolls
      and all(a == b for early, late in zip(early_rolls, late_rolls) for a, b in zip(early, late)
              if a["stat"] in ("crit", "aps_pct", "lifesteal_pct", "dr_pct")))

class RaidRng(Rng):
    def __init__(self, rare_hit=False):
        super().__init__(73)
        self.rare_hit = rare_hit
        self.rare_rolls = 0

    def chance(self, pct):
        if pct == 8:
            self.rare_rolls += 1
            return self.rare_hit
        return super().chance(pct)


def win_ox(camp):
    camp.enter_instance(I.OX_RAID)
    camp.p["atk"] = 30000
    camp.run(camp.t + 30)


ox = make_player("C01", 20)
ox.update(char_id="ox_economy", pity={"PITY_HG_COMMON": 7})
ox_rng = RaidRng()
ox_camp = Campaign(ox, ox_rng, mode="town")
win_ox(ox_camp)
fixed_set = [it for it in ox["equipped"].values() if it and it.get("set_key")]
check("牛魔通关固定发经济包和首通四件套，无击杀折金或随机装备",
      ox_camp.mode == "town" and ox["gold"] == 120 and ox["raid_marks"] == 1
      and ox["materials"] == {gear.MAT_ADVANCE: 2} and not ox_camp.loot
      and len(fixed_set) == 4 and all(not it.get("affixes") for it in fixed_set))
ox_camp.enter_instance(I.OX_RAID)
ox_camp.on_kill(make_monster("niu_ren"))
ox.update(alive=False, hp=0)
ox_camp.on_death()
returned_on_death = ox_camp.mode == "town"
ox_camp.enter_instance(I.OX_RAID)
ox_camp.instance_limit = 0.01
ox_camp.run(ox_camp.t + 1)
check("牛魔死亡、超时均不发奖或计保底，只结算死亡损失",
      returned_on_death and ox_camp.mode == "town" and ox["gold"] == 114
      and ox["raid_marks"] == 1 and ox["materials"] == {gear.MAT_ADVANCE: 2}
      and len(ox["ox_receipts"]) == 1 and ox["pity"][raid.PITY_POOL] == 1 and ox_rng.rare_rolls == 1)

for _ in range(4):
    win_ox(ox_camp)
ox_loaded = make_player()
storage.apply(ox_loaded, storage.load("ox_economy"))
after_reload_rng = RaidRng()
ox_camp = Campaign(ox_loaded, after_reload_rng, mode="town")
win_ox(ox_camp)
sixth_award = ox_loaded["ox_receipts"][-1]
check("牛魔独立保底读档延续，五次 8% 未中后第六次不用再掷",
      ox_rng.rare_rolls == 5 and after_reload_rng.rare_rolls == 0
      and sixth_award["run"] == 6 and sixth_award["forced"] and sixth_award["pity_before"] == 5
      and ox_loaded["pity"] == {raid.PITY_POOL: 0, "PITY_HG_COMMON": 7}
      and ox_loaded["artifacts"] == [{"key": A.FLAME_CORE}])
after_reload_rng.rare_hit = True
before_repeat = ox_loaded["raid_marks"]
win_ox(ox_camp)
ox_camp.on_instance_clear()       # 已经退出同一局，不能二次结算。
paid_repeat = storage.load("ox_economy")
check("再次掷中劫核折 3 代币，固定包照发，同一次通关不重复结算",
      paid_repeat["raid_marks"] == before_repeat + 4 and paid_repeat["instance_counts"][I.OX_RAID] == 7
      and paid_repeat["artifacts"] == [{"key": A.FLAME_CORE}]
      and paid_repeat["ox_receipts"][-1]["rare"] == "duplicate")

cap_ox = make_player("C01", 20)
cap_ox.update(gold=980, raid_marks=99999, bag=[fixed_set[0]], pity={raid.PITY_POOL: 5},
              artifacts=[{"key": A.FLAME_CORE}])
cap_camp = Campaign(cap_ox, RaidRng(), mode="town")
win_ox(cap_camp)
check("达到上限整包不发，保留重复套装首通资格和劫核保底",
      cap_ox["gold"] == 980 and not cap_ox["materials"] and cap_ox["raid_marks"] == 99999
      and not cap_ox["instance_clears"] and cap_ox["pity"][raid.PITY_POOL] == 5
      and cap_ox["ox_receipts"][-1]["first_clear"] == cap_ox["ox_receipts"][-1]["rare"] == "cap")
cap_ox["raid_marks"] = 99990
win_ox(cap_camp)
check("已有镇守的首通折 2 代币，退出上限后按原保底正常兑换劫核",
      cap_ox["raid_marks"] == 99996 and cap_ox["instance_clears"] == [I.OX_RAID]
      and cap_ox["bag"] == [fixed_set[0]] and not cap_ox["equipped"]
      and cap_ox["pity"][raid.PITY_POOL] == 0)

affix_weapon = dict(w, quality=3, plus=5, affixes=[
    {"stat": "atk", "quality": 2, "value": 5}, {"stat": "atk", "quality": 0, "value": 3},
    {"stat": "crit", "quality": 3, "value": 2.2}, {"stat": "aps_pct", "quality": 3, "value": 3.0},
])
affix_armor = dict(w, slot="body", main="def", quality=2, value=20, affixes=[
    {"stat": "def", "quality": 2, "value": 3}, {"stat": "hp", "quality": 2, "value": 7},
    {"stat": "dr_pct", "quality": 1, "value": 1.1},
])
affix_player = make_player("C01", 1)
gear.equip(affix_player, affix_weapon, "weapon")
gear.equip(affix_player, affix_armor, "body")
recalc(affix_player)
check("同类攻击逐条叠加，强化只放大主属性",
      (affix_player["atk"], affix_player["def"], affix_player["max_hp"],
       affix_player["crit"], affix_player["dr_pct"]) == (104, 45, 627, 7.2, 1.1)
      and isclose(affix_player["aps"], 1.236))

plain_weapon = dict(affix_weapon, instance_id="plain", affixes=[])
shopper = make_player("C01", 1)
gear.equip(shopper, plain_weapon, "weapon")
shopper["bag"] = [dict(plain_weapon, instance_id="plain_bag"), affix_weapon]
first_bag = gear.sorted_bag(shopper)[0]
gear.equip_best(shopper)
check("重复词条都计入评分、背包排序与一键换装",
      isclose(gear.score(affix_weapon) - gear.score(plain_weapon), 53.6)
      and first_bag is affix_weapon and shopper["equipped"]["weapon"] is affix_weapon
      and plain_weapon in shopper["bag"])

affix_player["hp"] = affix_player["max_hp"]
preview = gear.gain_on(affix_player, dict(affix_armor, affixes=[]), "body")
check("换装预览计入词条且不扣生命、不改穿戴",
      preview < 0 and affix_player["hp"] == 627 and affix_player["max_hp"] == 627
      and affix_player["equipped"]["body"] is affix_armor)

capped = make_player("C01", 1)
leech = [{"stat": "lifesteal_pct", "quality": 4, "value": 3.5} for _ in range(3)]
gear.equip(capped, dict(w, slot="amulet", main="hp", value=40, affixes=leech), "amulet")
current = dict(w, instance_id="cap_worn", quality=4)
gear.equip(capped, current, "weapon")
overcap = dict(current, instance_id="overcap", affixes=leech)
better = dict(current, instance_id="effective", value=42)
capped["bag"] = [better, overcap]
check("吸血已满时额外吸血不增加换装战力，背包仍按静态评分排序",
      capped["lifesteal_pct"] == 8.0 and gear.sorted_bag(capped) == [overcap, better]
      and gear.gain_on(capped, overcap, "weapon") == 0
      and gear.gain_on(capped, better, "weapon") > 0)
gear.equip_best(capped)
check("一键换装跳过高评分的持平装备，选择真正提升",
      capped["equipped"]["weapon"] is better and capped["bag"] == [overcap, current]
      and not gear.equip_best(capped))

ring_build = make_player("C01", 1)
old_life = dict(r1, affixes=[{"stat": "hp", "quality": 2, "value": 15}])
gear.equip(ring_build, old_life, "ring1")
gear.equip(ring_build, dict(r1, instance_id="plain_ring2"), "ring2")
ring_build["hp"] = ring_build["max_hp"]
first_leech = dict(r1, instance_id="first_leech", affixes=leech)
second_leech = dict(first_leech, instance_id="second_leech")
next_life = dict(r1, instance_id="next_life", affixes=[{"stat": "hp", "quality": 3, "value": 20}])
ring_build["bag"] = [first_leech, second_leech, next_life]
gear.equip_best(ring_build)
check("一键换第二枚戒指时重算上限，只按最终生命上限扣血",
      ring_build["equipped"]["ring1"] is first_leech
      and ring_build["equipped"]["ring2"] is next_life
      and ring_build["lifesteal_pct"] == 8.0 and ring_build["max_hp"] == 640
      and ring_build["hp"] == 635)

affix_player["bag"] = [rich_drop]
storage.save(affix_player)
restored = make_player("C01", 1)
storage.apply(restored, storage.load(affix_player["char_id"]))
recalc(restored)
check("背包和穿戴的词条品质、数值、次序和重复项存档往返不变",
      restored["bag"][0]["affixes"] == rich_drop["affixes"]
      and restored["equipped"]["weapon"]["affixes"] == affix_weapon["affixes"]
      and restored["atk"] == affix_player["atk"] and restored["crit"] == affix_player["crit"])
restored["equipped"].clear()
recalc(restored)
check("卸装备后词条撤销，背包中的词条不计入面板",
      (restored["atk"], restored["def"], restored["max_hp"], restored["crit"],
       restored["aps"], restored["lifesteal_pct"], restored["dr_pct"]) == (48, 22, 620, 5, 1.2, 0, 0))

old_rolls = {"atk": {"quality": 2, "value": 5}, "aps_pct": {"quality": 3, "value": 3.0}}
old_affix_save = {
    "schema_version": 2, "char_id": "affix_v2",
    "equipped": {"weapon": dict(w, affixes=old_rolls), "helm": None},
    "bag": [dict(w, instance_id="old_bag", affixes={"atk": {"quality": 0, "value": 3}})],
}
with open(storage.save_path("affix_v2"), "w", encoding="utf-8") as f:
    json.dump(old_affix_save, f)
migrated = make_player("C01", 1)
storage.apply(migrated, storage.load("affix_v2"))
recalc(migrated)
storage.save(migrated)
updated_save = storage.load("affix_v2")
check("旧版背包与穿戴词条原样迁移，不补抽",
      updated_save["schema_version"] == 4 and migrated["atk"] == 93
      and updated_save["equipped"]["weapon"]["affixes"] == [
          {"stat": "atk", "quality": 2, "value": 5}, {"stat": "aps_pct", "quality": 3, "value": 3.0},
      ]
      and updated_save["bag"][0]["affixes"] == [{"stat": "atk", "quality": 0, "value": 3}])

upgrade = dict(affix_weapon, quality=2, affixes=affix_weapon["affixes"][:3])
original_rolls = [dict(roll) for roll in upgrade["affixes"]]
affix_player.update(gold=10000, materials={gear.MAT_ADVANCE: 3})
ok = gear.strengthen(affix_player, upgrade)
upgraded = gear.advance(affix_player, upgrade)
check("手动强化与进阶不增条、不重掷",
      ok and upgraded is not None and upgraded["quality"] == 3 and upgraded["plus"] == 6
      and upgrade["affixes"] == upgraded["affixes"] == original_rolls)

swift = make_player("C01", 1)
gear.equip(swift, affix_weapon, "weapon")
swift["passives"]["C01_P03"] = 5
swift["p03_until"] = 3.0
affix_battle = Battle(swift, lambda: make_monster("dummy"), Rng(1))
attacks = [ev for ev in affix_battle.run(1) if ev["kind"] == "attack"]
check("装备攻速与 P03 乘算，每段战势不变",
      [(e["t"], e["gain"]) for e in attacks] == [(0.0, 4), (0.722, 4)])

swift["skills"]["C01_A03"] = 1
affix_battle = Battle(swift, lambda: make_monster("dummy"), Rng(1))
affix_battle._start_skill(swift, "C01_A03")
casts = [e["t"] for e in affix_battle.run(0.81) if e["kind"] == "skill"]
check("装备攻速不缩短技能读条和冷却",
      casts == [0.8] and isclose(swift["cd"]["C01_A03"], 10.3))


class SteadyDamage(Rng):
    def uniform(self, a, b):
        return 1.0

    def chance(self, pct):
        return False


def drain_battle(target_hp, missing_hp):
    p = make_player("C01", 1)
    p["equipped"]["weapon"] = dict(w, affixes=[
        {"stat": "lifesteal_pct", "quality": 4, "value": 3.5} for _ in range(3)
    ])
    recalc(p)
    p["atk"] = 100
    p["hp"] = p["max_hp"] - missing_hp
    target = make_monster("dummy")
    target["hp"], target["def"] = target_hp, 0
    return p, Battle(p, lambda: target, SteadyDamage(1))


drain, drain_fight = drain_battle(15, 100)
drain_fight._do_normal(drain)
near_full, near_fight = drain_battle(500, 2)
near_fight._do_normal(near_full)
check("全能吸血最多 8%，以实际扣血为基准且不溢出",
      drain["lifesteal_pct"] == 8.0 and last_attack(drain_fight)["lifesteal"] == 1
      and drain["max_hp"] - drain["hp"] == 99
      and last_attack(near_fight)["lifesteal"] == 2 and near_full["hp"] == near_full["max_hp"])

multi, multi_fight = drain_battle(500, 100)
multi["skills"]["C01_A03"] = 1
multi_fight._resolve_skill(multi, "C01_A03")
realm, realm_fight = drain_battle(500, 100)
realm["skills"]["C01_A02"], realm["resource"], realm["realm"] = 1, 100, True
realm_fight._resolve_skill(realm, "C01_A02")
check("多段技能合计伤害后吸血，洞明实际追加也计入",
      multi_fight.monster["hp"] == 365 and multi["max_hp"] - multi["hp"] == 90
      and realm_fight.monster["hp"] == 300 and realm["max_hp"] - realm["hp"] == 84)

guard = make_player("C01", 1)
guard["equipped"]["body"] = dict(affix_armor, quality=4, affixes=[
    {"stat": "dr_pct", "quality": 4, "value": 2.5} for _ in range(5)
])
recalc(guard)
guard["dr_buff"] = {"value": 40, "until": 1.0}
guard["def"] = 400
guard_fight = Battle(guard, lambda: dict(make_monster("dummy"), atk=100), SteadyDamage(1))
guard_fight._monster_act(guard_fight.monster)
check("同件减伤叠加封顶，再与物防和技能减伤乘算",
      guard["dr_pct"] == 10 and guard["max_hp"] - guard["hp"] == 27)


def mountain_attempt(affixes):
    starter = make_player("C01", 5)
    gear.equip(starter, dict(w, value=31, quality=1, affixes=affixes), "weapon")
    trial = Campaign(starter, Rng(7), stage="1-1").battle
    trial.on_kill = None  # 对比时不让战中掉落或升级改变起始配置。
    trial.run(90)
    return trial.cleared, trial.kills


check("1-1 同等级同主属性，首轮通关不依赖词条",
      mountain_attempt([]) == mountain_attempt([
          {"stat": "aps_pct", "quality": 1, "value": 1.6},
          {"stat": "atk", "quality": 0, "value": 3},
      ]) == (True, 5))

# ---------------------------------------------------------------- 汇总
print()
print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项：" + ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
