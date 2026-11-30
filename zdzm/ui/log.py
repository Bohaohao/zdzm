# -*- coding: utf-8 -*-
"""事件 -> 日志行。这里只读 Event，不碰 State。

排版约定（2026-11-30 重做）：
  1. 时间戳全项目统一 [%7.2f]
  2. 每条战斗行都写清 "谁 → 谁"，HP 归属用"（目标 当前/上限）"
  3. 玩家一律用昵称，绝不回退职业名
  4. 中文名按显示宽度补齐，不用 ljust 数字符
"""
import os

from zdzm.ui import term as _t

COLOR = _t.COLOR
C = _t._CMAP


def c(text, color=None):
    return _t.c(text, color)


def stamp(t):
    return c("[%7.2f]" % t, "dim")


def named(s, width=8):
    """按显示宽度补齐（CJK 占 2 列）。"""
    return _t.pad(str(s), width)


def enable_ansi():
    if os.name != "nt":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, mode.value | 0x0004)
    except Exception:
        pass


def bar(cur, mx, width=16, color="green"):
    pct = 0.0 if mx <= 0 else max(0.0, min(1.0, cur / float(mx)))
    fill = int(round(pct * width))
    return c("█" * fill, color) + c("░" * (width - fill), "gray")


def render(ev):
    k = ev["kind"]
    t = ev["t"]
    head = stamp(t)
    me = ev.get("dst_name") or ev.get("src_name") or "你"

    if k == "cast_start":
        return "%s %s %s 起手 %.2fs" % (
            head, c("…", "gray"), c(ev["name"], "cyan"), ev["cast"])

    stolen = ev.get("lifesteal", 0)
    drain = c(" 吸血 +%d" % stolen, "green") if stolen else ""
    if k == "skill":
        crit = c(" 暴击x%d" % ev["crits"], "yellow") if ev.get("crits") else ""
        add = c(" +%d" % ev["add"], "gray") if ev.get("add") else ""
        cost = c(" -%d势" % ev["cost"], "gray") if ev["cost"] else ""
        ov = ("  溢出%d" % ev["overflow"]
              if ev.get("overflow") and not ev.get("_no_ov") else "")
        realm = c(" 洞明", "gold") if ev.get("realm") else ""
        return "%s %s %s %s → %s %s%s%s%s  (%s %d/%d)%s" % (
            head, c("»", "cyan"), c(ev.get("src_name", "你"), "cyan"),
            c(ev["name"], "bold"), c(named(ev.get("dst_name", "目标")), "gray"),
            c("-%d" % ev["value"], "white"), crit, add, cost + ov,
            ev.get("dst_name", "目标"), ev["hp_after"], ev["max_hp"], realm) + drain

    if k == "spend":
        return "%s %s 战势 -%d → %d" % (
            head, c("·", "gray"), ev["cost"], ev["resource"])

    if k == "p05":
        return "%s %s 守意归元 回复 %d  (%s %d/%d) 减伤 %d%%" % (
            head, c("✚", "green"), ev["heal"], me, ev["hp"], ev["max_hp"], ev["dr"])

    if k == "heal":
        return "%s %s 回春 +%d  (%s %d/%d)" % (
            head, c("✚", "green"), ev["value"], me, ev["hp_after"], ev["max_hp"])

    if k == "attack":
        combo = "%d/3" % ev["combo"]
        crit = c(" 暴击", "yellow") if ev["crit"] else ""
        ov = ("  溢出%d" % ev["overflow"]
              if ev.get("overflow") and not ev.get("_no_ov") else "")
        return "%s %s %s 普攻%s → %s %s%s  (%s %d/%d)  势 %d→%d%s" % (
            head, c("»", "cyan"), c(ev.get("src_name", "你"), "cyan"), c(combo, "gray"),
            c(named(ev["name"]), "gray"), c("-%d" % ev["value"], "white"), crit,
            ev["name"], ev["hp_after"], ev["max_hp"],
            ev.get("gain", 0), ev["resource"], ov) + drain

    if k == "hurt":
        crit = c(" 暴击", "yellow") if ev["crit"] else ""
        return "%s %s %s → %s  抓击 %s%s  (%s %d/%d)" % (
            head, c("«", "red"), c(named(ev.get("src_name") or ev["name"], 8), "red"),
            c(ev.get("dst_name", "你"), "cyan"),
            c("-%d" % ev["value"], "red"), crit,
            ev.get("dst_name", "你"), ev["hp_after"], ev["max_hp"])

    if k == "decay":
        return "%s %s 战势流失 %s  (%d→%d)" % (
            head, c("·", "gray"), c("-%d" % ev["loss"], "gray"),
            ev["before"], ev["resource"])

    if k == "realm":
        if ev["state"] == "enter":
            return "%s %s 战势 %d — 进入%s" % (
                head, c("★", "gold"), ev["resource"], c(ev["name"], "gold"))
        return "%s %s 退出%s" % (head, c("·", "gray"), ev["name"])

    if k == "break":
        return "%s %s %s 破韧 %.0f 秒" % (
            head, c("◈", "magenta"), named(ev["name"]), ev["duration"])

    if k == "gap":
        return "%s %s 破隙 +%d 伤害  返还 %d 战势" % (
            head, c("◇", "gold"), ev["bonus"], ev["refund"])

    if k == "spawn":
        tier = ev.get("tier", "COMMON")
        tag = c(" [%s]" % tier, "gold") if tier in ("BOSS", "MAJOR") else ""
        return "%s %s %s 出现  (%d)%s" % (
            head, c("+", "gray"), named(ev["name"]), ev["hp"], tag)

    if k == "kill":
        gold = ev.get("gold") or (0, 0)
        g = gold[1] if isinstance(gold, (list, tuple)) and len(gold) > 1 else 0
        return "%s %s %s 倒下  %s%s" % (
            head, c("×", "yellow"), named(ev["name"]),
            c("+%d 经验" % ev["xp"], "green"),
            c("  +%d 金" % g, "gold") if g else "")

    if k == "death":
        return "%s %s %s 被 %s 打死" % (
            head, c("X", "red"), c(ev["name"], "red"), ev.get("by", "敌人"))

    return "%s %s %s" % (head, c("?", "gray"), ev)
