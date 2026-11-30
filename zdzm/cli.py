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
from zdzm.core.state import make_player, recalc
from zdzm.core.campaign import Campaign, LEVEL_CAP
from zdzm.core.progress import (
    auto_learn, upgrade_skill, set_loadout, can_learn_active, can_learn_passive,
    auto_spend, downgrade, downgrade_reason,
)
from zdzm.core import gear, storage
from zdzm.data import classes as C
from zdzm.data import zones as Z
from zdzm.data import instances as I
from zdzm.core import collect as COL
import zdzm.ui.menu as MENU
from zdzm.ui.menu import menu, confirm
import zdzm.ui.log as L
from zdzm.data import common_passives as CP
from zdzm.data.skills import SKILLS, PASSIVES
from zdzm.data import artifacts as A

from zdzm.ui import term as _t

VERSION = "0.4.0"
SAVE_HINT = os.path.join("~", ".zdzm")

CL = _t._CMAP
COLOR = _t.COLOR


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


MODE_CN = {
    "push": "推图", "farm": "循环刷", "stage_loop": "单关循环",
    "region": "副本中", "region_loop": "副本循环",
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
    lines.append("战力 %-5d 金币 %-7d 技能点 %d" % (pw(p), p.get("gold", 0), p["skill_points"]))
    lines.append("-")
    art = A.artifact(p.get("artifact"))
    if art:
        lines.append("法宝 %s  %s" % (art["name"], c(_effect_text(art), "gray")))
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
    unit = {"atk": "攻", "def": "防", "hp": "血", "crit": "暴击"}.get(it["main"], it["main"])
    plus = "+%d " % it["plus"] if it.get("plus") else ""
    return "%s%s %s %s%d ·%d" % (
        plus, it["name"], gear.QUALITY_NAMES[it["quality"]],
        unit, round(it["value"] * (1 + it.get("plus", 0) * 0.04)), it.get("ilvl", 0))


def show_gear(p):
    lines = []
    for s in gear.SLOT_ORDER:
        it = p["equipped"].get(s)
        lines.append("%s %s" % (pad(gear.SLOT_NAMES[s], 6),
                                item_line(it) if it else c("（空）", "gray")))
    lines.append("-")
    lines.append("战力 %d" % pw(p))
    counts = {}
    for it in p["equipped"].values():
        if it and it.get("set_key"):
            counts[it["set_key"]] = counts.get(it["set_key"], 0) + 1
    lines.append("## 套装")
    if not counts:
        lines.append(c("（未激活）", "gray"))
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
            lines.append("%s %d/%d   %s" % (sd["name"], n, len(sd["pieces"]),
                                            "  ".join(parts)))
    lines.append("## 材料 / 强化")
    mat = p.get("materials", {}).get(gear.MAT_ADVANCE, 0)
    lines.append("进阶材料 %d 个（每次进阶 %d 个）" % (mat, gear.ADVANCE_MATERIALS))
    lines.append(c("strengthen <部位>  强化 +1（不碎不降）", "gray"))
    lines.append(c("advance <部位>     进阶：品质+1 / ilvl+4", "gray"))
    return panel("装备", lines, 58)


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
        elif g > 0.01:
            mark = c(_t.sym("↑"), "green")
        else:
            mark = c(_t.sym("↓"), "gray")
        lines.append("[%2d] %s %s %s" % (
            i, mark, pad(clip(item_line(it), 30), 30),
            c("评分%3d %s" % (int(gear.score(it)), "+%d" % int(g) if g > 0.01 else ""),
              "green" if g > 0.01 else "gray")))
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


def show_artifact(p):
    owned = p.get("artifacts_owned") or []
    if not owned:
        return panel("法宝", [c("还没有法宝。首通龙宫旧潮可获得定潮玄印", "gray")])
    cur = p.get("artifact")
    lines = []
    for i, k in enumerate(owned):
        a = A.artifact(k)
        mark = c("●", "green") if k == cur else c("○", "gray")
        lines.append("[%d] %s %s" % (i, mark, c(a["name"], "bold" if k == cur else None)))
        lines.append("    %s" % c(_effect_text(a), "green"))
        lines.append("    %s" % c(a.get("desc", ""), "gray"))
    lines.append("-")
    lines.append(c("artifact <编号> 切换；同一时间只生效 1 件", "gray"))
    return panel("法宝", lines, 58)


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
        ("gear / g", "装备、套装、材料与强化入口"),
        ("bag / b", "背包（编号 0 起，与 equip 一致）"),
        ("skills / sk", "技能加点（回车 +1 级，d 降级）"),
        ("loadout", "技能装配（5 个主动槽）"),
        ("collect / c", "9 项收集进度"),
        ("artifact / art", "法宝列表、效果与切换"),
        ("titles", "已获得称号"),
    ]),
    ("战斗", [
        ("push", "自动推图；到 6-4 篇章末停下结算"),
        ("farm 1-2", "循环刷单关"),
        ("farm 1-*", "循环刷整个区域（或写 MOUNTAIN）"),
        ("enter", "选副本进入（主线 / 隐藏副本）"),
    ]),
    ("成长", [
        ("learn A06 [等级]", "学单个技能，可连续升到目标等级"),
        ("learn all|auto", "全学 / 一键推荐"),
        ("common", "通用被动，金币升级"),
    ]),
    ("物品", [
        ("equip N", "穿上第 N 件（与背包编号一致）"),
        ("sell N|q0-q4|all", "卖单件 / 按品质 / 全卖（会确认）"),
        ("lock N | unlock N", "锁定 / 解锁"),
        ("wearbest", "一键换上更好的"),
        ("strengthen 武器", "强化 +1（不碎不降，有预览）"),
        ("advance 武器", "进阶：品质 +1、ilvl +4"),
    ]),
    ("系统", [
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


GLOSSARY = {
    "倍率": "伤害 = 攻击力 × 倍率",
    "生势": "命中攒战势，满 80 进洞明",
    "耗势": "释放时消耗的战势",
    "破韧": "清空敌人韧性，4 秒内受伤 +25%",
    "显妄": "目标防御降低，持续数秒",
    "洞明": "战势满后的强化状态",
    "冷却": "两次释放的最小间隔",
}


def _next(cur, arr, unit=""):
    if not isinstance(arr, list) or not arr or cur >= len(arr):
        return ""
    return "  " + c("→ +%s%s" % (arr[cur], unit), "green")


def skill_detail(key, lv, points=0):
    """生成技能说明的若干行，供菜单展示。"""
    out = []
    if key in SKILLS:
        sk = SKILLS[key]
        i = max(0, min((lv or 1) - 1, 4))
        out.append("%s · 主动" % sk["name"])
        out.append(c(sk.get("role", ""), "gray"))
        out.append("")
        nxt = ("  → %d%%" % round(sk["mult"][i + 1] * 100)) if lv and lv < 5 else ""
        out.append("倍率  %d%%%s" % (round(sk["mult"][i] * 100), c(nxt, "green")))
        out.append("耗势  %d    冷却  %.1fs" % (sk["cost"], sk["cd"][i]))
        out.append("生势  +%d   破韧  %.1f" % (sk["gain"][i], sk.get("poise", 0)))
        if sk.get("hits", 1) > 1:
            out.append("段数  %d × %d%%" % (sk["hits"], round(sk["mult"][i] * 100)))
        if sk.get("cast", 0) > 0:
            out.append("前摇  %.2fs" % sk["cast"])
        if lv and lv < 5:
            out.append(c("升级 -1 点（当前 %d 点）" % points,
                         "gray" if points else "red"))
        elif lv >= 5:
            out.append(c("已满级", "gold"))
        if sk.get("note"):
            out.append(c(sk["note"], "gold"))

        terms = ["倍率"]
        if sk.get("gain"):
            terms.append("生势")
        if sk.get("cost"):
            terms.append("耗势")
        if sk.get("poise"):
            terms.append("破韧")
        if sk.get("debuff_def"):
            terms.append("显妄")
        if sk.get("realm_add"):
            terms.append("洞明")
        out.append(c("── 名词 ──", "gray"))
        for t in terms:
            out.append(c("%s：%s" % (t, GLOSSARY[t]), "gray"))
    else:
        ps = PASSIVES[key]
        out.append("%s · 被动" % ps["name"])
        out.append(c("%s分支 · Lv%d 解锁" % (ps.get("type", ""), ps["unlock"]), "gray"))
        out.append("")
        for fld, label, unit in (("extra_gain", "额外生势", ""),
                                 ("dmg_mid", "中段伤害", "%"),
                                 ("dmg_realm", "洞明伤害", "%"),
                                 ("haste", "攻速", "%"),
                                 ("dr", "减伤", "%"),
                                 ("break_bonus", "破韧", "%"),
                                 ("refund", "返还战势", ""),
                                 ("dmg", "破隙伤害", "%"),
                                 ("def_extra", "显妄降防", "点")):
            arr = ps.get(fld)
            if isinstance(arr, list) and arr:
                idx = max(0, min((lv or 1) - 1, len(arr) - 1))
                out.append("%s  +%s%s%s" % (label, arr[idx], unit, _next(lv, arr, unit)))
        if ps.get("window"):
            out.append("窗口  %.1fs" % ps["window"])
        if ps.get("mastery"):
            out.append(c("5级：" + ps["mastery"], "gold"))

        terms = []
        if ps.get("extra_gain"):
            terms.append("生势")
        if ps.get("break_bonus") or ps.get("dmg") or ps.get("refund"):
            terms.append("破韧" if ps.get("break_bonus") else "战势")
        if ps.get("def_extra"):
            terms.append("显妄")
        if ps.get("dmg_realm") or ps.get("dmg_mid"):
            terms.append("洞明" if ps.get("dmg_realm") else "战势")
        if terms:
            out.append(c("── 名词 ──", "gray"))
            seen = set()
            for t in terms:
                if t in seen or t not in GLOSSARY:
                    continue
                seen.add(t)
                out.append(c("%s：%s" % (t, GLOSSARY[t]), "gray"))
    return out


def _learn(p, key, active):
    from zdzm.core.progress import learn_active, learn_passive
    return learn_active(p, key) if active else learn_passive(p, key)


def _skill_left(p, k, name, lv, is_active, st):
    mark = _t.sym("▶")
    tag = "" if is_active else " 被动"
    if st == "learned":
        slot = _t.sym("●") if (is_active and k in p["loadout"]) else " "
        left = "  %s%s %s %d/5%s" % (mark, slot, pad(name, 9), lv, tag)
        if lv >= 5:
            left += c(" MAX", "gold")
    elif st == "available":
        left = "  %s  %s %s%s" % (mark, pad(name, 9), c("可学习", "green"), tag)
    else:
        left = "  %s  %s %s%s" % (mark, c(pad(name, 9), "gray"),
                                  c(_short_req(p, k), "gray"), tag)
    return left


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

    wide = cols() >= 88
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

        detail = skill_detail(all_rows[idx][0], all_rows[idx][2] or 1, p["skill_points"])
        if wide:
            LW = 30
            BW = min(44, cols() - LW - 4)
            inner = BW - 2
            body = detail[:max(3, n - 2)]
            while len(body) < max(3, n - 2):
                body.append("")
            box = [c(_t.sym("╭") + "─" * inner + _t.sym("╮"), "cyan")]
            for ln in body:
                box.append(c(_t.sym("│"), "cyan") + " " +
                           pad(clip(ln, inner - 1), inner - 1) + c(_t.sym("│"), "cyan"))
            box.append(c(_t.sym("╰") + "─" * inner + _t.sym("╯"), "cyan"))
            for i, (k, name, lv, is_active, st) in enumerate(all_rows):
                left = _skill_left(p, k, name, lv, is_active, st)
                line = pad(left, LW) + (box[i] if i < len(box) else "")
                print(c(line, "bold") if i == idx else line)
        else:
            avail = rows() - (n + 4)
            for i, (k, name, lv, is_active, st) in enumerate(all_rows):
                line = _skill_left(p, k, name, lv, is_active, st)
                print(c(line, "bold") if i == idx else line)
            if avail > 0:
                print(c("  " + "─" * max(10, cols() - 6), "gray"))
                for ln in detail[:avail]:
                    print("  " + clip(ln, cols() - 4))

        tip = toast or "↑↓ 选择   回车 学习/升级   d 降级   Esc/q 返回"
        print(c("  " + tip, "red" if toast else "gray"))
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


def bag_menu(p):
    """背包：分页列表 + 底部按钮区。编号与命令行完全一致（0 起）。"""
    if not sys.stdin.isatty():
        print(show_bag(p))
        return
    return _bag_loop(p)


def _bag_loop(p):
    idx = 0
    page = 0
    toast = ""
    seen = p.get("bag_seen") or 0        # 上次看背包的时刻，"新"= 之后捡的
    while True:
        rows_avail = MENU.capacity(7)
        page_size = max(4, min(gear.BAG_PAGE, rows_avail))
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

        print("  " + c(_t.sym("◆") + " 背包", "cyan") + "   " +
              c("%d/%d 格  第 %d/%d 页  金币 %d" % (
                  n, gear.BAG_MAX, page + 1, pages, p.get("gold", 0)), "gray") +
              (c("   新 %d 件" % sum(1 for x in p["bag"] if x.get("got", 0) > seen),
                 "yellow") if any(x.get("got", 0) > seen for x in p["bag"]) else ""))
        if not page_rows:
            print(c("  （空）", "gray"))
        for i, it in enumerate(page_rows):
            gidx = start + i
            mark = _t.sym("▶") if gidx == idx else " "
            lock = c("锁", "gold") if it.get("locked") else " "
            _, g = gear.best_slot(p, it)
            arrow = c(_t.sym("↑"), "green") if g > 0.01 else c(_t.sym("↓"), "gray")
            fresh = c(" 新", "yellow") if it.get("got", 0) > seen else "   "
            line = " %s[%2d]%s %s %s %s%s" % (
                mark, gidx, lock, arrow, pad(clip(item_line(it), 30), 30),
                c("评分%3d" % int(gear.score(it)), "gray"), fresh)
            print(c(line, "bold") if gidx == idx else line)

        if page_rows:
            it = bag[min(idx, len(bag) - 1)]
            extra = "ilvl %d" % it.get("ilvl", 0)
            if it.get("got", 0) > seen:
                extra += "  ·  刚获得"
            if it.get("src"):
                extra += "  ·  来源 %s" % it["src"]
            if it.get("locked"):
                extra += "  ·  已锁定"
            print(c("  " + clip("%s  %s" % (it["name"], extra),
                                max(10, cols() - 6)), "gray"))

        if cols() >= 76:
            print(c("  " + "─" * min(70, cols() - 6), "gray"))
            print(c("  [↑↓]选择  [⏎]穿上  [l]锁定  [x]卖出  [←→]翻页  [q]返回", "gray"))
            print(c("  [1]普通 [2]精良 [3]稀有 [4]史诗 [5]传说 [a]全卖 [w]换装", "gray"))
        else:
            print(c("  [↑↓]选 [⏎]穿 [l]锁 [x]卖 [←→]页 [q]退", "gray"))
            print(c("  [1-5]按品质卖 [a]全卖 [w]换装", "gray"))
        print(c("  " + clip(toast, max(10, cols() - 6)), "green") if toast else "")
        MENU.settle()
        toast = ""

        key = MENU._read_key()
        if key == "up":
            idx = max(0, idx - 1)
        elif key == "down":
            idx = min(max(0, n - 1), idx + 1)
        elif key in ("enter", "e") and page_rows:
            it = bag[idx]
            slot, g = gear.best_slot(p, it)
            if slot is None:
                toast = "这个部位没有对应槽位"
                continue
            if g < -0.01 and not confirm("%s 会让战力 -%d，仍要换？" % (
                    it["name"], int(-g))):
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
                done = _t.sym("✓") if inst["key"] in (p.get("instance_clears") or []) else " "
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
            c("+%d 经验" % mon.get("xp", 0), "green"),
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
            where = "副本内，进度重置" if kw.get("instance") else "重试本关"
            print("%s %s 死亡 Lv.%d  损失 -%d 金 / -%d 经验  %s" % (
                t, c("X", "red"), kw["level"], kw.get("gold", 0),
                kw.get("xp", 0), c(where, "gray")))
        elif kind == "instance_reset":
            print("%s %s %s 从第一波重来" % (t, c("↺", "yellow"), kw["name"]))
        elif kind == "levelup":
            extra = c("  已到上限，后续经验折金币", "gray") if kw["level"] >= LEVEL_CAP else ""
            print("%s %s 升级 Lv.%d%s" % (t, c("★", "gold"), kw["level"], extra))
        elif kind == "level_cap":
            print("%s %s 满级 Lv.%d，%d 经验折算 +%d 金" % (
                t, c("★", "gold"), kw["level"], kw["xp"], kw["gold"]))
        elif kind == "auto_growth":
            bits = []
            if kw.get("strengthen"):
                bits.append("强化 %d 次" % kw["strengthen"])
            if kw.get("advance"):
                bits.append("进阶 %d 次" % kw["advance"])
            print("%s %s 自动成长：%s，花费 %d 金" % (
                t, c("·", "gray"), "，".join(bits), kw.get("cost", 0)))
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
            print()
            print(panel("副本失败", [
                "%s %s" % (c("X", "red"), kw["name"]),
                "用时 %s，超过限时 %s" % (_mmss(kw["time"]), _mmss(kw["limit"])),
                "进度已清空，重新 enter 再来",
            ], 52))
        elif kind == "artifact_gain":
            print("%s %s 获得法宝 %s" % (t, c("✦", "gold"), kw["name"]))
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
            else:
                print(c("    farm 1-1 刷装备，或再敲 push 继续", "gray"))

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
        if not loot:
            lines.append("掉落 0 件")
        else:
            lines.append("掉落 %d 件" % len(loot))
            for s in loot[:6]:
                it = s["item"]
                better = c(" ↑更好", "green") if s.get("equipped") else ""
                lines.append("  [%s] %s%s" % (
                    gear.QUALITY_NAMES[it["quality"]], item_line(it), better))
            if len(loot) > 6:
                lines.append(c("  …… 还有 %d 件" % (len(loot) - 6), "gray"))
        if kw.get("first") and kw.get("reward"):
            rk = kw["reward"]
            if rk.startswith("ART_"):
                nm = (A.artifact(rk) or {}).get("name", rk)
                lines.append("-")
                lines.append("首通奖励：%s（已装备）" % c(nm, "gold"))
            elif rk.startswith("EQ_HG_SET"):
                sd = A.set_def(rk) or {}
                lines.append("-")
                lines.append("首通奖励：%s 套装 4 件（已装备）" % c(sd.get("name", rk), "gold"))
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
    if p.get("gold", 0) < cost:
        print(c("  金币不足：需要 %d，现有 %d" % (cost, p.get("gold", 0)), "red"))
        return False
    if not confirm("强化 %s +%d → +%d，花 %d 金？（不碎不降）" % (
            it["name"], it.get("plus", 0), it.get("plus", 0) + 1, cost)):
        print(c("  已取消", "gray"))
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
    mats = p.get("materials", {}).get(gear.MAT_ADVANCE, 0)
    cost = gear.advance_cost(it)
    if mats < gear.ADVANCE_MATERIALS:
        print(c("  材料不足：需要 %d，现有 %d" % (gear.ADVANCE_MATERIALS, mats), "red"))
        return False
    if p.get("gold", 0) < cost:
        print(c("  金币不足：需要 %d，现有 %d" % (cost, p.get("gold", 0)), "red"))
        return False
    if not confirm("进阶 %s：%s → %s，ilvl %d → %d，花 %d 金 + %d 材料？" % (
            it["name"], gear.QUALITY_NAMES[it["quality"]],
            gear.QUALITY_NAMES[min(4, it["quality"] + 1)],
            it["ilvl"], it["ilvl"] + 4, cost, gear.ADVANCE_MATERIALS)):
        print(c("  已取消", "gray"))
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
    global COLOR
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", action="store_true")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--speed", type=float, default=1.0)
    args = ap.parse_args()
    if args.speed <= 0:
        args.speed = 1.0

    if args.no_color or not sys.stdout.isatty():
        _t.set_color(False)
    COLOR = _t.COLOR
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

        if cmd in ("artifact", "art"):
            print(show_artifact(p))
            if arg and arg[0].isdigit():
                owned = p.get("artifacts_owned") or []
                i = int(arg[0])
                if 0 <= i < len(owned):
                    p["artifact"] = owned[i]
                    recalc(p)
                    print(c("  已切换到 %s" % A.artifact(owned[i])["name"], "green"))
                else:
                    print(c("  没有这个编号（0-%d）" % (len(owned) - 1), "red"))
            continue

        if cmd in ("titles", "title"):
            print(show_titles(p))
            continue

        if cmd in ("status", "s"):
            print(show_status(p, camp, args.speed))
            continue

        if cmd in ("gear", "g"):
            print(show_gear(p))
            continue

        if cmd in ("common", "cp", "gp"):
            common_menu(p)
            camp.save_now()
            continue

        if cmd in ("bag", "b"):
            bag_menu(p)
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
            key = arg[0] if arg else None
            if not key:
                print(c("  用法：farm 1-2（单关） / farm 1-*（整区）", "red"))
                print(c("  可用：%s" % " ".join(
                    Z.REGIONS_BY_KEY[r]["stages"][0]["key"] for r in Z.REGIONS), "gray"))
                continue
            if key in Z.STAGES:
                camp.farm_stage(key)
                desc = "%s 单关循环" % key
            elif key.endswith("-*") or key.upper() in Z.REGIONS_BY_KEY:
                if key.endswith("-*"):
                    prefix = key.split("-")[0] + "-"
                    region = None
                    for r in Z.REGIONS:
                        if r["stages"][0]["key"].startswith(prefix):
                            region = r["key"]
                            break
                else:
                    region = key.upper()
                if not region:
                    print(c("  没有这个区域：%s" % key, "red"))
                    continue
                camp.farm_region(region)
                desc = "%s 整区循环（%d 阶段）" % (
                    Z.REGIONS_BY_KEY[region]["name"],
                    len(Z.REGIONS_BY_KEY[region]["stages"]))
            else:
                print(c("  没有这个关卡：%s" % key, "red"))
                continue
            print(c("  循环刷 %s" % desc, "gray"))
            print(c("  Ctrl+C 停止", "gray"))
            try:
                run_realtime(camp, args.speed,
                             stop=lambda: camp.paused or camp.mode == "town",
                             title="循环刷 %s" % desc)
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
                print(c("  这个部位没有对应槽位", "red"))
                continue
            if g < -0.01 and not confirm("%s 会让战力 -%d，仍要换？" % (
                    it["name"], int(-g))):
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
