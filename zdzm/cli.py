#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""造梦终端 · 交互入口

    python3 -m zdzm              读档/新建
    python3 -m zdzm --new        强制新建
    python3 -m zdzm --no-color   关闭颜色
    python3 -m zdzm --speed 4    战斗倍速
"""
import argparse
import os
import sys
import time

from zdzm.core.rng import Rng
from zdzm.core.state import EQUIP_DR_CAP, LIFESTEAL_CAP, make_player, recalc
from zdzm.core.campaign import Campaign, LEVEL_CAP
from zdzm.core.progress import (
    auto_learn, upgrade_skill, set_loadout, can_learn_active, can_learn_passive,
    auto_spend, downgrade, downgrade_reason,
)
from zdzm.core import gear, storage, workshop as WSHOP
from zdzm.core import raid
from zdzm.data import classes as C
from zdzm.data import zones as Z
from zdzm.data import instances as I
from zdzm.core import collect as COL
from zdzm.data import monsters as MS
import zdzm.ui.menu as MENU
from zdzm.ui.menu import menu, confirm
import zdzm.ui.log as L
from zdzm.data import common_passives as CP
from zdzm.data.skills import SKILLS, PASSIVES
from zdzm.data import artifacts as A

from zdzm.ui import term as _t

VERSION = "0.6.0"
SAVE_HINT = os.path.join("~", ".zdzm")

CL = _t._CMAP


def c(t, k=None):
    return _t.c(_t.line(t) if not _t.USE_UNICODE else t, k)


def vw(s):
    return _t.vw(s)


def pad(s, w):
    return _t.pad(_t.line(s) if not _t.USE_UNICODE else s, w)


def clip(s, w):
    return _t.clip(s, w)


def cols():
    return _t.size()[0]


def rows():
    return _t.size()[1]


def W(requested=62):
    return max(28, min(requested, cols() - 2))


def bar(cur, mx, width=12, color="green"):
    return _t.bar(cur, mx, width, color)


def pw(p):
    return int(round(gear.power(p)))


# ---------------------------------------------------------------- 通用渲染
def panel(title, lines, width=None):
    """统一面板渲染，框线按终端能力自动 Unicode/ASCII。"""
    width = W(width or 62)
    inner = width - 4
    if _t.USE_UNICODE:
        head = (c("╭─ ", "cyan") + c(_t.line(title), "bold")
                + c(" " + "─" * max(0, inner - vw(title) - 1) + "╮", "cyan"))
        sep = c("├" + "─" * (width - 2) + "┤", "cyan")
        bottom = c("╰" + "─" * (width - 2) + "╯", "cyan")
        vbar = c("│", "cyan")
    else:
        # ASCII 头：整行宽度必须 == width
        head = c("+--- " + _t.line(title) + " " +
                 "-" * max(0, width - vw(title) - 7) + "+", "cyan")
        sep = c("+" + "-" * (width - 2) + "+", "cyan")
        bottom = c("+" + "-" * (width - 2) + "+", "cyan")
        vbar = c("|", "cyan")
    out = [head]
    for ln in lines:
        if ln == "-":
            out.append(sep)
        elif ln.startswith("## "):
            t2 = _t.line(ln[3:])
            if _t.USE_UNICODE:
                seg = "─ " + t2 + " "
                out.append(c("├" + seg + "─" * max(0, width - 2 - vw(seg)) + "┤", "cyan"))
            else:
                seg = "- " + t2 + " "
                out.append(c("+" + seg + "-" * max(0, width - 2 - vw(seg)) + "+", "cyan"))
        else:
            out.append(vbar + " " + pad(clip(str(ln), inner), inner) + " " + vbar)
    out.append(bottom)
    return "\n".join(out)


DETAIL_WIDE = 88


def _wrap_detail(lines, width):
    reset = CL["reset"][0]
    for text in lines:
        text = _t.line(text)
        if vw(text) <= width:
            yield text.rstrip()
            continue
        start = used = i = 0
        active = prefix = ""
        while i < len(text):
            match = _t.ANSI_RE.match(text, i)
            if match:
                code = match[0]
                active = "" if code == reset else active + code
                i = match.end()
                continue
            size = vw(text[i])
            if used + size > width:
                yield prefix + text[start:i].rstrip() + (reset if active else "")
                start, used, prefix = i, 0, active
            used += size
            i += 1
        yield prefix + text[start:].rstrip()


def _list_rows(labels, selected, limit, width):
    start = max(0, min(selected - limit // 2, len(labels) - limit))
    lines = []
    for i, label in enumerate(labels[start:start + limit], start):
        mark = _t.sym("▶") if i == selected else " "
        line = clip("  %s %s" % (mark, label), width)
        lines.append(c(line, "bold") if i == selected else line)
    return lines


def _print_detail_list(labels, selected, title, detail, height):
    """详情优先保留完整，空间不够时滚动左侧列表。"""
    width = cols() - 2
    wide = width + 2 >= DETAIL_WIDE
    list_width = width * 2 // 5 if wide else width
    box_width = width - list_width if wide else width
    room = height - 2 - (not wide)
    if box_width >= 28 and room > 0:
        body = list(_wrap_detail(detail, box_width - 4))
        if len(body) > room:
            body = body[:room - 1] + ["…"]
        box = panel(title, body, box_width).splitlines()
    else:
        box = [clip(detail[0], box_width)] if height > 1 else []
    limit = height if wide else height - len(box)
    left = _list_rows(labels, selected, limit, list_width - wide)
    if wide:
        for i in range(max(len(left), len(box))):
            print(pad(left[i] if i < len(left) else "", list_width)
                  + (box[i] if i < len(box) else ""))
    else:
        print("\n".join(left + box))


def _gear_list_limit(height):
    return max(1, height // (3 if cols() >= DETAIL_WIDE else 4))


def _print_gear_view(labels, selected, sections, height, offset):
    width = cols() - 2
    if width < 28 or height < 4:
        print("\n".join(_list_rows(labels, selected, height, width)))
        return 0
    split = (width - 2) // 2
    if len(sections) == 2 and split < 28:
        combined = []
        for title, lines in sections:
            combined.extend(["## " + title, *lines])
        sections = [("装备对照", combined)]
    widths = (split, width - split - 2) if len(sections) == 2 else (width,)
    bodies = [list(_wrap_detail(lines, w - 4)) for (_, lines), w in zip(sections, widths)]
    longest = max(map(len, bodies))
    limit = max(_gear_list_limit(height), height - longest - 2)
    listing = _list_rows(labels, selected, limit, width)
    room = height - len(listing) - 2
    offset = max(0, min(offset, longest - room))
    shown = min(longest, room)
    boxes = []
    for (title, _), body, w in zip(sections, bodies, widths):
        start = max(0, min(offset, len(body) - room))
        if len(body) > room:
            progress = f" {start + 1}/{len(body)}"
            title = clip(title, w - 5 - vw(progress)) + progress
        visible = body[start:start + room]
        boxes.append(panel(title, visible + [""] * (shown - len(visible)), w).splitlines())
    print("\n".join(listing + ["  ".join(row) for row in zip(*boxes)]))
    return offset


MODE_CN = {
    "push": "推图",
    "region": "副本中", "region_loop": "整区循环",
    "instance": "副本中", "town": "城镇",
}


def mode_cn(camp):
    return MODE_CN.get(camp.mode, camp.mode)


def short_name(p, width=10):
    name = p.get("nickname") or p.get("name") or C.CLASSES[p["cls"]]["name"]
    return clip(name, width)


def prompt_str(p, camp):
    s = "%s Lv.%d %d/%d 金%d %s>" % (
        short_name(p, 10), p["level"], p["hp"], p["max_hp"],
        p.get("gold", 0), camp.stage)
    return clip(s, max(12, cols() - 2))


def _mmss(sec):
    sec = int(max(0, sec))
    return "%d:%02d" % (sec // 60, sec % 60)


# ---------------------------------------------------------------- 面板
def show_status(p, camp, speed=1.0):
    lines = []
    pct = int(round(100.0 * p["hp"] / max(1, p["max_hp"])))
    lines.append("生命 %s %s %3d%%" % (
        pad("%d/%d" % (p["hp"], p["max_hp"]), 11),
        bar(p["hp"], p["max_hp"], 12,
            "red" if p["hp"] / max(1, p["max_hp"]) < 0.3 else "green"), pct))
    rmax = p.get("resource_max", 0) or 1
    lines.append("战势 %s %s %s" % (
        pad("%d/%d" % (p.get("resource", 0), rmax), 11),
        bar(p.get("resource", 0), rmax, 12,
            "gold" if p["realm"] else "blue"),
        "洞明" if p["realm"] else ""))
    need = C.xp_to_next(p["level"])
    lines.append("经验 %s %s %3d%%" % (
        pad("%d/%d" % (p.get("xp", 0), need), 11),
        bar(p.get("xp", 0), need, 12, "cyan"),
        int(round(100.0 * p.get("xp", 0) / max(1, need)))))
    lines.append("-")
    lines.append("攻击 %-5d 防御 %-5d 暴击 %.1f%%" % (p["atk"], p["def"], p["crit"]))
    leech, dr = p["lifesteal_pct"], p["dr_pct"]
    lines.append("攻速 %.2f 次/秒  全能吸血 %g%%%s  装备减伤 %g%%%s" % (
        p["aps"], leech, " [满]" if leech >= LIFESTEAL_CAP else "",
        dr, " [满]" if dr >= EQUIP_DR_CAP else ""))
    lines.append("战力 %-5d 金币 %-7d 技能点 %d" % (pw(p), p.get("gold", 0), p["skill_points"]))
    if p["raid_marks"]:
        lines.append(f"团队本代币 {p['raid_marks']}")
    lines.append("-")
    if item := A.active_item(p):
        art = A.artifact(item["key"])
        lines.append("法宝 %s  %s" % (_artifact_label(p["active_artifact"], item),
                                        c(_effect_text(art), "gray")))
    else:
        lines.append("法宝 %s" % c("（无）", "gray"))
    lines.append("进度 %s %s · %s" % (camp.stage, Z.get(camp.stage)["name"], mode_cn(camp)))
    done = len(set(camp.cleared))
    lines.append("已通 %d/%d 关   死亡 %d 次   背包 %d/%d" % (
        done, len(Z.ORDER), camp.deaths, len(p["bag"]), gear.BAG_MAX))
    lines.append("称号 %d 个   %s  倍速 ×%.0f" % (
        len(p.get("titles") or []), c("titles 查看", "gray"), speed))
    return panel("%s Lv.%d" % (short_name(p, 14), p["level"]), lines, 58)


def _effect_text(art):
    eff = art.get("effect") or {}
    out = []
    if eff.get("resource_gain_mult"):
        out.append("生势 +%d%%" % round((eff["resource_gain_mult"] - 1) * 100))
    if eff.get("realm_threshold_delta"):
        out.append("洞明阈值 %d" % eff["realm_threshold_delta"])
    if eff.get("realm_damage_mult"):
        out.append("洞明伤害 +%d%%" % round((eff["realm_damage_mult"] - 1) * 100))
    if eff.get("cost_refund"):
        out.append("耗势返还 %d" % eff["cost_refund"])
    return "  ".join(out)


def item_line(it):
    unit = {"atk": "攻", "matk": "法攻", "def": "防", "hp": "血", "crit": "暴击"}.get(it["main"], it["main"])
    plus = "+%d " % it["plus"] if it.get("plus") else ""
    return "%s%s %s %s%d ·%d" % (
        plus, it["name"], gear.QUALITY_NAMES[it["quality"]],
        unit, round(it["value"] * (1 + it.get("plus", 0) * 0.04)), it.get("ilvl", 0))


_ITEM_QUALITY_COLORS = ("gray", "green", "blue", "magenta", "gold")


def _item_name(it):
    return c(it["name"], _ITEM_QUALITY_COLORS[it["quality"]])


_ITEM_STATS = {
    "atk": ("攻击", ""), "matk": ("法术攻击", ""), "def": ("防御", ""), "hp": ("生命", ""),
    "crit": ("暴击率", "%"),
    "aps_pct": ("攻速", "%"), "lifesteal_pct": ("全能吸血", "%"), "dr_pct": ("减伤", "%"),
}


def _item_affix_lines(it):
    affixes = it.get("affixes")
    if affixes:
        yield "词条"
        for roll in affixes:
            label, unit = _ITEM_STATS[roll["stat"]]
            quality = roll["quality"]
            yield c("[%s] %s +%g%s" % (
                gear.QUALITY_NAMES[quality], label, roll["value"], unit),
                _ITEM_QUALITY_COLORS[quality])


def _swap_text(slot, gain):
    change = f" {gain:+.2f}" if abs(gain) > gear.POWER_EPSILON else "持平"
    return f"换上{gear.SLOT_NAMES[slot]}：战力{change}"


def _item_requirement(it):
    cls = gear.required_class(it)
    return "仅%s可穿戴" % C.CLASSES[cls]["name"] if cls else ""


def _item_details(it, slot, fresh=False, swap=None):
    if it is None:
        return ["%s没有装备。" % slot, "击败敌人获取装备，或从背包穿戴。"]
    plus = it.get("plus", 0)
    base = it["value"]
    bonus = base * plus * gear.STRENGTHEN_STEP
    attr, unit = _ITEM_STATS[it["main"]]
    quality = it["quality"]
    lines = [
        _item_name(it),
        "品质 %s  ·  ilvl %d" % (
            c(gear.QUALITY_NAMES[quality], _ITEM_QUALITY_COLORS[quality]), it.get("ilvl", 0)),
        f"{attr} +{base + bonus:g}{unit}",
        f"基础 {base:g}{unit}  ·  强化 +{plus}（属性 +{bonus:g}{unit}）",
        "排序评分 %g" % gear.score(it),
    ]
    if requirement := _item_requirement(it):
        lines.insert(2, requirement)
    if swap is not None and swap[0] is not None:
        lines.append(_swap_text(*swap))
    lines.extend(_item_affix_lines(it))
    sd = A.set_def(it.get("set_key"))
    if sd:
        lines.append("所属套装：" + sd["name"])
    if it.get("src"):
        lines.append("来源：" + it["src"])
    if it.get("locked") or fresh:
        lines.append("  ·  ".join(s for s, on in (
            ("已锁定", it.get("locked")), ("刚获得", fresh)) if on))
    return lines


def _gear_summary(p):
    mat = p.get("materials", {}).get(gear.MAT_ADVANCE, 0)
    lines = ["战力 %d   进阶材料 %d（每次进阶 %d 个）" % (
        pw(p), mat, gear.ADVANCE_MATERIALS)]
    counts = {}
    for it in p["equipped"].values():
        if it and it.get("set_key"):
            counts[it["set_key"]] = counts.get(it["set_key"], 0) + 1
    if not counts:
        lines.append("套装：未激活")
    else:
        for sk, n in counts.items():
            sd = A.set_def(sk) or {"name": sk, "pieces": [], "bonus2": {}, "bonus4": {}}
            parts = []
            if n >= 2:
                parts.append("2件 " + _bonus_text(sd["bonus2"]))
            if n >= 4:
                parts.append("4件 " + _bonus_text(sd["bonus4"]))
            if n < 2:
                parts.append(c("还差 %d 件生效" % (2 - n), "gray"))
            lines.append("套装：%s %d/%d   %s" % (sd["name"], n, len(sd["pieces"]),
                                                "  ".join(parts)))
    return lines


def show_gear(p):
    lines = []
    for slot in gear.SLOT_ORDER:
        it = p["equipped"].get(slot)
        lines.append("%s %s" % (gear.SLOT_NAMES[slot], item_line(it) if it else "（空）"))
        if it:
            lines.extend("  " + row for row in _item_affix_lines(it))
    return panel("装备", lines + ["-"] + _gear_summary(p) + [
        "npc → 太上乾坤炉：强化、升阶、合成装备",
    ], 58)


def gear_menu(camp):
    p = camp.p
    if not sys.stdin.isatty():
        print(show_gear(p))
        return
    idx = 0
    offset = 0
    while True:
        labels = []
        for slot in gear.SLOT_ORDER:
            it = p["equipped"].get(slot)
            labels.append("%s  %s" % (gear.SLOT_NAMES[slot], _item_name(it) if it else "（空）"))
        slot = gear.SLOT_ORDER[idx]
        slot_name = gear.SLOT_NAMES[slot]
        detail = _item_details(p["equipped"].get(slot), slot_name)
        summary = _gear_summary(p)
        MENU.begin()
        print("  " + c(_t.sym("◆") + " 装备", "cyan"))
        offset = _print_gear_view(labels, idx, [("当前穿戴 · " + slot_name, detail)],
                                  MENU.capacity(3 + len(summary)), offset)
        for text in summary + [
            "npc → 太上乾坤炉：强化、升阶与合成",
            "↑↓ 选择  u 脱下  j/k 滚动详情  Esc/q 返回",
        ]:
            print("  " + clip(text, cols() - 4))
        MENU.settle()
        key = MENU._read_key()
        if key in ("back", "quit"):
            MENU.clear_menu()
            return
        if key in ("up", "down"):
            idx = (idx + (1 if key == "down" else -1)) % len(labels)
            offset = 0
        elif key in ("j", "k"):
            offset += 1 if key == "j" else -1
        elif key == "u":
            it = p["equipped"].get(slot)
            MENU.clear_menu()
            if not it:
                print("  该槽未装备")
            elif len(p["bag"]) >= gear.BAG_MAX:
                print("  背包已满，无法脱下")
            else:
                p["bag"].append(p["equipped"].pop(slot))
                recalc(p)
                camp.save_now()
                print("  已脱下 %s，放入背包" % it["name"])
                offset = 0


def _bonus_text(b):
    unit = {"def": "防御", "hp": "生命", "atk": "攻击"}
    return " ".join("%s+%d" % (unit.get(k, k), v) for k, v in b.items()) or "—"


def show_common(p):
    lines = []
    for c0 in CP.all_of():
        lv = CP.level_of(p, c0["key"])
        cur = CP.label(c0, lv) if lv else "—"
        nxt = CP.label(c0, lv + 1) if lv < CP.MAX_LEVEL else "已满"
        price = CP.cost_of(lv)
        tail = ("升级 %d 金" % price) if price is not None else c("已满", "gold")
        lines.append("%s %d/5  %s → %s   %s" % (
            pad(c0["name"], 5), lv, pad(cur, 8), pad(nxt, 8), tail))
    lines.append("-")
    total = sum(CP.cost_of(CP.level_of(p, c0["key"])) or 0 for c0 in CP.all_of())
    lines.append("金币 %d   全部升一级需 %d" % (p.get("gold", 0), total))
    lines.append(c("灵泉对破妄 = 战势上限，洞明阈值同步抬高（保持触发难度）", "gray"))
    return panel("通用被动", lines, 62)


def show_bag(p, limit=None):
    if not p["bag"]:
        return panel("背包", [c("空空如也", "gray")])
    bag = gear.sorted_bag(p)
    limit = limit or max(8, rows() - 8)
    lines = []
    for i, it in enumerate(bag[:limit]):
        slot, g = gear.best_slot(p, it)
        if it.get("locked"):
            mark = c("锁", "gold")
        elif slot is None:
            mark = c("禁", "red")
        elif g > gear.POWER_EPSILON:
            mark = c(_t.sym("↑"), "green")
        elif g < -gear.POWER_EPSILON:
            mark = c(_t.sym("↓"), "gray")
        else:
            mark = "="
        lines.append("[%2d] %s %s" % (i, mark, item_line(it)))
        preview = _swap_text(slot, g) if slot else _item_requirement(it)
        lines.append(("  排序评分 %g  " % gear.score(it) + preview).rstrip())
        lines.extend("  " + row for row in _item_affix_lines(it))
    if len(bag) > limit:
        lines.append(c("…… 还有 %d 件（进背包分页查看）" % (len(bag) - limit), "gray"))
    lines.append("-")
    sellable = sum(gear.sell_price(x) for x in p["bag"] if not x.get("locked"))
    lines.append("共 %d 件（锁定 %d）  可卖 %d 金币  金币 %d" % (
        len(bag), sum(1 for x in p["bag"] if x.get("locked")), sellable, p.get("gold", 0)))
    lines.append(c("equip/sell/lock N 与面板编号一致（0 起）", "gray"))
    return panel("背包", lines, 62)


def show_skills(p):
    lines = []
    for key in sorted(SKILLS):
        sk = SKILLS[key]
        lv = p["skills"].get(key, 0)
        slot = c("●", "green") if key in p["loadout"] else c(" ", "gray")
        if lv:
            lines.append("%s %s %s %d/5" % (slot, key[-3:], pad(sk["name"], 10), lv))
        elif can_learn_active(p, key):
            lines.append("%s %s %s %s" % (slot, key[-3:], pad(sk["name"], 10),
                                          c("可学习", "green")))
        else:
            lines.append("%s %s %s %s" % (c(" ", "gray"), key[-3:],
                                          pad(sk["name"], 10),
                                          c(_req_text(p, key), "gray")))
    lines.append("-")
    for key in sorted(PASSIVES):
        ps = PASSIVES[key]
        lv = p["passives"].get(key, 0)
        if lv:
            lines.append("  %s %s %d/5  %s" % (key[-3:], pad(ps["name"], 10), lv,
                                               c(ps["type"], "gray")))
        elif can_learn_passive(p, key):
            lines.append("  %s %s %s" % (key[-3:], pad(ps["name"], 10),
                                         c("可学习", "green")))
        else:
            lines.append("  %s %s %s" % (key[-3:], pad(ps["name"], 10),
                                         c(_req_text(p, key), "gray")))
    lines.append("-")
    lines.append("技能点 %d   ●装配中 %d/5" % (p["skill_points"], len(p["loadout"])))
    return panel("技能", lines, 58)


_AFFINITY_LABELS = {
    "atk": "攻击", "skill_pct": "技能伤害", "resource_pct": "生势",
    "hp": "生命", "def": "物防",
}


def _affinity_text(growth):
    if not growth:
        return "旧版未定相；首次升级为水相 1.0"
    stat, amount = A.affinity_bonus(growth)
    return "%s相 · 成长 %.1f · %s +%d%s" % (
        growth["element"], growth["growth"] / 10, _AFFINITY_LABELS[stat], amount,
        "%" if stat.endswith("_pct") else "")


def _cost_lines(p, cost):
    gold, materials = cost
    return [f"金币：需 {gold}，持有 {p['gold']}"] + [
        f"{WSHOP.MATERIAL_NAMES[k]}：需 {count}，持有 {p['materials'].get(k, 0)}"
        for k, count in materials.items()
    ]


def _artifact_label(index, item):
    name = A.artifact(item["key"])["name"]
    growth = item.get("growth")
    tail = f" {growth['element']}相 Lv{growth['level']} {growth['growth'] / 10:.1f}" if growth else ""
    return f"[{index}] {name}{tail}"


def _artifact_details(p, index):
    item = p["artifacts"][index]
    art = A.artifact(item["key"])
    growth = item.get("growth")
    level = growth["level"] if growth else 1
    quality = art["quality"]
    rank = c(gear.QUALITY_NAMES[quality], _ITEM_QUALITY_COLORS[quality])
    lines = [f"[{index}] {art['name']}"]
    if item["key"] != A.TIDE_SEAL:
        lines.extend([f"品阶：{rank}", "固有效果：" + _effect_text(art), art["desc"], "暂不可培养"])
        return lines
    lines.extend([f"品阶：{rank}   法宝 Lv{level}/{A.MAX_LEVEL}",
                  _affinity_text(growth), "固有效果：" + _effect_text(art), art["desc"]])
    if quote := WSHOP.artifact_upgrade_quote(p, index):
        lines.append(f"升至 Lv{level + 1}：")
        lines.extend(_cost_lines(p, quote[1]))
    else:
        lines.append("已到等级上限")
    return lines


def show_artifact(p):
    owned = p["artifacts"]
    if not owned:
        return panel("法宝", ["还没有法宝。龙宫旧潮的五件史诗可以合成定潮玄印。",
                              "牛魔旧战场的稀有奖励是熔脉劫核。"], 58)
    lines = []
    for i in range(len(owned)):
        if lines:
            lines.append("-")
        detail = _artifact_details(p, i)
        mark = "已穿戴" if i == p["active_artifact"] else "未穿戴"
        lines.extend([f"{detail[0]} · {mark}", *detail[1:]])
    lines.append("artifact <编号> 切换；npc 升级法宝")
    return panel("法宝", lines, 58)


def artifact_menu(camp):
    p = camp.p
    owned = p["artifacts"]
    if not owned or not sys.stdin.isatty():
        print(show_artifact(p))
        return
    idx = p["active_artifact"] or 0
    while True:
        labels = [("● " if i == p["active_artifact"] else "○ ") + _artifact_label(i, item)
                  for i, item in enumerate(owned)]
        MENU.begin()
        print("  " + c(_t.sym("◆") + " 法宝", "cyan"))
        _print_detail_list(labels, idx, "法宝详情", _artifact_details(p, idx), MENU.capacity(2))
        print("  " + clip("↑↓ 选择  回车穿戴  u 升级  Esc/q 返回", cols() - 4))
        MENU.settle()
        pressed = MENU._read_key()
        if pressed in ("back", "quit"):
            MENU.clear_menu()
            return
        if pressed in ("up", "down"):
            idx = (idx + (1 if pressed == "down" else -1)) % len(owned)
        elif pressed == "enter":
            _equip_artifact(camp, idx)
        elif pressed == "u":
            MENU.clear_menu()
            _upgrade_artifact(camp, idx)


def _equip_artifact(camp, index):
    if camp.p["active_artifact"] != index:
        camp.p["active_artifact"] = index
        recalc(camp.p)
        camp.save_now()


def show_titles(p):
    titles = p.get("titles") or []
    if not titles:
        return panel("称号", [c("还没有称号。完成收集面板的条件可解锁", "gray")])
    lines = ["%s %s" % (c("·", "gold"), t) for t in titles]
    lines.append("-")
    lines.append("共 %d 个（称号只做展示，不加属性）" % len(titles))
    return panel("称号", lines, 52)


HELP_GROUPS = [
    ("查看", [
        ("status / s", "角色面板、战力、进度"),
        ("gear / g", "↑↓ 看属性、词条、套装和材料"),
        ("bag / b", "↑↓ 对照装备，d 分解／v 批量分解"),
        ("skills / sk", "↑↓ 看技能效果，回车 +1，d 降级"),
        ("loadout", "技能装配（5 个主动槽）"),
        ("collect / c", "9 项收集进度"),
        ("artifact / art", "法宝详情、穿戴与 u 快捷升级"),
        ("titles", "已获得称号"),
    ]),
    ("战斗", [
        ("push", "自动推图；死亡回本区入口，篇章末停下"),
        ("farm 1", "整区循环；farm 1-3 也从 1-1 开始"),
        ("enter", "选副本进入（主线 / 隐藏副本）"),
    ]),
    ("成长", [
        ("learn A06 [等级]", "学单个技能，可连续升到目标等级"),
        ("learn all|auto", "全学 / 一键推荐"),
        ("common", "通用被动，金币升级"),
        ("npc", "多宝道人／太上乾坤炉"),
    ]),
    ("系统", [
        ("setting", "切换朴素／色彩模式"),
        ("clear / cls", "清屏"),
        ("save", "立即存档（升级/通关也会自动存）"),
        ("quit / q", "存档并退出（Ctrl+C 不会退出）"),
        ("help / h", "这份帮助"),
    ]),
]


def help_lines():
    col = max(vw(cmd) for _, items in HELP_GROUPS for cmd, _ in items) + 3
    out = []
    for title, items in HELP_GROUPS:
        out.append("## " + title)
        for cmd, desc in items:
            out.append(cmd + " " * max(1, col - vw(cmd)) + desc)
    out.extend(["-", "强化、升阶、合成与法宝升级均确认后才扣费。"])
    out.append("## 启动参数")
    out.append("--new  强制新建   --no-color  关闭颜色")
    out.append("--speed 4  战斗倍速（默认 1）")
    out.append("ZDZM_NO_HUD=1  关掉战斗底栏")
    return out


# ---------------------------------------------------------------- 技能
def _req_text(p, key):
    d = SKILLS.get(key) or PASSIVES.get(key) or {}
    unlock = d.get("unlock", 1)
    if p["level"] < unlock:
        if unlock > LEVEL_CAP:
            return "需 Lv%d（地府篇）" % unlock
        return "等级不足（需 Lv%d）" % unlock
    pre = d.get("prereq")
    if pre:
        k, lv = pre
        cur = p["skills"].get(k, 0) or p["passives"].get(k, 0)
        if cur < lv:
            nm = (SKILLS.get(k) or PASSIVES.get(k) or {}).get("name", k[-3:])
            return "需要 %s 到 %d 级（当前 %d）" % (nm, lv, cur)
    return "可学习"


def _short_req(p, key):
    d = SKILLS.get(key) or PASSIVES.get(key) or {}
    if p["level"] < d.get("unlock", 1):
        u = d["unlock"]
        return "需 Lv%d" % u if u <= LEVEL_CAP else "需 Lv%d 地府" % u
    pre = d.get("prereq")
    if pre:
        k, lv = pre
        cur = p["skills"].get(k, 0) or p["passives"].get(k, 0)
        if cur < lv:
            nm = (SKILLS.get(k) or PASSIVES.get(k) or {}).get("name", k[-3:])
            return "需 %s %d级" % (nm, lv)
    return "可学习"


def _skill_details(p, key, lv):
    active = key in SKILLS
    d = SKILLS[key] if active else PASSIVES[key]
    i = max(0, min(lv - 1, 4))

    def value(field, unit="", scale=1):
        values = d[field]
        current = f"{values[i] * scale:g}{unit}"
        if 0 < lv < 5 and values[i + 1] != values[i]:
            return f"{current}→{values[i + 1] * scale:g}{unit}"
        return current

    rank = f"{lv}/5 级" if lv else "未学，1 级预览"
    lines = [f"{d['name']}  ·  {'主动' if active else '被动'}  ·  {rank}"]
    if active:
        hits, cost = d["hits"], d["cost"]
        damage = value("mult", "%", 100)
        if hits > 1:
            lines.append(f"连击 {hits} 段，每段造成 {damage} 攻击力的伤害。")
        else:
            lines.append(f"对当前目标造成 {damage} 攻击力的伤害。")
        if cost:
            lines.append(f"消耗 {cost} 点战势。")
        else:
            lines.append(f"获得 {value('gain', scale=hits)} 点战势。")
            if d.get("gain_bonus"):
                lines.append(f"多段额外生势：{value('gain_bonus')} 点。")
        if d.get("realm_add"):
            threshold = p["realm_threshold"] + A.realm_threshold_delta(p)
            lines.append(f"战势达到 {threshold} 点进入洞明。")
            lines.append(f"洞明时追加 {value('realm_add', '%', 100)} 攻击力伤害，不暴击。")
        if d.get("self_dr"):
            lines.append(f"施放后 {d['dr_dur']:g} 秒内，自身减伤 {d['self_dr']:.0%}。")
        if d.get("debuff_def"):
            lines.append(f"使目标显妄：物防降低 {value('debuff_def', '%')}，持续 {value('debuff_dur', ' 秒')}。")
        cast = f"读条 {d['cast']:g} 秒" if d["cast"] else "瞬发"
        lines.append(f"{cast}  ·  冷却 {value('cd', ' 秒')}")
        vuln = MS.BROKEN_TAKEN_MULT - 1
        lines.append(f"削减 {d['poise'] * hits:g} 点韧性。")
        lines.append(f"韧性归零时破韧：{MS.BROKEN_DURATION:g} 秒内目标受伤 +{vuln:.0%}。")
    elif key == "C01_P01":
        lines.extend([
            f"耗势技能施放后 {d['window']:g} 秒内，",
            f"下次施放技能额外获得 {value('extra_gain')} 点战势，普攻不消耗加成。",
            "5 级：停止攻击 6 秒才开始衰减，而非 4 秒。",
        ])
    elif key == "C01_P02":
        lines.append(f"未进入洞明且战势在 40–79 时，伤害 +{value('dmg_mid', '%')}。")
        lines.append(f"进入洞明时，改为伤害 +{value('dmg_realm', '%')}。")
    elif key == "C01_P03":
        lines.append(f"施放踏虚行或回锋照影后，{d['window']:g} 秒内攻速 +{value('haste', '%')}。")
    elif key == "C01_P04":
        lines.append(f"攻击显妄目标时，削减的韧性提高 {value('break_bonus', '%')}。")
        lines.append("显妄由照妄横扫施加；破韧量不是额外伤害。")
    elif key == "C01_P05":
        lines.extend([
            f"累计扣除 {d['cost_threshold']} 点战势后，回复 {value('heal_pct', '%', 100)} 最大生命。",
            f"触发后 {d['dr_dur']:g} 秒内减伤 {value('dr', '%')}，间隔至少 {d['icd']:g} 秒。",
        ])
    elif key == "C01_P06":
        lines.extend([
            f"洞明中施放耗势技能，留下 {d['window']:g} 秒破隙。",
            f"期间在洞明中施放另一种耗势技能，返还 {value('refund')} 点战势。",
            f"额外伤害 +{value('dmg', '%')} 目前只显示在日志中，不扣目标生命。",
            f"5 级：消耗破隙时，缩短断岳裁剩余冷却 {d['mastery_cd']:g} 秒。",
        ])
    elif key == "C01_P07":
        lines.extend([
            f"设计：踏虚行或回锋照影后，{d['window']:g} 秒内额外减伤 {value('dr', '%')}。",
            "当前版本：额外减伤会被主动技能覆盖，尚不生效。",
        ])
    elif key == "C01_P08":
        lines.extend([
            f"显妄额外降低 {value('def_extra')} 个百分点物防，",
            f"并延长 {value('dur_extra', ' 秒')}。显妄由照妄横扫施加。",
            f"5 级：对显妄目标的伤害再提高 {d['mastery_dmg']}%。",
        ])

    if lv == 0:
        lines.append(f"解锁：角色 Lv{d['unlock']}。")
        if d["prereq"]:
            pre, need = d["prereq"]
            lines.append(f"前置：{SKILLS[pre]['name']} {need} 级。")
        lines.append(_req_text(p, key))
    elif lv < 5:
        lines.append("升级耗 1 点；箭头后为下一级数值。")
    return lines


def _learn(p, key, active):
    from zdzm.core.progress import learn_active, learn_passive
    return learn_active(p, key) if active else learn_passive(p, key)


def _skill_left(p, k, name, lv, is_active, st):
    tag = "" if is_active else " 被动"
    if st == "learned":
        slot = _t.sym("●") if (is_active and k in p["loadout"]) else " "
        return "%s %s %d/5%s" % (slot, name, lv, tag)
    req = c("可学习", "green") if st == "available" else c(_short_req(p, k), "gray")
    return "  %s %s%s" % (name, req, tag)


def skill_menu(p):
    """技能加点：宽屏列表+详情，窄屏列表+选中项详情。"""
    if not sys.stdin.isatty():
        print(show_skills(p))
        return

    def build():
        res = []
        for k in sorted(SKILLS):
            lv = p["skills"].get(k, 0)
            st = "learned" if lv else ("available" if can_learn_active(p, k) else "locked")
            res.append([k, SKILLS[k]["name"], lv, True, st])
        for k in sorted(PASSIVES):
            lv = p["passives"].get(k, 0)
            st = "learned" if lv else ("available" if can_learn_passive(p, k) else "locked")
            res.append([k, PASSIVES[k]["name"], lv, False, st])
        return res

    idx = 0
    toast = ""
    while True:
        all_rows = build()
        n = len(all_rows)
        idx = max(0, min(idx, n - 1))
        MENU.begin()
        print("  " + c(_t.sym("◆") + " 技能加点", "cyan") + "   " +
              c("技能点 %d" % p["skill_points"], "gold") + "   " +
              c("Lv%d / 上限 %d" % (p["level"], LEVEL_CAP), "gray"))

        key, _, lv, _, _ = all_rows[idx]
        labels = [_skill_left(p, *entry) for entry in all_rows]
        _print_detail_list(labels, idx, "技能详情", _skill_details(p, key, lv),
                           MENU.capacity(2))

        tip = toast or "↑↓ 选择   回车 学习/升级   d 降级   Esc/q 返回"
        print("  " + c(clip(tip, cols() - 4), "red" if toast else "gray"))
        MENU.settle()
        toast = ""

        key = MENU._read_key()
        if key == "up":
            idx = (idx - 1) % n
        elif key == "down":
            idx = (idx + 1) % n
        elif key == "enter":
            k, name, lv, is_active, st = all_rows[idx]
            if st == "learned":
                if lv >= 5:
                    toast = "%s 已满级" % name
                elif p["skill_points"] <= 0:
                    toast = "技能点不足（需要 1 点）"
                else:
                    upgrade_skill(p, k, 1)
                    toast = "%s 升到 %d 级（-1 点）" % (name, lv + 1)
            elif st == "available":
                if p["skill_points"] <= 0:
                    toast = "技能点不足（需要 1 点）"
                else:
                    ok = _learn(p, k, is_active)
                    toast = ("学会 %s（-1 点）" % name) if ok else \
                        "学不了：%s" % _short_req(p, k)
            else:
                toast = "%s：%s" % (name, _short_req(p, k))
        elif key == "d":
            k, name, lv, is_active, st = all_rows[idx]
            reason = downgrade_reason(p, k)
            if reason:
                toast = reason
            else:
                downgrade(p, k)
                toast = "%s 降级 / 遗忘（+1 点）" % name
        elif key in ("back", "quit"):
            MENU.clear_menu()
            return


def loadout_menu(p):
    """技能装配：↑↓ 选槽，回车换技能，d 卸下，q 返回。"""
    if not sys.stdin.isatty():
        print(c("  当前装配：%s" % " ".join(k[-3:] for k in p["loadout"]), "gray"))
        return

    slots = [""] * 5
    for i, k in enumerate(p["loadout"][:5]):
        slots[i] = k
    idx = 0
    toast = ""
    while True:
        MENU.begin()
        print("  " + c(_t.sym("◆") + " 技能装配", "cyan") + "   " +
              c("5 个主动槽", "gray"))
        for i in range(5):
            k = slots[i]
            name = SKILLS[k]["name"] if k else c("（空）", "gray")
            mark = _t.sym("▶") if i == idx else " "
            line = "  %s [%d] %s" % (mark, i + 1, pad(name, 10))
            print(c(line, "bold") if i == idx else line)
        tip = toast or "↑↓ 选择槽位   回车 更换   d 卸下   Esc/q 返回"
        print(c("  " + tip, "red" if toast else "gray"))
        MENU.settle()
        toast = ""

        key = MENU._read_key()
        if key == "up":
            idx = (idx - 1) % 5
        elif key == "down":
            idx = (idx + 1) % 5
        elif key == "enter":
            avail = [k for k in sorted(p["skills"]) if k not in slots]
            if not avail:
                toast = "没有可换的技能（先去 skills 学新主动）"
                continue
            opts = [(SKILLS[k]["name"], k, "%d/5" % p["skills"][k]) for k in avail]
            pick = menu("选择技能", opts)
            if pick in (None, "back"):
                continue
            slots[idx] = pick
            got = set_loadout(p, [x for x in slots if x])
            toast = "装配：%s" % " ".join(k[-3:] for k in got)
        elif key == "d":
            if not slots[idx]:
                toast = "这个槽本来就是空的"
                continue
            slots[idx] = ""
            set_loadout(p, [x for x in slots if x])
            toast = "已卸下"
        elif key in ("back", "quit"):
            MENU.clear_menu()
            return


def common_menu(p):
    if not sys.stdin.isatty():
        print(show_common(p))
        return

    idx = 0
    toast = ""
    while True:
        MENU.begin()
        all_rows = CP.all_of()
        n = len(all_rows)
        idx = max(0, min(idx, n - 1))
        print("  " + c(_t.sym("◆") + " 通用被动", "cyan") + "   " +
              c("金币 %d" % p.get("gold", 0), "gold"))
        for i, c0 in enumerate(all_rows):
            lv = CP.level_of(p, c0["key"])
            mark = _t.sym("▶") if i == idx else " "
            cur = CP.label(c0, lv) if lv else "—"
            nxt = CP.label(c0, lv + 1) if lv < CP.MAX_LEVEL else "已满"
            price = CP.cost_of(lv)
            tail = c("升级 %d" % price, "green") if price is not None else c("已满", "gold")
            line = "  %s %s %d/5  %s %s → %s   %s" % (
                mark, pad(c0["name"], 5), lv, pad(c0["desc"], 8),
                pad(cur, 9), pad(nxt, 9), tail)
            print(c(line, "bold") if i == idx else line)
        tip = toast or "↑↓ 选择   回车 升级（会先确认）   Esc/q 返回"
        print(c("  " + tip, "red" if toast else "gray"))
        MENU.settle()
        toast = ""

        key = MENU._read_key()
        if key == "up":
            idx = (idx - 1) % n
        elif key == "down":
            idx = (idx + 1) % n
        elif key in ("enter", " "):
            c0 = all_rows[idx]
            lv = CP.level_of(p, c0["key"])
            price = CP.cost_of(lv)
            if price is None:
                toast = "%s 已满级" % c0["name"]
                continue
            if p.get("gold", 0) < price:
                toast = "金币不足：需要 %d，现有 %d" % (price, p.get("gold", 0))
                continue
            if not confirm("%s %d→%d 级，花 %d 金？" % (c0["name"], lv, lv + 1, price)):
                toast = "已取消"
                continue
            ok, price, nl = CP.upgrade(p, c0["key"])
            if ok:
                recalc(p)
                toast = "%s 升到 %d 级，花费 %d 金币" % (c0["name"], nl, price)
            else:
                toast = "金币不足（需要 %d）" % price
        elif key in ("back", "quit"):
            MENU.clear_menu()
            return


def _confirm_sell_all(p, sold, where):
    by_q = {}
    for x in sold:
        by_q[x["quality"]] = by_q.get(x["quality"], 0) + 1
    parts = ["%d件%s" % (n_, gear.QUALITY_NAMES[q])
             for q, n_ in sorted(by_q.items(), reverse=True)]
    g = sum(gear.sell_price(x) for x in sold)
    return confirm("%s全卖 %d 件（%s），共 +%d 金？不可撤销" % (
        where, len(sold), " ".join(parts), g))


def _bag_salvage(camp, item=None):
    quote = WSHOP.salvage_quote(camp.p, item)
    items, gains = quote
    if not items:
        return "已锁定，先按 l 解锁" if item is not None else "没有可批量分解的装备"
    gain = "  ".join(f"{WSHOP.MATERIAL_NAMES[k]} +{n}" for k, n in gains.items())
    if item is None:
        title = "批量分解"
        lines = [f"将分解背包 {len(items)} 件（跳过锁定与已强化）",
                 "法宝合成原件也会被分解；要保留的请先锁定。"]
    else:
        title = "分解选中装备"
        lines = [_item_name(item), "%s  ·  物品等级 %d  ·  强化 +%d" % (
            gear.QUALITY_NAMES[item["quality"]], item["ilvl"], item.get("plus", 0))]
    MENU.clear_menu()
    print(panel(title, [*lines, "产出：" + gain], 58))
    if not confirm("确认分解？不可撤销。"):
        return "已取消"
    WSHOP.salvage(camp.p, quote)
    camp.save_now()
    return f"已分解 {len(items)} 件：{gain}"


def bag_menu(camp):
    """背包：分页列表 + 底部按钮区。编号与命令行完全一致（0 起）。"""
    p = camp.p
    if not sys.stdin.isatty():
        print(show_bag(p))
        return
    _bag_loop(camp)


def _bag_loop(camp):
    p = camp.p
    idx = 0
    page = 0
    offset = 0
    toast = ""
    seen = p.get("bag_seen") or 0        # 上次看背包的时刻，"新"= 之后捡的
    while True:
        width = cols()
        if width >= 76:
            footer = [
                "─" * max(0, width - 6),
                "[↑↓]选择  [⏎]穿上  [l]锁定  [x]卖出  [←→]翻页  [q]返回",
                "[1]普通 [2]精良 [3]稀有 [4]史诗 [5]传说 [a]全卖 [w]换装 [j/k]详情",
            ]
        else:
            footer = [
                "[↑↓]选 [⏎]穿 [l]锁 [x]卖 [←→]页 [q]退",
                "[1-5]按品质卖 [a]全卖 [w]换装 [j/k]详情",
            ]
        wallet = p["materials"]
        balance = "  ".join(f"{WSHOP.MATERIAL_NAMES[k]} {wallet.get(k, 0)}"
                            for k in (WSHOP.MAT_IRON, WSHOP.MAT_SILK, A.TIDE_DUST))
        footer.append("[d]分解 [v]批量分解  " + balance)
        height = MENU.capacity(len(footer) + 3)   # 标题、反馈、确认各一行
        page_size = min(gear.BAG_PAGE, _gear_list_limit(height))
        MENU.begin()
        bag = gear.sorted_bag(p)
        n = len(bag)
        pages = max(1, (n + page_size - 1) // page_size)
        page = max(0, min(page, pages - 1))
        start = page * page_size
        page_rows = bag[start:start + page_size]
        if idx < start:
            idx = start
        if idx >= start + len(page_rows):
            idx = start + max(0, len(page_rows) - 1)

        new_count = sum(it.get("got", 0) > seen for it in bag)
        head = "  %s 背包   %d/%d 格  第 %d/%d 页  金币 %d" % (
            _t.sym("◆"), n, gear.BAG_MAX, page + 1, pages, p.get("gold", 0))
        if new_count:
            head += "   新 %d 件" % new_count
        print(c(clip(head, cols() - 2), "cyan"))
        labels = []
        for i, it in enumerate(page_rows, start):
            tags = (" 锁" if it.get("locked") else "") + (" 新" if it.get("got", 0) > seen else "")
            labels.append("[%2d] %s%s" % (i, _item_name(it), tags))
        if page_rows:
            it = bag[idx]
            swap = gear.best_slot(p, it)
            target = swap[0] or it["slot"]
            slot_name = gear.SLOT_NAMES.get(target, "对应部位")
            worn = p["equipped"].get(target)
            sections = [
                ("选中装备", _item_details(it, slot_name, fresh=it.get("got", 0) > seen, swap=swap)),
                ("当前穿戴 · " + slot_name, _item_details(worn, slot_name) if worn else ["未装备"]),
            ]
        else:
            sections = [("装备详情", ["击败敌人获取装备。能填空槽的装备会直接穿上。"])]
        offset = _print_gear_view(labels or ["（空）"], idx - start if page_rows else -1,
                                  sections, height, offset)

        for line in footer:
            print(c("  " + clip(line, width - 4), "gray"))
        print(c("  " + clip(toast, max(10, cols() - 6)), "green") if toast else "")
        MENU.settle()
        toast = ""

        key = MENU._read_key()
        if key in ("j", "k"):
            offset += 1 if key == "j" else -1
            continue
        offset = 0
        if key == "up":
            idx = max(0, idx - 1)
        elif key == "down":
            idx = min(max(0, n - 1), idx + 1)
        elif key in ("enter", "e") and page_rows:
            slot, g = swap
            if slot is None:
                toast = _item_requirement(it) or "这个部位没有对应槽位"
                continue
            if g < -gear.POWER_EPSILON and not confirm("%s 会让战力 %+.2f，仍要换？" % (
                    it["name"], g)):
                toast = "已取消"
                continue
            old = gear.equip(p, it, slot)
            p["bag"].remove(it)
            if old:
                p["bag"].append(old)
            toast = "穿上 %s%s" % (it["name"], "，换下 %s" % old["name"] if old else "")
        elif key == "l" and page_rows:
            it = bag[idx]
            it["locked"] = not it.get("locked")
            toast = "%s %s" % ("已锁定" if it["locked"] else "已解锁", it["name"])
        elif key == "x" and page_rows:
            it = bag[idx]
            if it.get("locked"):
                toast = "已锁定，先按 l 解锁"
            elif it["quality"] >= 3 and not confirm(
                    "卖出%s %s（+%d 金）？" % (
                        gear.QUALITY_NAMES[it["quality"]], it["name"],
                        gear.sell_price(it))):
                toast = "已取消"
            else:
                p["bag"].remove(it)
                g = gear.sell_price(it)
                p["gold"] = p.get("gold", 0) + g
                toast = "卖出 %s +%d 金币" % (it["name"], g)
        elif key in ("1", "2", "3", "4", "5"):
            q = int(key) - 1
            sold = [x for x in p["bag"] if x.get("quality") == q and not x.get("locked")]
            if not sold:
                toast = "没有可卖的%s装备" % gear.QUALITY_NAMES[q]
                continue
            g = sum(gear.sell_price(x) for x in sold)
            for x in sold:
                p["bag"].remove(x)
            p["gold"] = p.get("gold", 0) + g
            toast = "卖出 %d 件%s +%d 金币" % (len(sold), gear.QUALITY_NAMES[q], g)
        elif key == "a":
            sold = [x for x in p["bag"] if not x.get("locked")]
            if not sold:
                toast = "背包里没有可卖的装备"
                continue
            if not _confirm_sell_all(p, sold, "背包"):
                toast = "已取消"
                continue
            g = sum(gear.sell_price(x) for x in sold)
            for x in sold:
                p["bag"].remove(x)
            p["gold"] = p.get("gold", 0) + g
            toast = "全部卖出 %d 件 +%d 金币" % (len(sold), g)
        elif key == "d":
            toast = _bag_salvage(camp, it) if page_rows else "背包是空的"
        elif key == "v":
            toast = _bag_salvage(camp)
        elif key == "w":
            moved = gear.equip_best(p)
            if moved:
                names = "/".join(gear.SLOT_NAMES.get(s, s) for s, _n, _o in moved)
                toast = "换上 %d 件（%s），战力 %d" % (len(moved), names, pw(p))
            else:
                toast = "没有更好的装备"
        elif key == "left":
            page = max(0, page - 1)
            idx = page * page_size
        elif key == "right":
            page = min(pages - 1, page + 1)
            idx = page * page_size
        elif key in ("back", "quit"):
            p["bag_seen"] = time.time()      # 看过就算旧，下次不再标「新」
            MENU.clear_menu()
            return


# ---------------------------------------------------------------- 副本菜单
def enter_menu(p, camp):
    """篇章 -> 主线/副本 -> 具体关卡。返回 (kind, key) 或 None。"""
    while True:
        ch = menu("选择篇章", [
            ("花果山篇   Lv1-20", "hg", "当前篇章"),
            ("地府篇     Lv21-40", "df", "未开放"),
            ("天庭篇     Lv41-60", "tf", "未开放"),
        ], subtitle="当前 %s · Lv%d" % (camp.stage, p["level"]))
        if ch in (None, "back"):
            return None
        if ch != "hg":
            print(c("  该篇章尚未开放（Lv21 起）", "gray"))
            continue

        kind = menu("花果山篇", [
            ("主线副本", "main", "6 个区域 · 18 关"),
            ("隐藏副本", "inst", "龙宫旧潮 / 牛魔旧战场"),
        ])
        if kind in (None, "back"):
            continue

        if kind == "main":
            opts = []
            cl = set(p.get("cleared") or [])
            for r in Z.REGIONS:
                entry = r["stages"][0]["key"]
                total = len(r["stages"])
                done = sum(1 for st in r["stages"] if st["key"] in cl)
                mark = _t.sym("✓") if done >= total else " "
                opts.append(("%s %-4s %-10s Lv%d-%d  %d/%d" % (
                    mark, entry, r["name"], r["lv"][0], r["lv"][1], done, total),
                    r["key"], "从入口打到末阶段"))
            rk = menu("主线副本", opts, subtitle="选中后从入口开始，逐阶段推进")
            if rk in (None, "back"):
                continue
            camp.enter_region(rk)
            return ("region", rk)

        if kind == "inst":
            opts = []
            for inst in I.list_all():
                key = inst["key"]
                done = _t.sym("✓") if (key in p["instance_clears"]
                                        or p.get("instance_counts", {}).get(key)) else " "
                opts.append(("%s %-10s Lv%-2d" % (done, inst["name"], inst["level"]),
                             inst["key"],
                             "限时 %s" % _mmss(inst["time_limit"])))
            ik = menu("副本", opts, subtitle="✓ = 已通关；副本不参与 push 链")
            if ik in (None, "back"):
                continue
            camp.enter_instance(ik)
            return ("instance", ik)


# ---------------------------------------------------------------- 战斗日志
class BattleLogger:
    """事件 -> 屏幕。状态（溢出/衰减节流）集中在这里，render 保持无状态。"""

    def __init__(self, camp_ref):
        self.ref = camp_ref
        self._ov = 0
        self._decay_shown = 0

    def _now(self):
        camp = self.ref[0]
        return camp.battle.tl.now if (camp and camp.battle) else 0.0

    def _head(self):
        return L.stamp(self._now())

    def _active(self):
        camp = self.ref[0]
        return bool(camp and camp.mode != "town")

    def event(self, ev):
        camp = self.ref[0]
        if not camp or camp.mode == "town":
            return
        k = ev["kind"]
        if k in ("attack", "skill"):
            ov = ev.get("overflow") or 0
            if ov:
                self._ov += 1
                if self._ov > 1:
                    ev["_no_ov"] = True
        if k == "attack":
            self._decay_shown = 0
        if k == "decay":
            self._decay_shown += 1
            if self._decay_shown not in (1,) and self._decay_shown % 10 != 0:
                return
            print(L.render(ev))
            return
        if k in ("spawn", "cast_start", "heal", "skill", "attack", "hurt",
                 "break", "realm", "p05", "gap"):
            print(L.render(ev))

    def kill(self, mon, gold, settlements):
        if not self._active():
            return
        self._decay_shown = 0
        # 掉落逐件写清「去哪了 + 品质 + ilvl」，否则同名装备在背包里认不出来
        got = []
        for s in settlements:
            it = s["item"]
            got.append((0 if s.get("equipped") else 1, -it["quality"], it, s))
        got.sort(key=lambda x: (x[0], x[1]))
        tail = ""
        for _, _, it, s in got[:2]:
            lab = "%s %s %s ·%d" % ("换上" if s.get("equipped") else "入包",
                                    it["quality_name"], it["name"], it.get("ilvl", 0))
            col = "green" if s.get("equipped") else (
                "yellow" if it["quality"] >= 3 else "gray")
            tail += "  " + c("[" + lab + "]", col)
        if len(got) > 2:
            tail += c("  [等 %d 件]" % (len(got) - 2), "gray")
        print("%s %s %s 倒下  %s%s%s" % (
            self._head(), c("×", "yellow"), L.named(mon["name"]),
            c("+%d 经验" % mon["xp"], "green") if mon.get("xp") else "",
            c("  +%d 金" % gold, "gold") if gold else "", tail))

    def say(self, kind, **kw):
        t = self._head()
        if kind == "wave":
            camp = self.ref[0]
            if not camp or camp.mode == "town":
                return
            self._ov = 0                 # 每波重新允许提示一次溢出
            left = camp.instance_left()
            tail = "  · 剩 %s" % _mmss(left) if left is not None else ""
            print()
            print(c("  ── 第 %d/%d 波 · %d 只 ──" % (
                kw["index"], kw["total"], kw["count"]), "gray") + c(tail, "gray"))
            return

        if kind == "stage_enter":
            print("%s %s 下一关 %s %s" % (
                t, c("→", "cyan"), kw["stage"], kw["name"]))
        elif kind == "stage_clear":
            st = Z.get(kw["stage"])
            print("%s %s 通关 %s %s" % (
                t, c("─", "gray"), kw["stage"], st["name"]))
        elif kind == "chapter_clear":
            print()
            print(panel("篇章结算 · %s" % kw["chapter"], [
                "%s 全部 %d 关已通关" % (c("★", "gold"), kw["total"]),
                "已通 %d/%d 关" % (len(kw["cleared"]), kw["total"]),
                "-",
                "下一步：farm 刷装备，或 enter 挑战隐藏副本",
                "地府篇（Lv21-40）尚未开放",
            ], 58))
        elif kind == "region_enter":
            print("%s %s 进入 %s · %d 阶段" % (
                t, c("▶", "cyan"), kw["name"], kw["stages"]))
        elif kind == "death":
            if kw.get("retry"):
                where = "本区重开"
            elif kw.get("raid"):
                where = "副本失败"
            else:
                where = "副本内，进度重置" if kw.get("instance") else "重试本关"
            print("%s %s 死亡 Lv.%d  损失 -%d 金 / -%d 经验  %s" % (
                t, c("X", "red"), kw["level"], kw.get("gold", 0),
                kw.get("xp", 0), c(where, "gray")))
            if retry := kw.get("retry"):
                print(f"{t} 返回区域入口 {retry}（失败于 {kw['stage']}）")
        elif kind == "instance_reset":
            print("%s %s %s 从第一波重来" % (t, c("↺", "yellow"), kw["name"]))
        elif kind == "levelup":
            extra = c("  已到上限，后续经验折金币", "gray") if kw["level"] >= LEVEL_CAP else ""
            print("%s %s 升级 Lv.%d%s" % (t, c("★", "gold"), kw["level"], extra))
        elif kind == "level_cap":
            print("%s %s 满级 Lv.%d，%d 经验折算 +%d 金" % (
                t, c("★", "gold"), kw["level"], kw["xp"], kw["gold"]))
        elif kind == "region_stage":
            print("%s %s 下一阶段 %s %s" % (
                t, c("→", "gray"), kw["cur"], kw["name"]))
        elif kind == "region_clear":
            print("%s %s %s 通关 · %d 阶段全部完成" % (
                t, c("★", "gold"), kw["name"], kw["stages"]))
        elif kind == "instance_enter":
            print("%s %s 进入 %s（Lv%d）  限时 %s  %d 波" % (
                t, c("▶", "cyan"), kw["name"], kw["level"],
                _mmss(kw.get("limit") or 0), kw.get("waves", 0)))
        elif kind == "instance_clear":
            self._instance_panel(kw)
        elif kind == "instance_fail":
            reason = {"death": "角色阵亡，未领取通关奖励",
                      "left": "主动退出，未领取通关奖励",
                      "unqualified": "未满足通关资格，未发放奖励"}.get(kw["reason"])
            if reason is None:
                reason = "用时 %s，达到限时 %s" % (_mmss(kw["time"]), _mmss(kw["limit"]))
            print()
            print(panel("副本失败", [
                "%s %s" % (c("X", "red"), kw["name"]),
                reason,
                "进度已清空，重新 enter 再来",
            ], 52))
        elif kind == "set_gain":
            print("%s %s 获得套装 %s" % (t, c("✦", "gold"), kw["name"]))
        elif kind == "collect":
            print("%s %s 收集解锁：%s  %s" % (
                t, c("◆", "gold"), kw["name"], c(kw["reward"], "green")))
        elif kind == "bag_full":
            print("%s %s 背包已满，%s 自动卖出 +%d 金" % (
                t, c("!", "yellow"), kw["name"], kw["gold"]))
        elif kind == "paused":
            print("%s %s 连续死亡 %d 次，已暂停" % (
                t, c("!", "red"), kw["streak"]))
            if kw.get("instance"):
                print(c("    副本失败，已退出。可重新 enter 挑战，或 farm 提升装备", "gray"))
            elif self.ref[0].mode == "region_loop":
                number = kw["stage"].split("-", 1)[0]
                print(c(f"    再敲 farm {number} 重开本区，或选择其他区域", "gray"))
            else:
                print(c("    farm 1 刷装备，或再敲 push 继续", "gray"))

    def _instance_panel(self, kw):
        loot = kw.get("loot") or []
        lines = []
        head = "%s %s" % (c("★", "gold"), kw["name"])
        lines.append(head + c("   首通", "green") if kw.get("first") else head)
        ratio = (kw["time"] / kw["limit"]) if kw.get("limit") else 0
        grade = "S" if ratio and ratio < 0.3 else "A" if ratio and ratio < 0.6 \
            else "B" if ratio and ratio < 0.9 else "C"
        lines.append("用时 %s / 限时 %s   评价 %s" % (
            _mmss(kw["time"]), _mmss(kw.get("limit") or 0), c(grade, "gold")))
        lines.append("-")
        award = kw.get("raid")
        if award:
            if award["gold"]:
                lines.append(f"固定奖励：金币 +{award['gold']}、进阶材料 +{award['advance']}")
            else:
                lines.append("固定奖励未领取：金币、代币或材料已达上限")
            lines.append(f"团队本代币 +{award['raid_marks']}")
            first = award["first_clear"]
            if first == "granted":
                lines.append("首通奖励：镇守套装 4 件（已装备）")
            elif first == "duplicate":
                lines.append("首通套装重复，折算团队本代币 2 枚")
            elif first == "cap":
                lines.append("代币已满，保留首通领奖资格")
            rare = award["rare"]
            if rare == "granted":
                prefix = "保底获得" if award["forced"] else "稀有掉落"
                lines.append(f"{prefix}：熔脉劫核（art 选择穿戴）")
            elif rare == "duplicate":
                lines.append("熔脉劫核重复，折算团队本代币 3 枚")
            elif rare == "cap":
                lines.append("代币已满，劫核未转换，保底不变")
            else:
                lines.append(f"未掉落熔脉劫核 · 保底累计 {award['pity_after']}/{raid.GUARANTEE}")
        elif not loot:
            lines.append("掉落 0 件")
        else:
            lines.append("掉落 %d 件" % len(loot))
            for s in loot[:6]:
                it = s["item"]
                equipped = c(" 已穿戴", "green") if s.get("equipped") else ""
                lines.append("  " + item_line(it) + equipped)
            if len(loot) > 6:
                lines.append(c("  …… 还有 %d 件" % (len(loot) - 6), "gray"))
        if materials := kw.get("materials"):
            lines.append("-")
            lines.extend(f"{WSHOP.MATERIAL_NAMES[k]} +{n}" for k, n in materials.items())
            lines.append("龙宫五件可找 npc → 多宝道人合成法宝")
        print()
        print(panel("副本结算", lines, 58))


# ---------------------------------------------------------------- 角色创建
CLASS_INTRO = {
    "C01": "近战连段，命中攒战势，满 80 进洞明",
    "C02": "守势反击，挨打蓄力",
    "C03": "法印叠加，远程爆发",
    "C04": "猎印标记，追击收割",
}


def _limit_nick(s, limit=12):
    s = str(s).strip()
    out, width = [], 0
    for ch in s:
        cw = 2 if _t.vw(ch) > 1 else 1
        if width + cw > limit:
            break
        out.append(ch)
        width += cw
    return "".join(out)


def new_player(seed=None, nickname=""):
    p = make_player("C01", 1, nickname=nickname)
    auto_learn(p)
    p["char_id"] = os.urandom(6).hex()
    if nickname.strip():
        nick = _limit_nick(nickname)
        p["nickname"] = nick
        p["name"] = nick
    return p


def create_character():
    """创建界面：↑↓ 选职业，回车确认，输入昵称。未开放职业只能看。"""
    all_rows = list(C.CLASSES.items())
    all_rows.sort(key=lambda x: (not x[1].get("unlocked", False), x[0]))
    idx = 0

    if not sys.stdin.isatty():
        for _k, cls in all_rows:
            if cls.get("unlocked", False):
                return new_player(nickname="")
        return None

    toast = ""
    while True:
        MENU.begin()
        print(c("── 创建角色 " + "─" * max(6, min(40, cols() - 16)), "cyan"))
        print()
        for i, (k, cls) in enumerate(all_rows[:9]):
            unlocked = cls.get("unlocked", False)
            mark = _t.sym("▶") if i == idx else " "
            res = cls.get("resource_name") or ""
            if unlocked:
                line = "  %s %s  %s  %s" % (mark, k, pad(cls["name"], 6), res)
            else:
                line = "  %s %s  %s  %s  %s" % (
                    mark, k, pad(cls["name"], 6), pad(res, 4),
                    c("（未开放）", "gray"))
            print(c(line, "bold") if i == idx and unlocked else line)
        print()
        cur = all_rows[idx][1]
        print(c("  %s：%s" % (cur["name"], CLASS_INTRO.get(all_rows[idx][0], "")), "gray"))
        print(c("  资源：%s" % (cur.get("resource_name") or "—"), "gray"))
        print()
        print(c("  ↑↓ 选择职业   回车 确认   Esc/q 退出", "gray"))
        print(c("  " + toast, "red") if toast else "")
        MENU.settle()
        toast = ""

        key = MENU._read_key()
        if key in ("back", "quit"):
            MENU.clear_menu()
            return None
        if key == "up":
            idx = (idx - 1) % len(all_rows)
        elif key == "down":
            idx = (idx + 1) % len(all_rows)
        elif key == "enter":
            k, cls = all_rows[idx]
            if not cls.get("unlocked", False):
                toast = "%s 暂未开放，先玩破妄吧" % cls["name"]
                continue
            MENU.clear_menu()
            try:
                nick = input(c("  昵称（最多 12 字，回车用默认）: ", "cyan")).strip()
            except EOFError:
                nick = ""
            trimmed = _limit_nick(nick)
            if nick and trimmed != nick:
                print(c("  超过 12 字，已截断为「%s」" % trimmed, "yellow"))
            if not trimmed:
                trimmed = cls["name"]
            print()
            return new_player(nickname=trimmed)


# ---------------------------------------------------------------- 读档
PAGE = 8


def load_or_new(args):
    if args.new:
        p = create_character()
        return (p, None) if p else None

    page = 0
    dirty = True
    while True:
        saves = storage.list_saves()
        if not saves:
            print(c("  没有存档，创建角色", "gray"))
            p = create_character()
            return (p, None) if p else None

        pages = max(1, (len(saves) + PAGE - 1) // PAGE)
        page = max(0, min(page, pages - 1))
        chunk = saves[page * PAGE:(page + 1) * PAGE]
        base = page * PAGE

        if dirty:
            print()
            print(c("── 存档 " + "─" * max(6, min(40, cols() - 12)), "gray"))
            for i, s2 in enumerate(chunk):
                ni = base + i + 1
                nick = s2.get("nickname") or c("（未命名）", "gray")
                print("  %s %-10s Lv.%-3d %-4s  %s" % (
                    c("[%d]" % ni, "yellow"), clip(nick, 10), s2["level"], s2["stage"],
                    time.strftime("%m-%d %H:%M", time.localtime(s2["saved_at"]))))
            if pages > 1:
                print(c("  第 %d/%d 页" % (page + 1, pages), "gray"))
            print("  %s 新建   %s 删除编号 N   %s 全删   %s 退出" % (
                c("[n]", "yellow"), c("[d N]", "red"), c("[da]", "red"), c("[q]", "gray")))
            if pages > 1:
                print("  %s 下一页   %s 上一页" % (c("[p]", "yellow"), c("[b]", "yellow")))
            print()
            dirty = False
        try:
            raw = input(c("  选择: ", "cyan")).strip().lower()
        except EOFError:
            print()
            return None

        if raw in ("q", "quit", "exit"):
            return None
        if raw == "n":
            p = create_character()
            if p is None:
                dirty = True
                continue
            return p, None
        if raw == "p" and pages > 1:
            page += 1
            dirty = True
            continue
        if raw == "b" and pages > 1:
            page -= 1
            dirty = True
            continue

        if raw == "da":
            try:
                sure = input(c("  删除全部 %d 个存档？不可恢复 (y/N): " % len(saves),
                               "red")).strip().lower()
            except EOFError:
                sure = "n"
            if sure == "y":
                n = storage.delete_all()
                print(c("  已删除 %d 个存档" % n, "green"))
                page = 0
                dirty = True
            else:
                print(c("  已取消", "gray"))
            continue

        if raw.startswith("d"):
            body = raw[1:].strip()
            if not body.isdigit():
                print(c("  用法：d 编号，例如 d2", "red"))
                continue
            i = int(body) - 1
            if not (0 <= i < len(saves)):
                print(c("  没有这个编号（当前共 %d 个存档）" % len(saves), "red"))
                continue
            s2 = saves[i]
            nick = s2.get("nickname") or "未命名"
            try:
                sure = input(c("  删除「%s」Lv.%d %s？不可恢复 (y/N): " % (
                    nick, s2["level"], s2["stage"]), "red")).strip().lower()
            except EOFError:
                sure = "n"
            if sure == "y":
                storage.delete(s2["char_id"])
                print(c("  已删除「%s」" % nick, "green"))
                dirty = True
            else:
                print(c("  已取消", "gray"))
            continue

        if raw.isdigit():
            i = int(raw) - 1
            if not (0 <= i < len(saves)):
                print(c("  没有这个编号（当前共 %d 个存档）" % len(saves), "red"))
                continue
            s2 = saves[i]
            try:
                data = storage.load(s2["char_id"])
            except storage.SaveError as e:
                print(c("  %s" % e, "red"))
                print(c("  这个档先跳过，可以 d %d 删除" % (i + 1), "gray"))
                continue
            p = new_player()
            storage.apply(p, data)
            if not p.get("loadout") and not p.get("loadout_locked"):
                auto_learn(p)          # 老档迁移：按已学主动重建装配
            recalc(p)
            p["hp"] = p["max_hp"]
            return p, data

        print(c("  输入编号 / n 新建 / d 编号 删除 / da 全删 / q 退出", "red"))


# ---------------------------------------------------------------- 装备命令
SLOT_ALIAS = {}
for _s, _n in gear.SLOT_NAMES.items():
    SLOT_ALIAS[_s] = _s
    SLOT_ALIAS[_n] = _s
for _s in gear.SLOT_ORDER:
    if _s not in SLOT_ALIAS:
        SLOT_ALIAS[_s] = _s
SLOT_ALIAS["戒指"] = "ring1"


def resolve_slot(text):
    return SLOT_ALIAS.get(text) or SLOT_ALIAS.get(text.lower())


def do_strengthen(p, arg):
    slot = resolve_slot(arg)
    if not slot:
        print(c("  用法：strengthen 武器 / 头盔 / 护甲 / 戒指1 …", "red"))
        return False
    it = p["equipped"].get(slot)
    if not it:
        print(c("  %s 槽是空的" % gear.SLOT_NAMES.get(slot, slot), "red"))
        return False
    if it.get("plus", 0) >= gear.STRENGTHEN_MAX:
        print(c("  %s 已经 +%d，到顶了" % (it["name"], gear.STRENGTHEN_MAX), "gold"))
        return False
    cost = gear.strengthen_cost(it)
    if not _workshop_confirm(p, "强化装备", [
            it["name"], "强化 +%d → +%d（不碎不降）" % (it.get("plus", 0), it.get("plus", 0) + 1),
    ], (cost, {})):
        return False
    gear.strengthen(p, it)
    recalc(p)
    print(c("  %s +%d  战力 %d" % (it["name"], it["plus"], pw(p)), "green"))
    return True


def do_advance(p, arg):
    slot = resolve_slot(arg)
    if not slot:
        print(c("  用法：advance 武器 / 头盔 / 护甲 / 戒指1 …", "red"))
        return False
    it = p["equipped"].get(slot)
    if not it:
        print(c("  %s 槽是空的" % gear.SLOT_NAMES.get(slot, slot), "red"))
        return False
    if it["quality"] >= 4:
        print(c("  传说品质已到顶，不能再进阶", "gold"))
        return False
    cost = gear.advance_cost(it)
    if not _workshop_confirm(p, "升阶装备", [
            it["name"],
            "%s → %s  ilvl %d → %d" % (
                gear.QUALITY_NAMES[it["quality"]], gear.QUALITY_NAMES[it["quality"] + 1],
                it["ilvl"], it["ilvl"] + 4),
            "保留强化和原有词条",
    ], (cost, {gear.MAT_ADVANCE: gear.ADVANCE_MATERIALS})):
        return False
    new = gear.advance(p, it)
    if not new:
        print(c("  进阶失败", "red"))
        return False
    p["equipped"][slot] = new
    recalc(p)
    print(c("  %s → %s  ilvl %d  战力 %d" % (
        it["name"], gear.QUALITY_NAMES[new["quality"]], new["ilvl"], pw(p)), "green"))
    return True


# ---------------------------------------------------------------- 城镇 NPC
def _workshop_confirm(p, title, details, cost, *, ready=True):
    print(panel(title, [*details, "-", *_cost_lines(p, cost)], 58))
    if not ready or not WSHOP.can_pay(p, cost):
        print(c("  条件未满足；未扣除任何资源", "red"))
        return False
    if not confirm("确认扣除所列费用与耗材？"):
        print(c("  已取消", "gray"))
        return False
    return True


def _craft_seal(camp):
    p = camp.p
    pieces = WSHOP.dragon_inputs(p)
    lines = ["传说定潮玄印 Lv1；随机五行相性和成长 1.0–1.8",
             "同名法宝分别保留，不会覆盖旧件"]
    for key, name, _ in A.DRAGON_PIECES:
        stack = pieces.get(key)
        lines.append(f"{name}：消耗评分 {gear.score(stack[0]):g} 的原件" if stack
                     else f"{name}：缺少原件")
    lines.append("原件来自龙宫旧潮；仅消耗背包未锁、未强化原件")
    if not _workshop_confirm(p, "合成法宝", lines, WSHOP.SEAL_COST,
                             ready=len(pieces) == len(A.DRAGON_PIECES)):
        return
    growth = WSHOP.craft_seal(p, camp.rng)
    if growth:
        camp.check_collect()
        camp.save_now()
        print(c("  合成定潮玄印：", "gold") + _affinity_text(growth))


def _upgrade_artifact(camp, index):
    p = camp.p
    quote = WSHOP.artifact_upgrade_quote(p, index)
    if not quote:
        print("  该法宝不可培养或已到等级上限")
        return
    next_growth, cost = quote
    level = next_growth["level"]
    name = A.artifact(p["artifacts"][index]["key"])["name"]
    if not _workshop_confirm(p, "升级法宝", [
            f"[{index}] {name}  Lv{level - 1} → Lv{level}",
            "升级后：" + _affinity_text(next_growth),
    ], cost):
        return
    if WSHOP.upgrade_artifact(p, index):
        camp.save_now()
        print(c("  已升级 " + _artifact_label(index, p["artifacts"][index]), "green"))


def _artifact_workshop(camp):
    while (action := menu("多宝道人 · 法宝", [
            ("合成法宝", "craft", "定潮玄印"),
            ("升级法宝", "upgrade", "提升等级和相性属性"),
    ])) not in (None, "back"):
        if action == "craft":
            _craft_seal(camp)
        elif camp.p["artifacts"]:
            index = menu("升级法宝", [(_artifact_label(i, item), i, "")
                                      for i, item in enumerate(camp.p["artifacts"])])
            if index not in (None, "back"):
                _upgrade_artifact(camp, index)
        else:
            print("  尚无法宝；先合成定潮玄印")


def _craft_dragon_gear(camp):
    p = camp.p
    pieces = WSHOP.dragon_inputs(p)
    key = menu("合成装备", [
        (f"龙纹·{name}", key, f"史诗原件 {len(pieces.get(key, ()))}/2")
        for key, name, _ in A.DRAGON_PIECES
    ])
    if key in (None, "back"):
        return
    name = next(name for k, name, _ in A.DRAGON_PIECES if k == key)
    stack = pieces.get(key, ())
    if not _workshop_confirm(p, "合成装备", [
            f"消耗 {name} ×2 → 传说 龙纹·{name}",
            *[f"消耗原件：{it['name']}（评分 {gear.score(it):g}）" for it in stack[:2]],
            "仅消耗背包未锁、未强化原件；新装备重新抽词条",
    ], WSHOP.GEAR_COST, ready=len(stack) >= 2):
        return
    if result := WSHOP.craft_dragon_gear(p, key, camp.rng):
        result["got"] = time.time()
        camp.save_now()
        print(c("  合成 %s（传说），已放入背包" % result["name"], "green"))


def _furnace_equipment(camp):
    p = camp.p
    while (action := menu("乾坤炉 · 装备", [
            ("强化", "strengthen", "已穿装备 +1，不碎不降"),
            ("升阶", "advance", "已穿装备提升品质，保留词条"),
            ("合成装备", "craft", "两件同款龙宫史诗炼为传说"),
    ])) not in (None, "back"):
        if action == "craft":
            _craft_dragon_gear(camp)
            continue
        options = [(gear.SLOT_NAMES[s], s, clip(p["equipped"][s]["name"], cols() // 2))
                   for s in gear.SLOT_ORDER if p["equipped"].get(s)]
        if not options:
            print("  没有穿戴装备")
            continue
        slot = menu("选择要强化的装备" if action == "strengthen" else "选择要升阶的装备", options)
        if slot in (None, "back"):
            continue
        apply = do_strengthen if action == "strengthen" else do_advance
        if apply(p, slot):
            camp.save_now()


def _furnace_menu(camp):
    while (kind := menu("太上乾坤炉", [("装备", "gear", "强化、升阶、合成"),
                                       ("材料", "material", "低阶材料合为高阶")])) not in (None, "back"):
        if kind == "gear":
            _furnace_equipment(camp)
            continue
        recipe = menu("乾坤炉 · 材料", [
            ("合成海眼定纹", A.TIDE_CORE, "以法宝灵尘炼成高阶材料"),
        ])
        if recipe == A.TIDE_CORE and _workshop_confirm(camp.p, "合成材料", [
                "产出 海眼定纹 ×1（法宝 Lv10 起的升级材料）",
        ], WSHOP.CORE_COST) and WSHOP.refine_tide_core(camp.p):
            camp.save_now()
            print(c("  已合成 海眼定纹 ×1", "green"))


def npc_menu(camp):
    while (who := menu("NPC 列表", [("多宝道人", "artifact", "法宝合成和升级"),
                                     ("太上乾坤炉", "furnace", "装备和材料")])) not in (None, "back"):
        if who == "artifact":
            _artifact_workshop(camp)
        else:
            _furnace_menu(camp)


# ---------------------------------------------------------------- 主流程
class Hud:
    """战斗中的固定底栏：最下两行常驻显示 HP / 战势 / 波次 / 首领。

    做法：进战斗先清屏、写一行标题，再把 ANSI 滚动区设为「标题以下 ~ rows-2」，
    日志在这块区域里滚，底栏两行不参与滚动，所以不用整屏重绘。

    为什么一定要清屏：滚动区只能约束「之后」的输出，没法把已经在最后几行的旧
    日志挪走；如果直接接管底栏，下一条日志就会盖在上一条身上留下半截残字。
    清屏后光标停在一个已知的空行，覆盖问题从根上没有了。

    自保：不是真终端 / 屏幕太小 / 设了 ZDZM_NO_HUD → 完全不启用，退化成纯日志；
    结束一律复位滚动区并抹掉底栏，绝不让 ANSI 状态泄漏到提示符。
    """

    def __init__(self, camp):
        self.camp = camp
        self.on = False
        self.rows = 0
        self.cols = 0
        self._last = 0.0

    # ------------------------------------------------------------ 生命周期
    def start(self, title=""):
        try:
            if os.environ.get("ZDZM_NO_HUD"):
                return False
            if not sys.stdout.isatty():
                return False
            w, h = _t.size()
            if h < 12 or w < 44:
                return False
            self.cols, self.rows = w, h
            _t.clear_screen()
            top = 2
            if title:
                print(_t.clip(c("  " + title, "cyan"), w - 1))
                print()
                top = 4
            s = sys.stdout
            s.write("\033[1;%dr" % (h - 2))                    # 日志区 = 1..rows-2
            s.write("\033[%d;1H" % top)
            s.flush()
            self.on = True
            self._paint()
            return True
        except Exception:
            self.on = False
            return False

    def tick(self):
        if not self.on:
            return
        now = time.time()
        if now - self._last < 0.15:
            return
        self._last = now
        self._paint()

    def stop(self):
        if not self.on:
            return
        self.on = False
        try:
            s = sys.stdout
            s.write("\0337")                                   # 记住日志光标
            s.write("\033[r")                                  # 取消滚动区
            s.write("\033[%d;1H\033[K" % (self.rows - 1))
            s.write("\033[%d;1H\033[K" % self.rows)
            s.write("\0338")
            s.flush()
        except Exception:
            pass

    def _paint(self):
        try:
            s = sys.stdout
            s.write("\0337")                                   # 存光标
            for i, ln in enumerate(self._text()):
                s.write("\033[%d;1H\033[K%s" % (self.rows - 1 + i, ln))
            s.write("\0338")                                   # 复光标
            s.flush()
        except Exception:
            pass

    def _text(self):
        p = self.camp.p
        hp = max(0, p.get("hp", 0))
        mhp = max(1, p.get("max_hp", 1))
        res = max(0, p.get("resource", 0))
        rmax = max(1, p.get("resource_max", 0) or 1)
        realm = c(" ▸洞明", "gold") if p.get("realm") else ""

        top = "%s Lv.%d  " % (short_name(p, 8), p["level"])
        top += "%s %s %d/%d  " % (c("生命", "gray"),
                                  bar(hp, mhp, 10,
                                      "red" if hp / mhp < 0.3 else "green"), hp, mhp)
        top += "%s %s %d/%d%s" % (c("势", "gray"), bar(res, rmax, 8, "blue"), res, rmax, realm)

        bot = self._bot(p)
        return [_t.clip(top, self.cols - 1), _t.clip(bot, self.cols - 1)]

    def _bot(self, p):
        camp = self.camp
        st = Z.get(camp.stage)
        where = "%s %s" % (camp.stage, st["name"])
        if camp.mode == "town":
            return c("%s  ·  敲 enter 进副本   ·  金 %d" % (where, p.get("gold", 0)), "gray")

        total = len(camp.waves) if camp.mode == "instance" else len(st["waves"])
        wave = camp.wave + 1
        parts = [c("第 %d/%d 波" % (min(wave, max(1, total)), max(1, total)), "gray")]
        mon = getattr(camp.battle, "monster", None) if camp.battle else None
        if mon and mon.get("alive", True) and mon.get("hp", 0) > 0:
            mh, mmh = mon["hp"], max(1, mon.get("max_hp", 1))
            label = "首领" if mon.get("tier") == "BOSS" else c("目标", "gray")
            parts.append(c("%s %s %d/%d" % (label, L.named(mon["name"], 6), mh, mmh), "yellow"))
            if mon.get("broken_until", 0) > camp.battle.tl.now - 0.5:
                parts.append(c("已破韧", "gold"))
        left = camp.instance_left()
        if left is not None:
            parts.append(c("剩 %s" % _mmss(left), "red" if left < 30 else "gray"))
        parts.append(c("金 %d" % p.get("gold", 0), "gold"))
        return "  ·  ".join([c(where, "cyan")] + parts)


def run_realtime(camp, speed=1.0, stop=None, tick=0.02, title=""):
    """按真实时间推进游戏，speed 为倍速。战斗期间底部挂常驻状态栏。"""
    hud = Hud(camp)
    hud.start(title)
    last = time.time()
    try:
        while True:
            if stop and stop():
                return
            now = time.time()
            dt = min((now - last) * speed, 0.25)
            last = now
            if dt > 0:
                camp.run(camp.t + dt)
            hud.tick()
            time.sleep(tick)
    finally:
        hud.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", action="store_true")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--speed", type=float, default=1.0)
    args = ap.parse_args()
    if args.speed <= 0:
        args.speed = 1.0

    _t.set_color(storage.load_theme() == "color" and not args.no_color)
    try:
        if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    loaded = load_or_new(args)
    if loaded is None:
        print(c("  再见", "gray"))
        return
    p, data = loaded
    stage = (data or {}).get("stage", Z.first_key())
    mode = (data or {}).get("mode", "push")

    ref = [None]
    logger = BattleLogger(ref)
    try:
        camp = Campaign(p, Rng(getattr(args, "seed", None)),
                        mode=mode, stage=stage, log_kill=logger.kill,
                        say=logger.say, on_event=logger.event)
    except Exception as e:
        print(c("  存档无法载入（%s），已按城镇重开" % e, "red"))
        camp = Campaign(p, Rng(None), mode="town", stage=Z.first_key(),
                        log_kill=logger.kill, say=logger.say, on_event=logger.event)
    if data:
        camp.cleared = list(dict.fromkeys((data.get("cleared") or [])
                                          + (p.get("cleared") or [])))
        camp.deaths = data.get("deaths", 0)
    ref[0] = camp

    print()
    print(c("═══ 造梦终端 v%s ═══" % VERSION, "bold"))
    print("  %s Lv.%d   %s %s  %s" % (
        short_name(p), p["level"], camp.stage, Z.get(camp.stage)["name"], mode_cn(camp)))
    print(c("  敲 help 看命令   ·   存档 %s（自动保存已开启）" % SAVE_HINT, "gray"))
    print()

    while True:
        try:
            raw = input(c(prompt_str(p, camp), "green")).strip()
        except KeyboardInterrupt:
            print()
            print(c("  （Ctrl+C 已忽略；停止战斗请在其运行中按，退出请输入 quit）", "gray"))
            continue
        except EOFError:
            print()
            break
        if not raw:
            continue
        parts = raw.split()
        cmd = parts[0].lower()
        arg = parts[1:]

        if cmd in ("quit", "exit", "q"):
            break

        if cmd in ("help", "h", "?"):
            print(panel("命令", help_lines(), 62))
            continue

        if cmd == "setting":
            current = "色彩模式" if _t.COLOR else "朴素模式"
            picked = menu("显示设置", [
                ("朴素模式", "plain", "所有文字使用终端默认色"),
                ("色彩模式", "color", "装备品质和日志按当前方案着色"),
            ], subtitle="当前：" + current)
            if picked not in ("plain", "color"):
                continue
            try:
                storage.save_theme(picked)
            except OSError as e:
                print(c("  设置未保存（%s）" % e, "red"))
                continue
            active = _t.set_color(picked == "color" and not args.no_color)
            if picked == "color" and not active:
                print("  已保存色彩模式；本次仍以朴素模式显示。")
            else:
                print("  已切换为%s。" % ("色彩模式" if active else "朴素模式"))
            continue

        if cmd in ("clear", "cls"):
            _t.clear_screen()
            continue

        if cmd in ("enter", "inst"):
            got = enter_menu(p, camp)
            if not got:
                continue
            kind, key = got
            if kind == "region":
                r = Z.REGIONS_BY_KEY[key]
                title = "进入 %s · %d 阶段" % (r["name"], len(r["stages"]))
                print(c("  " + title, "gray"))
            else:
                inst = I.get(key)
                title = "进入 %s · 限时 %s" % (inst["name"], _mmss(inst["time_limit"]))
                print(c("  " + title, "gray"))
            print(c("  战斗中按 Ctrl+C 停止", "gray"))
            try:
                run_realtime(camp, args.speed,
                             stop=lambda: camp.mode not in ("instance", "region")
                             or camp.paused, title=title)
            except KeyboardInterrupt:
                print()
                if camp.mode == "instance" and camp.instance == I.OX_RAID:
                    camp.on_instance_fail("left")
            print(c("  离开 · %s %s" % (camp.stage, mode_cn(camp)), "gray"))
            continue

        if cmd in ("skills", "sk"):
            skill_menu(p)
            camp.save_now()
            continue

        if cmd == "learn":
            if not arg:
                print(c("  用法：learn <技能> [等级]   例 learn A06 3", "red"))
                continue
            if arg[0].lower() in ("all", "全部"):
                got = []
                for k in list(SKILLS):
                    if can_learn_active(p, k) and _learn(p, k, True):
                        got.append(SKILLS[k]["name"])
                for k in list(PASSIVES):
                    if can_learn_passive(p, k) and _learn(p, k, False):
                        got.append(PASSIVES[k]["name"])
                if got:
                    print(c("  学会 %d 个：%s；剩余点数 %d" % (
                        len(got), "、".join(got), p["skill_points"]), "green"))
                else:
                    print(c("  没有可学的技能，剩余点数 %d" % p["skill_points"], "gray"))
                continue
            if arg[0].lower() in ("auto", "推荐", "一键"):
                auto_spend(p)
                print(c("  已按推荐方案分配，剩余点数 %d" % p["skill_points"], "green"))
                continue
            key = arg[0].upper()
            if not key.startswith("C01_"):
                key = "C01_" + (key if key[0] in "AP" else "A" + key)
            tgt = int(arg[1]) if len(arg) > 1 and arg[1].isdigit() else 5
            if key in p["skills"] or key in p["passives"]:
                n = upgrade_skill(p, key, tgt)
                lv = p["skills"].get(key) or p["passives"].get(key)
                if n:
                    print(c("  %s 升了 %d 级 → %d 级，剩余点数 %d" % (
                        key[-3:], n, lv, p["skill_points"]), "green"))
                else:
                    print(c("  无法升级（点数不足或已满级）", "red"))
            elif key in SKILLS or key in PASSIVES:
                active = key in SKILLS
                name = (SKILLS.get(key) or PASSIVES.get(key))["name"]
                can = can_learn_active(p, key) if active else can_learn_passive(p, key)
                if not can:
                    print(c("  %s" % _req_text(p, key), "red"))
                    continue
                if p["skill_points"] <= 0:
                    print(c("  技能点不足（需要 1 点）", "red"))
                    continue
                _learn(p, key, active)
                if tgt > 1:
                    upgrade_skill(p, key, tgt - 1)
                lv = p["skills"].get(key) or p["passives"].get(key)
                print(c("  学会 %s，现在 %d 级，剩余点数 %d" % (
                    name, lv, p["skill_points"]), "green"))
                if lv < tgt:
                    print(c("  只到 %d 级：点数不足或已到上限" % lv, "gray"))
            else:
                print(c("  没有这个技能", "red"))
            continue

        if cmd in ("loadout", "lo"):
            if not arg:
                loadout_menu(p)
                camp.save_now()
                continue
            keys = []
            for a in arg:
                k = a.upper()
                if not k.startswith("C01_"):
                    k = "C01_" + (k if k[0] in "AP" else "A" + k)
                keys.append(k)
            got = set_loadout(p, keys)
            ignored = [k for k in keys if k not in got]
            print(c("  装配：%s" % " ".join(k[-3:] for k in got), "green"))
            if ignored:
                why = []
                for k in ignored:
                    if k in SKILLS or k in PASSIVES:
                        why.append("%s（未学）" % k[-3:])
                    else:
                        why.append("%s（不存在）" % k[-3:])
                print(c("  忽略：%s" % " ".join(why), "gray"))
            camp.save_now()
            continue

        if cmd in ("collect", "c"):
            rows2 = COL.summary(p)
            lines = []
            for cc, v, need, done in rows2:
                mark = c("◆", "gold") if done else c("·", "gray")
                lines.append("%s %s %3d/%-3d  %s" % (
                    mark, pad(cc["name"], 8), v, need, c(cc["desc"], "gray")))
            lines.append("-")
            lines.append("已解锁 %d/%d   称号 %d 个（titles 查看）" % (
                sum(1 for x in rows2 if x[3]), len(rows2),
                len(p.get("titles") or [])))
            print(panel("收集 · 花果山", lines, 62))
            continue

        if cmd == "npc":
            npc_menu(camp)
            continue

        if cmd in ("artifact", "art"):
            if arg and arg[0].isdigit():
                owned = p["artifacts"]
                i = int(arg[0])
                if 0 <= i < len(owned):
                    _equip_artifact(camp, i)
                    print(c("  已切换到 " + _artifact_label(i, owned[i]), "green"))
                else:
                    print(c("  没有这个法宝编号", "red"))
            else:
                artifact_menu(camp)
            continue

        if cmd in ("titles", "title"):
            print(show_titles(p))
            continue

        if cmd in ("status", "s"):
            print(show_status(p, camp, args.speed))
            continue

        if cmd in ("gear", "g"):
            gear_menu(camp)
            continue

        if cmd in ("common", "cp", "gp"):
            common_menu(p)
            camp.save_now()
            continue

        if cmd in ("bag", "b"):
            bag_menu(camp)
            camp.save_now()
            continue

        if cmd in ("push", "run"):
            camp.mode = "push"
            camp.resume()
            print(c("  自动推图 · %s 起（到 6-4 停下）" % camp.stage, "gray"))
            print(c("  Ctrl+C 停止", "gray"))
            try:
                run_realtime(camp, args.speed,
                             stop=lambda: camp.paused or camp.mode == "town",
                             title="自动推图 · %s 起" % camp.stage)
            except KeyboardInterrupt:
                print()
            print(c("  停止 · %s %s" % (camp.stage, mode_cn(camp)), "gray"))
            continue

        if cmd == "farm":
            if len(arg) != 1:
                print(c("  用法：farm <区域编号>  例 farm 1（整区）", "red"))
                print(c("  区域编号：" + " / ".join(Z.REGION_KEYS_BY_NUMBER), "gray"))
                continue
            key = arg[0]
            if key in Z.STAGES:
                region = Z.region_of(key)
            else:
                region = Z.REGION_KEYS_BY_NUMBER.get(key.removesuffix("-*"), key.upper())
            if region not in Z.REGIONS_BY_KEY:
                print(c(clip(f"  无法识别区域或关卡：{key}", cols() - 2), "red"))
                continue
            camp.farm_region(region)
            start, end = camp.region_stages[0], camp.region_stages[-1]
            title = f"循环刷 {Z.REGIONS_BY_KEY[region]['name']}（{start} → {end}）"
            print(c("  " + title, "gray"))
            print(c("  Ctrl+C 停止", "gray"))
            try:
                run_realtime(camp, args.speed,
                             stop=lambda: camp.paused or camp.mode == "town",
                             title=title)
            except KeyboardInterrupt:
                print()
            print(c("  停止 · %s %s" % (camp.stage, mode_cn(camp)), "gray"))
            continue

        if cmd == "equip":
            if not arg or not arg[0].isdigit():
                print(c("  用法：equip <背包编号>（与 bag 面板 0 起一致）", "red"))
                continue
            i = int(arg[0])
            bag = gear.sorted_bag(p)
            if not (0 <= i < len(bag)):
                print(c("  没有这个编号（0-%d）" % (len(bag) - 1), "red"))
                continue
            it = bag[i]
            slot, g = gear.best_slot(p, it)
            if slot is None:
                print(c("  " + (_item_requirement(it) or "这个部位没有对应槽位"), "red"))
                continue
            if g < -gear.POWER_EPSILON and not confirm("%s 会让战力 %+.2f，仍要换？" % (
                    it["name"], g)):
                print(c("  已取消", "gray"))
                continue
            p["bag"].remove(it)
            old = gear.equip(p, it, slot)
            if old:
                p["bag"].append(old)
            print(c("  穿上 %s，战力 %d" % (gear.equip_line(it), pw(p)), "green"))
            camp.save_now()
            continue

        if cmd == "sell":
            if not arg:
                print(c("  用法：sell <编号> | sell q<0-4> | sell all", "red"))
                print(c("        q0普通 q1精良 q2稀有 q3史诗 q4传说", "gray"))
                continue

            if arg[0].startswith("q") and arg[0][1:].isdigit():
                q = int(arg[0][1:])
                if q > 4:
                    print(c("  品质只有 0-4", "red"))
                    continue
                sold = [x for x in p["bag"] if x.get("quality") == q
                        and not x.get("locked")]
                locked = [x for x in p["bag"] if x.get("quality") == q and x.get("locked")]
                if not sold:
                    print(c("  没有可卖的%s装备" % gear.QUALITY_NAMES[q], "gray"))
                    continue
                if q >= 3 and not _confirm_sell_all(p, sold, gear.QUALITY_NAMES[q]):
                    print(c("  已取消", "gray"))
                    continue
                g = sum(gear.sell_price(x) for x in sold)
                for x in sold:
                    p["bag"].remove(x)
                p["gold"] = p.get("gold", 0) + g
                msg = "  卖了 %d 件%s，+%d 金币" % (len(sold), gear.QUALITY_NAMES[q], g)
                if locked:
                    msg += c("（%d 件锁定跳过）" % len(locked), "gray")
                print(c(msg, "green"))
                camp.save_now()
                continue

            if arg[0] == "all":
                sold = [x for x in p["bag"] if not x.get("locked")]
                locked = [x for x in p["bag"] if x.get("locked")]
                if not sold:
                    print(c("  背包里没有可卖的装备", "gray"))
                    continue
                if not _confirm_sell_all(p, sold, "背包"):
                    print(c("  已取消", "gray"))
                    continue
                g = sum(gear.sell_price(x) for x in sold)
                for x in sold:
                    p["bag"].remove(x)
                p["gold"] = p.get("gold", 0) + g
                msg = "  卖了 %d 件，+%d 金币" % (len(sold), g)
                if locked:
                    msg += c("（%d 件锁定跳过）" % len(locked), "gray")
                print(c(msg, "green"))
                camp.save_now()
                continue

            if arg[0].isdigit():
                idx2 = int(arg[0])
                bag = gear.sorted_bag(p)
                if 0 <= idx2 < len(bag):
                    it = bag[idx2]
                    if it.get("locked"):
                        print(c("  该装备已锁定，先 unlock %d" % idx2, "red"))
                        continue
                    if it["quality"] >= 3 and not confirm(
                            "卖出%s %s（+%d 金）？" % (
                                gear.QUALITY_NAMES[it["quality"]], it["name"],
                                gear.sell_price(it))):
                        print(c("  已取消", "gray"))
                        continue
                    p["bag"].remove(it)
                    g = gear.sell_price(it)
                    p["gold"] = p.get("gold", 0) + g
                    print(c("  卖了 %s，+%d 金币" % (it["name"], g), "green"))
                    camp.save_now()
                    continue
            print(c("  编号不对（用 bag 面板的 0 起编号）", "red"))
            continue

        if cmd in ("lock", "unlock"):
            if not arg or not arg[0].isdigit():
                print(c("  用法：lock <编号> / unlock <编号>", "red"))
                continue
            idx2 = int(arg[0])
            bag = gear.sorted_bag(p)
            if 0 <= idx2 < len(bag):
                it = bag[idx2]
                it["locked"] = (cmd == "lock")
                print(c("  %s %s" % ("已锁定" if cmd == "lock" else "已解锁",
                                     it["name"]), "green"))
                camp.save_now()
            else:
                print(c("  没有这个编号（0-%d）" % (len(bag) - 1), "red"))
            continue

        if cmd in ("strengthen", "str"):
            if do_strengthen(p, arg[0] if arg else ""):
                camp.save_now()
            continue

        if cmd in ("advance", "adv"):
            if do_advance(p, arg[0] if arg else ""):
                camp.save_now()
            continue

        if cmd == "wearbest":
            moved = gear.equip_best(p)
            camp.save_now()
            if not moved:
                print(c("  没有更好的装备了", "gray"))
                continue
            for slot, new_it, old_it in moved:
                print(c("  %s → %s%s" % (
                    gear.SLOT_NAMES.get(slot, slot), new_it["name"],
                    "（换下 %s）" % old_it["name"] if old_it else ""), "green"))
            print(c("  共换 %d 件，战力 %d" % (len(moved), pw(p)), "green"))
            continue

        if cmd == "save":
            try:
                path = storage.save(p, camp)
                print(c("  已保存 %s → %s" % (
                    time.strftime("%H:%M:%S"), path), "gray"))
            except Exception as e:
                print(c("  保存失败：%s" % e, "red"))
            continue

        print(c("  没有这个命令，敲 help", "red"))

    try:
        path = storage.save(p, camp)
        print(c("  存档 → %s" % path, "gray"))
    except Exception as e:
        print(c("  存档失败：%s" % e, "red"))
    print(c("  再见", "gray"))


if __name__ == "__main__":
    main()
