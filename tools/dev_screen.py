# -*- coding: utf-8 -*-
"""屏幕级验证：用 pyte 模拟真实终端，检查菜单贴底/无乱码/无交错。

用法：python3 tools/dev_screen.py
"""
import os
import sys
import re
import time
import pty
import select
import fcntl
import termios
import struct
import tempfile

try:
    import pyte
except ImportError:
    print("需要 pyte: pip install pyte")
    sys.exit(2)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 测试一律用临时 HOME：绝不读写真实存档（DESIGN §13.5）
os.environ["HOME"] = tempfile.mkdtemp(prefix="zdzm-screen-")

ROWS, COLS = 56, 107
PASS = FAIL = 0
PROBLEMS = []


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        PROBLEMS.append("%s: %s" % (name, detail))
    print("%s %-40s %s" % ("✓" if ok else "✗", name, detail))


class VTerm:
    def __init__(self, rows=ROWS, cols=COLS, color_term=None, speed=1):
        self.rows_n, self.cols_n = rows, cols
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream()
        self.stream.attach(self.screen)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(ROOT)
            args = ["python3", "-m", "zdzm"]
            if speed != 1:
                args += ["--speed", str(speed)]
            if color_term is None:
                args.append("--no-color")
            else:
                os.environ["TERM"] = color_term
                os.environ.pop("NO_COLOR", None)
                os.environ.pop("ZDZM_NO_COLOR", None)
            os.execvp("python3", args)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ,
                    struct.pack("HHHH", rows, cols, 0, 0))
        time.sleep(1.0)
        self.feed(0.5)

    def feed(self, t=0.5):
        out = b""
        end = time.time() + t
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], 0.03)
            if r:
                try:
                    out += os.read(self.fd, 65536)
                except OSError:
                    break
        if out:
            self.stream.feed(out)
        return out

    def send(self, data, t=0.6):
        os.write(self.fd, data)
        return self.feed(t)

    def rows(self):
        return self.screen.display

    def fg_at(self, text, after=""):
        for y, row in enumerate(self.rows()):
            i = row.find(after + text)
            if i >= 0:
                return self.screen.buffer[y][vw(row[:i]) + vw(after)].fg
        return None

    def nonempty(self):
        return [(i + 1, r.rstrip()) for i, r in enumerate(self.rows()) if r.strip()]

    def close(self):
        try:
            self.send(b"quit\r", 0.3)
            os.close(self.fd)
            os.waitpid(self.pid, 0)
        except Exception:
            pass


def check_help(t, size):
    output = t.send(b"help\r", 0.35).decode("utf-8", "replace").splitlines()
    screen = t.rows()
    check(size + "帮助改从 NPC 找物品操作、保留设置和详情入口",
          any("gear / g" in r and "词条、套装和材料" in r for r in output)
          and any("bag / b" in r and "对照装备，d 分解／v 批量分解" in r for r in output)
          and any("skills / sk" in r and "d 降级" in r for r in output)
          and any("npc" in r and "多宝道人／太上乾坤炉" in r for r in output)
          and any("artifact / art" in r and "u 快捷升级" in r for r in output)
          and any("farm 1" in r and "整区循环；farm 1-3 也从 1-1 开始" in r for r in output)
          and not any("物品" in r or "wearbest" in r or "advance 武器" in r for r in output)
          and any("setting" in r and "切换朴素／色彩模式" in r for r in output)
          and any("强化、升阶、合成与法宝升级均确认后才扣费" in r for r in screen))


# 准备一个存档
os.system("rm -rf ~/.zdzm")
t = VTerm()
t.send(b"\r"); t.send(b"\r"); t.send(b"quit\r", 0.4)
t.close()

print("=== 屏幕级：s → g → b ===")
t = VTerm()
t.send(b"1\r", 0.5)
ne = t.nonempty()
check("启动横幅可见", any("造梦终端" in r for _, r in ne), "")

t.send(b"s\r", 0.6)
ne = t.nonempty()
check("s 面板完整", any("攻击" in r for _, r in ne) and any("生命" in r for _, r in ne), "")

t.send(b"g\r", 0.6)
ne = t.nonempty()
check("g 面板完整", any("装备" in r for _, r in ne) and any("戒指" in r for _, r in ne), "")
t.send(b"q", 0.4)

t.send(b"b\r", 0.7)
ne = t.nonempty()
junk = [r for _, r in ne if "49;1" in r or "^[" in r or "\x1b" in r]
check("无光标查询乱码", not junk, "; ".join(junk[:2]))

menu_rows = [n for n, r in ne if "◆ 背包" in r or "[↑↓]" in r or "[1]普通" in r]
check("菜单出现", bool(menu_rows), str(menu_rows[:3]))
if menu_rows:
    last = max(n for n, _ in ne)
    item_rows = [n for n, r in ne if "[ 0]" in r or "（空）" in r]
    check("菜单完整可见", bool(item_rows) and last >= max(menu_rows),
          "最后非空行 %d" % last)
    start = min(menu_rows)
    # 菜单区域内不应有装备面板残留
    overlap = [r for n, r in ne if n >= start and "│" in r and ("戒指" in r or "护腕" in r)]
    check("菜单无装备残留交错", not overlap, "; ".join(overlap[:2]))
    check("空背包仍有获取提示", any("击败敌人获取装备" in r for _, r in ne))

# 重绘不滚动
before = t.rows()
t.send(b"\x1b[B", 0.3)
after = t.rows()
moved = sum(1 for a, b in zip(before, after) if a != b)
check("重绘只改菜单区", moved <= 30, "变化行数 %d" % moved)

t.send(b"q\r", 0.4)
ne = t.nonempty()
check("退出后菜单清除", not any("普通" in r for _, r in ne), "")
t.close()

# 创建界面：上下键重绘不应重复标题
print()
print("=== 屏幕级：创建界面重绘 ===")
home = os.path.expanduser("~/.zdzm")
for f in os.listdir(home) if os.path.isdir(home) else []:
    try:
        os.remove(os.path.join(home, f))
    except OSError:
        pass
t = VTerm()

def titles():
    return sum(1 for r in t.rows() if "── 创建角色" in r)

base = titles()
for i in range(4):
    t.send(b"\x1b[B", 0.15)
after_down = titles()
for i in range(2):
    t.send(b"\x1b[A", 0.15)
after_up = titles()
check("创建界面标题不重复", base == 1 and after_down == 1 and after_up == 1,
      "初始%d ↓后%d ↑后%d" % (base, after_down, after_up))
check("四职业齐全", all(any(x in r for _, r in t.nonempty())
                       for x in ("破妄", "镇界", "持明", "巡猎")), "")
t.close()

# 昵称：战斗日志与面板都显示昵称，不显示职业名
print()
print("=== 昵称显示 ===")
sys.path.insert(0, ROOT)
from zdzm.ui.log import render as render_event
ev_hurt = {"kind":"hurt", "t":11.53, "name":"山猴", "dst_name":"TestHero",
           "value":14, "crit":False, "hp_after":543, "max_hp":620}
ev_atk = {"kind":"attack", "t":1.0, "name":"山猴", "src_name":"TestHero",
          "combo":1, "crit":False, "value":43, "hp_after":304, "max_hp":380,
          "gain":4, "resource":14, "overflow":0}
hurt_line = render_event(ev_hurt)
atk_line = render_event(ev_atk)
check("hurt 日志用昵称", "TestHero" in hurt_line and "破妄" not in hurt_line, hurt_line.strip())
check("attack 日志用昵称", "TestHero" in atk_line and "破妄" not in atk_line, atk_line.strip())

print()
print("=== 屏幕级：编号 / 全卖确认 / 菜单重影 ===")
sys.path.insert(0, ROOT)
from zdzm.core.state import make_player
from zdzm.core import storage
from zdzm.ui.term import vw

home = os.path.expanduser("~/.zdzm")
for f in os.listdir(home) if os.path.isdir(home) else []:
    try:
        os.remove(os.path.join(home, f))
    except OSError:
        pass

def mkitem(iid, name, q, v):
    return {"instance_id": iid, "name": name, "slot": "weapon", "quality": q,
            "quality_name": ["普通", "精良", "稀有", "史诗", "传说"][q],
            "main": "atk", "value": v, "ilvl": 5, "locked": False}

fx = make_player("C01", 5)
fx["char_id"] = "fixture1"
fx["nickname"] = fx["name"] = "编号猴"
fx["gold"] = 5000
# 原始顺序：差的在前；面板按评分排序后好的在 [0]
fx["bag"] = [mkitem("low", "测试差", 0, 10), mkitem("high", "测试好", 4, 100)]
storage.save(fx)

t = VTerm()
t.send(b"1\r", 0.6)
t.send(b"b\r", 0.7)
rows_txt = "\n".join(t.rows())
check("无色模式保留静态编号、品质文字并标出空槽",
      "[ 0] 测试好" in rows_txt and "当前穿戴 · 武器" in rows_txt and "未装备" in rows_txt
      and t.fg_at("测试好", after="[ 0] ") == "default"
      and t.fg_at("传说", after="品质 ") == "default")
t.send(b"q", 0.4)
t.send(b"equip 0\r", 0.6)
t.send(b"g\r", 0.6)
geartxt = "\n".join(t.rows())
check("equip 0 与面板编号一致", "测试好" in geartxt and "测试差" not in geartxt, "")
t.send(b"q", 0.4)
t.send(b"setting\r", 0.3)
forced = t.send(b"2", 0.3)
t.send(b"g\r", 0.35)
check("--no-color 优先于设置中的色彩模式",
      "本次仍以朴素模式显示" in forced.decode("utf-8", "replace")
      and t.fg_at("测试好", after="│ ") == "default")
t.send(b"q", 0.3)

t.send(b"sell all\r", 0.6)
txt = "\n".join(t.rows())
check("全卖先弹确认", "全卖" in txt and "不可撤销" in txt, "")
t.send(b"n", 0.4)
t.send(b"s\r", 0.5)
txt = "\n".join(t.rows())
check("取消全卖后背包保留", "背包 1/100" in txt, "")

# 菜单重影：连按 ↓ 三次只能有一份菜单
t.send(b"enter\r", 0.6)
for _ in range(3):
    t.send(b"\x1b[B", 0.2)
txt = "\n".join(t.rows())
check("菜单连按方向键不重影", txt.count("选择篇章") == 1, "出现 %d 份" % txt.count("选择篇章"))
t.send(b"q", 0.4)
txt = "\n".join(t.rows())
check("退出菜单后无残留", txt.count("选择篇章") == 0, "仍有 %d 份" % txt.count("选择篇章"))
t.close()

print()
print("=== 屏幕级：战斗底栏 HUD ===")
t = VTerm()
t.send(b"1\r", 0.6)
t.send(b"enter\r", 0.6)
t.send(b"\r", 0.5)          # 篇章
t.send(b"\r", 0.5)          # 主线
t.send(b"\r", 0.5)          # 区域 -> 开打
t.feed(7.0)
rows = [r.rstrip() for r in t.rows()]
tail = rows[-2:]
check("底栏占最后两行", all(r.strip() for r in tail),
      " / ".join(x.strip()[:24] for x in tail))
check("底栏有生命与波次", any("生命" in r for r in tail) and
      any("波" in r for r in tail), tail[0].strip()[:28])
check("底栏值是分数不是光条", any("/" in r for r in tail), tail[0].strip()[-24:])
# 日志不能被底栏压出半截残字（旧行的尾巴留在新行后面）
bad = [r for r in rows if r.count(")") >= 2 and "势" in r]
check("日志无残字", not bad, bad[:1])
t.send(b"\x03", 1.2)
t.feed(0.6)
rows = [r.rstrip() for r in t.rows()]
check("停战后底栏清除", not any("波" in r and "·" in r for r in rows[-3:]),
      rows[-1].strip()[:24])
ne = t.nonempty()
check("停战后提示符可见", any(r.rstrip().endswith(">") for _, r in ne),
      ne[-1][1][:30] if ne else "")
t.close()

print()
print("=== 屏幕级：装备、背包与技能详情 ===")

fx["equipped"]["weapon"] = dict(mkitem("worn", "已穿长兵" + "远" * 28 + "收尾铭文", 4, 100), plus=5, affixes=[
    {"stat": "crit", "quality": 0, "value": 0.8}, {"stat": "aps_pct", "quality": 4, "value": 3.5},
    {"stat": "lifesteal_pct", "quality": 3, "value": 2.7},
    {"stat": "atk", "quality": 2, "value": 6}, {"stat": "atk", "quality": 0, "value": 3},
])
fx["equipped"]["helm"] = dict(mkitem("helm", "测试盔", 2, 28), slot="helm", main="def")
fx["equipped"]["body"] = dict(mkitem("body", "测试甲", 4, 35), slot="body", main="def",
                            affixes=[{"stat": "dr_pct", "quality": 4, "value": 2.5} for _ in range(5)])
fx["equipped"]["amulet"] = dict(mkitem("amulet", "测试项链", 2, 40), slot="amulet", main="hp",
                              affixes=[{"stat": "lifesteal_pct", "quality": 4, "value": 3.5}
                                       for _ in range(3)])
fx["bag"][1]["src"] = "2-3 瀑布台"
fx["bag"][1]["value"] = 111  # 排序评分高于已穿武器，实际战力更低。
fx["bag"][1]["affixes"] = [
    {"stat": "atk", "quality": 2, "value": 6}, {"stat": "aps_pct", "quality": 0, "value": 1.2},
    {"stat": "lifesteal_pct", "quality": 4, "value": 3.2}, {"stat": "crit", "quality": 1, "value": 1.2},
    {"stat": "atk", "quality": 2, "value": 6},
]
fx["equipped"]["ring1"] = dict(mkitem("left_ring", "左佩戒", 0, 5), slot="ring", main="crit")
fx["equipped"]["ring2"] = dict(mkitem("right_ring", "右佩戒", 0, 3), slot="ring", main="crit")
fx["bag"].append(dict(mkitem("bag_ring", "背包戒", 0, 2), slot="ring", main="crit"))
fx["bag"].extend(mkitem("extra%d" % i, "分页装备%02d" % i, 0, 1)
                 for i in range(21))


def layout_ok(screen, title, first, wide):
    head = "╭─ " + title
    frame = next((i for i, line in enumerate(screen) if head in line), -1)
    entry = next((i for i, line in enumerate(screen) if first in line), -1)
    if entry < 0 or frame < 0:
        return False
    if wide:
        return frame == entry and screen[entry].index(first) < screen[frame].index(head)
    return frame > entry


def comparison_text(screen):
    bodies = [r.split("│") for r in screen if r.count("│") == 4]
    return tuple("\n".join(row[i] for row in bodies) for i in (1, 3))


for width, height in ((100, 30), (60, 26)):
    storage.save(fx)
    size = "%d×%d " % (width, height)
    wide = width == 100
    common_fg, legendary_fg = ("brightblack", "ffd700") if wide else ("white", "brown")
    color_term = "xterm-256color" if wide else "xterm-color"
    t = VTerm(rows=height, cols=width, color_term=color_term)
    t.send(b"1\r", 0.4)
    raw = t.send(b"s\r", 0.35)
    check(size + "状态面板完整标出吸血与装备减伤已满",
          any("攻速 1.24 次/秒" in r and "全能吸血 8% [满]" in r and "装备减伤 10% [满]" in r
              for r in t.rows()))

    raw += t.send(b"g\r", 0.5)
    screen = t.rows()
    check(size + "装备列表下方只有一张穿戴详情，主属性和五条词条完整",
          layout_ok(screen, "当前穿戴", "武器  已穿长兵", False)
          and sum("╭─ 当前穿戴" in r for r in screen) == 1
          and not any("╭─ 选中装备" in r for r in screen)
          and any("│" in r and "攻击 +120" in r for r in screen)
          and any("基础 100" in r and "强化 +5" in r for r in screen)
          and all(any("│" in r and text in r for r in screen) for text in (
              "[普通] 暴击率 +0.8%", "[传说] 攻速 +3.5%", "[史诗] 全能吸血 +2.7%",
              "[稀有] 攻击 +6", "[普通] 攻击 +3")))
    check(size + "装备和词条按品质着色，长名称折行不串色",
          t.fg_at("已穿长兵", after="武器  ") == legendary_fg
          and t.fg_at("已穿长兵", after="│ ") == legendary_fg
          and t.fg_at("收尾铭文") == legendary_fg
          and t.fg_at("传说", after="品质 ") == legendary_fg
          and t.fg_at("攻击 +120") == "default"
          and t.fg_at("全能吸血 +2.7%", after="[史诗] ") == "magenta")
    raw += t.send(b"\x1b[B", 0.35)
    txt = "\n".join(t.rows())
    check(size + "切换部位刷新选中属性",
          "防御 +28" in txt and "攻击 +120" not in txt and "全能吸血 +2.7%" not in txt
          and txt.count("╭─ 当前穿戴") == 1 and t.fg_at("稀有", after="品质 ") == "blue")
    raw += t.send(b"q", 0.3)

    raw += t.send(b"b\r", 0.5)
    screen = t.rows()
    selected, worn = comparison_text(screen)
    check(size + "背包列表下方左选中、右穿戴，两件装备数据分开显示",
          layout_ok(screen, "选中装备", "[ 0] 测试好", False)
          and any("╭─ 选中装备" in r and r.index("╭─ 选中装备") < r.find("╭─ 当前穿戴")
                  for r in screen)
          and all(text in selected for text in (
              "测试好", "品质 传说", "ilvl 5", "攻击 +111", "[稀有] 攻击 +6",
              "[普通] 攻速 +1.2%", "[传说] 全能吸血 +3.2%", "[精良] 暴击率 +1.2%"))
          and all(text in worn for text in ("已穿长兵", "攻击 +120", "[史诗] 全能吸血 +2.7%")))
    check(size + "背包装备与词条分别用自己的品质色",
          t.fg_at("测试好", after="[ 0] ") == legendary_fg
          and t.fg_at("传说", after="品质 ") == legendary_fg
          and t.fg_at("攻击 +6", after="[稀有] ") == "blue"
          and t.fg_at("攻速 +1.2%", after="[普通] ") == common_fg
          and t.fg_at("暴击率 +1.2%", after="[精良] ") == "green"
          and t.fg_at("全能吸血 +3.2%", after="[传说] ") == legendary_fg
          and t.fg_at("攻击 +111") == "default")
    check(size + "同品质同值的重复攻击词条保留两行",
          selected.count("[稀有] 攻击 +6") == 2 and worn.count("[稀有] 攻击 +6") == 1)
    check(size + "高评分物品仍是编号 0，详情显示负战力收益",
          any("[ 0] 测试好" in r for r in screen)
          and "换上武器：战力 -" in selected)
    raw += t.send(b"j", 0.3)
    scrolled, scrolled_worn = comparison_text(t.rows())
    reached_tail = ("来源：2-3 瀑布台" in scrolled and "[普通] 攻击 +3" in scrolled_worn
                    and any("▶ [ 0] 测试好" in r for r in t.rows()))
    raw += t.send(b"k", 0.3)
    check(size + "对照详情可滚动至末尾，选中编号不变且能回顶",
          reached_tail and "测试好" in comparison_text(t.rows())[0])
    raw += t.send(b"w", 0.35)
    refused_in_bag = any("没有更好的装备" in r for r in t.rows())
    raw += t.send(b"\x1b[B", 0.35)
    selected, worn = comparison_text(t.rows())
    check(size + "切换背包物品只刷新相应对照",
          "攻击 +10" in selected and "来源：2-3 瀑布台" not in selected
          and "[稀有] 攻击 +6" not in selected and "攻击 +120" in worn)
    raw += t.send(b"\x1b[B", 0.35)
    screen = t.rows()
    selected, worn = comparison_text(screen)
    check(size + "戒指对照使用回车将替换的戒指槽",
          any("当前穿戴 · 戒指2" in r for r in screen)
          and "背包戒" in selected and "右佩戒" in worn and "左佩戒" not in worn)
    indexes = [int(n) for n in re.findall(r"\[\s*(\d+)\]", "\n".join(screen))]
    raw += t.send(b"\x1b[C", 0.35)
    page_two = "\n".join(t.rows())
    check(size + "背包翻页保留全局编号",
          bool(indexes) and "第 2/" in page_two and "[%2d]" % (max(indexes) + 1) in page_two)
    raw += t.send(b"q", 0.3)
    raw += t.send(b"wearbest\r", 0.35)
    check(size + "背包 w 与 wearbest 都不换高评分的退步装备",
          refused_in_bag and any("没有更好的装备了" in r for r in t.rows()))

    raw += t.send(b"skills\r", 0.5)
    first_skill = t.rows()
    raw += t.send(b"\x1b[B", 0.35)
    txt = "\n".join(t.rows())
    check(size + "主动详情讲清战势消耗与洞明触发",
          layout_ok(first_skill, "技能详情", "● 开锋式", wide)
          and "消耗 30 点战势" in txt and "洞明时追加 50%" in txt)
    raw += t.send(b"\x1b[A", 0.35)
    raw += t.send(b"\x1b[A", 0.35)
    txt = "\n".join(t.rows())
    check(size + "未学被动展示触发效果及门槛",
          "显妄额外降低 1 个百分点" in txt and "延长 0.5 秒" in txt
          and "解锁：角色 Lv30" in txt and "消耗 30 点战势" not in txt)
    raw += t.send(b"q", 0.3)
    screen = t.rows()
    plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw.decode("utf-8", "replace"))
    overflow = [r for r in plain.splitlines() if vw(r) >= width]
    check(size + "菜单不折行，退出无残字并回到提示符",
          not overflow and any(r.rstrip().endswith(">") for r in screen)
          and not any("╭─ 选中装备" in r or "╭─ 当前穿戴" in r or "技能详情" in r for r in screen),
          overflow[:1])

    t.send(b"setting\r", 0.3)
    t.send(b"1", 0.3)
    plain_bag = t.send(b"b\r", 0.4)
    default_text = (t.fg_at("测试好", after="│ ") == "default"
                    and t.fg_at("攻速 +1.2%", after="[普通] ") == "default")
    t.send(b"q", 0.25)
    plain_log = t.send(b"farm 1\r", 1.5)
    check(size + "选择朴素后装备、战斗日志与底栏不再发颜色码",
          default_text and not re.search(rb"\x1b\[[0-9;]*m", plain_bag + plain_log)
          and any("生命" in r for r in t.rows()[-2:]))
    check(size + "实战日志显示吸血回复", bool(re.search(r"吸血 \+[1-9]\d*", "".join(t.rows()))))
    t.send(b"\x03", 0.4)
    t.close()

    t = VTerm(rows=height, cols=width, color_term=color_term)
    t.send(b"1\r", 0.35)
    t.send(b"g\r", 0.35)
    persisted = t.fg_at("已穿长兵", after="│ ") == "default"
    t.send(b"q", 0.25)
    t.send(b"setting\r", 0.3)
    t.send(b"2", 0.3)
    t.send(b"g\r", 0.35)
    check(size + "重启保留朴素设置，切回色彩立即恢复品质色",
          persisted and t.fg_at("已穿长兵", after="│ ") == legendary_fg)
    t.send(b"q", 0.25)
    t.close()

print("=== 屏幕级：NPC、法宝合成与乾坤炉 ===")
from zdzm.core import drop, gear, raid, workshop
from zdzm.core.rng import Rng
from zdzm.data import artifacts as A


for width, height in ((100, 30), (60, 26)):
    size = "%d×%d " % (width, height)
    p = make_player("C01", 15)
    p.update(char_id="workshop", gold=60000, materials={A.TIDE_DUST: 20, gear.MAT_ADVANCE: 8})
    old_seal = {"key": A.TIDE_SEAL, "growth": {"element": "火", "level": 4, "growth": 16}}
    p.update(artifacts=[old_seal], active_artifact=0)
    rng = Rng(402)
    parts = [drop.make_item("HG_DROP_DRAGON_OLD", 12, rng, named=(*piece, 3))
             for piece in (*A.DRAGON_PIECES, A.DRAGON_PIECES[0], A.DRAGON_PIECES[0])]
    p["bag"] = parts[:2] + parts[3:]
    p["equipped"] = {"weapon": mkitem("before_forge", "炉前长兵", 1, 48), "body": parts[2]}
    storage.save(p)
    t = VTerm(rows=height, cols=width)
    t.send(b"1\r", 0.3)
    trace = bytearray()

    def drive(*keys):
        for key in keys:
            trace.extend(t.send(key, 0.16))
        return "\n".join(t.rows())

    down = b"\x1b[B"
    enter = b"\r"
    gear_txt = drive(b"g\r", down, down, b"u")
    check(size + "g 可脱下装备供合成，不丢原件",
          "护甲  （空）" in gear_txt and "已脱下 玄武甲" in gear_txt
          and any(it["name"] == "玄武甲" for it in storage.load("workshop")["bag"]))
    roster = drive(b"q", b"npc\r")
    functions = drive(enter)
    recipe = drive(enter)
    drive(b"n")
    canceled = storage.load("workshop")
    check(size + "多宝道人功能替换 NPC 列表，预览五件及费用且取消不掉料",
          "NPC 列表" in roster and "多宝道人" in roster and "太上乾坤炉" in roster
          and "NPC 列表" not in functions and "合成法宝" in functions and "升级法宝" in functions
          and all(name in recipe for _, name, _ in A.DRAGON_PIECES)
          and "金币：需 1200" in recipe and "法宝灵尘：需 8" in recipe
          and "已取消" in "\n".join(t.rows()) and canceled["gold"] == 60000
          and canceled["materials"][A.TIDE_DUST] == 20
          and canceled["artifacts"] == [old_seal] and len(canceled["bag"]) == len(parts))
    drive(enter, b"y", down, enter, down, enter, b"y", b"q", b"q")
    art = drive(b"art\r", down)
    up = drive(b"u")
    after = drive(b"y")
    check(size + "多宝升级和 art 的 u 使用同一份法宝等级、相性和费用",
          "品阶：传说" in art and "Lv2/12" in art and " u 升级" in art
          and "● [0] 定潮玄印 火相 Lv4 1.6" in art and "○ [1] 定潮玄印" in art
          and "Lv2 → Lv3" in up and "金币：需 225" in up
          and "Lv3/12" in after and "成长" in after)
    drive(enter)
    swapped = storage.load("workshop")
    direct = drive(b"q", b"art 0\r")
    check(size + "重复合成保留旧件，编号切换和升级精确作用于独立实例",
          swapped["active_artifact"] == 1 and swapped["artifacts"][0] == old_seal
          and swapped["artifacts"][1]["growth"]["level"] == 3 and "已切换到 [0]" in direct)
    furnace = drive(b"npc\r", down, enter)
    equip_ops = drive(enter)
    drive(enter, enter, b"y", down, enter, enter, b"y", b"3", enter, b"y", b"q")
    materials = drive(down, enter)
    drive(enter, b"y", b"q", b"q")
    saved = storage.load("workshop")
    check(size + "乾坤炉实际强化、升阶、合成装备并炼出高阶材料",
          "NPC 列表" not in furnace and "装备" in furnace and "材料" in furnace
          and all(s in equip_ops for s in ("强化", "升阶", "合成装备"))
          and "合成海眼定纹" in materials
          and saved["equipped"]["weapon"]["plus"] == 1
          and saved["equipped"]["weapon"]["quality"] == 2
          and any(it["name"] == "龙纹·青龙刀" and it["quality"] == 4 for it in saved["bag"])
          and saved["materials"] == {A.TIDE_DUST: 7, gear.MAT_ADVANCE: 3, A.TIDE_CORE: 1}
          and saved["gold"] == 56745)
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", trace.decode("utf-8", "replace"))
    overflow = [r for r in text.splitlines() if vw(r) >= width]
    screen = t.rows()
    check(size + "NPC 与法宝菜单不折行，返回提示符无残留",
          not overflow and any(r.rstrip().endswith(">") for r in screen)
          and not any("◆ NPC 列表" in r or "法宝详情" in r for r in screen), overflow[:1])
    t.close()

print("=== 屏幕级：推图重开和牛魔奖励 ===")
for width, height in ((100, 30), (60, 26)):
    size = "%d×%d " % (width, height)
    p = make_player()
    p.update(char_id="push_screen", stage="6-3", mode="push")
    storage.save(p)
    t = VTerm(rows=height, cols=width, speed=32)
    t.send(b"1\r", 0.3)
    output = t.send(b"push\r", 1.8).decode("utf-8", "replace")
    t.send(b"\x03", 0.28)
    check(size + "死亡日志报出失败关和回退关，回到区域入口",
          "返回区域入口 6-1（失败于 6-3）" in output
          and storage.load("push_screen")["stage"] == "6-1"
          and any(line.rstrip().endswith(">") for line in t.rows()))
    t.close()

    p = make_player("C01", 20)
    p.update(char_id="ox_screen", pity={raid.PITY_POOL: 5})
    p["equipped"]["weapon"] = mkitem("ox_weapon", "测试武器", 4, 30000)
    storage.save(p)
    t = VTerm(rows=height, cols=width, speed=32)
    t.send(b"1\r", 0.3)
    t.send(b"enter\r", 0.2)
    for key in (b"\r", b"2", b"2"):
        t.send(key, 0.2)
    t.feed(1.2)
    award = "\n".join(t.rows())
    t.send(b"art\r", 0.2)
    screen = "\n".join(t.rows())
    t.send(b"\r", 0.2)
    worn = storage.load("ox_screen")
    check(size + "牛魔结算完整显示固定包和保底，劫核可在法宝页穿戴",
          all(s in award for s in ("金币 +120", "进阶材料 +2", "团队本代币 +1", "保底获得：熔脉劫核"))
          and "熔脉劫核" in screen and "暂不可培养" in screen and "洞明伤害 +12%" in screen
          and worn["raid_marks"] == 1 and worn["active_artifact"] == 0
          and worn["artifacts"] == [{"key": A.FLAME_CORE}])
    t.send(b"q", 0.2)
    t.close()

print("=== 屏幕级：背包分解 ===")
for width, height in ((100, 30), (60, 26)):
    size = "%d×%d " % (width, height)
    p = make_player()
    dragon = dict(mkitem("dragon", "青龙刀", 3, 100), ilvl=12,
                  item_key=A.DRAGON_PIECES[0][0])
    tempered = dict(mkitem("tempered", "强化长兵", 4, 180), ilvl=16, plus=2)
    locked = dict(mkitem("locked", "锁住的戒指", 4, 6), slot="ring", main="crit", locked=True)
    scraps = [dict(mkitem(f"boots{i}", f"布靴{i}", 0, 1), slot="boots", main="def")
              for i in range(9)]
    p.update(char_id="salvage", gold=500, bag=[dragon, tempered, locked, *scraps],
             materials={A.TIDE_DUST: 5, workshop.MAT_IRON: 3})
    p["equipped"]["weapon"] = mkitem("worn", "已穿长兵", 2, 50)
    storage.save(p)
    t = VTerm(rows=height, cols=width)
    t.send(b"1\r", 0.3)
    raw = t.send(b"b\r", 0.3)
    bag = t.rows()
    sell_row = next((i for i, ln in enumerate(bag) if "[a]全卖" in ln), -1)
    raw += t.send(b"v", 0.2)
    preview = "\n".join(t.rows())
    raw += t.send(b"\r", 0.2)
    canceled = "\n".join(t.rows())
    check(size + "分解入口在出售下方，批量先显示产出，回车默认取消",
          0 <= sell_row < height - 1 and "[d]分解 [v]批量分解" in bag[sell_row + 1]
          and "法宝灵尘 5" in bag[sell_row + 1]
          and all(s in preview for s in ("分解背包 10 件", "法宝合成原件也会被分解",
                                         "精铁 +6", "灵绸 +18", "法宝灵尘 +1", "不可撤销"))
          and "已取消" in canceled and "12/100 格" in canceled
          and storage.load("salvage")["materials"] == p["materials"])
    raw += t.send(b"v", 0.2)
    raw += t.send(b"y", 0.2)
    saved = storage.load("salvage")
    check(size + "批量分解横跨背包分页，保留锁件和强化件，产出立即存档",
          saved["bag"] == [tempered, locked] and saved["equipped"] == p["equipped"]
          and saved["gold"] == 500 and saved["materials"] ==
          {A.TIDE_DUST: 6, workshop.MAT_IRON: 9, workshop.MAT_SILK: 18})
    raw += t.send(b"d", 0.2)
    preview = "\n".join(t.rows())
    raw += t.send(b"y", 0.2)
    saved = storage.load("salvage")
    check(size + "单拆可确认消耗强化传说，获得两份灵尘",
          all(s in preview for s in ("强化长兵", "强化 +2", "精铁 +8", "法宝灵尘 +2"))
          and saved["bag"] == [locked] and saved["materials"] ==
          {A.TIDE_DUST: 8, workshop.MAT_IRON: 17, workshop.MAT_SILK: 18})
    blocked = t.send(b"d", 0.2) + t.send(b"v", 0.2)
    raw += blocked + t.send(b"q", 0.2)
    notice = blocked.decode("utf-8", "replace")
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw.decode("utf-8", "replace"))
    overflow = [ln for ln in text.splitlines() if vw(ln) >= width]
    screen = t.rows()
    check(size + "锁件不进确认，分解和退出不折行、不残留背包",
          "先按 l 解锁" in notice and "没有可批量分解的装备" in notice
          and "确认分解" not in notice and not overflow
          and any(ln.rstrip().endswith(">") for ln in screen)
          and not any("◆ 背包" in ln for ln in screen), overflow[:1])
    t.close()

print("=== 屏幕级：farm 只刷整区 ===")
for width, height in ((100, 30), (60, 26)):
    p = make_player("C01", 20)
    p.update(char_id="farm_screen", stage="2-3", mode="town")
    p["equipped"]["weapon"] = mkitem("farm_weapon", "测试武器", 4, 30000)
    storage.save(p)
    t = VTerm(rows=height, cols=width, speed=32)
    t.send(b"1\r", 0.3)
    invalid = t.send(b"farm 1-9\r", 0.2).decode("utf-8", "replace")
    output = t.send(b"farm 1-3\r", 2.7).decode("utf-8", "replace")
    t.send(b"\x03", 0.27)
    saved = storage.load("farm_screen")
    route = [output.find(s) for s in ("1-1 → 1-3", "下一阶段 1-2", "下一阶段 1-3", "3 阶段全部完成")]
    check(f"{width}×{height} farm 1-3 从 1-1 打完三关才计一轮，非法关卡不开始战斗",
          "无法识别区域或关卡：1-9" in invalid
          and 0 <= route[0] < route[1] < route[2] < route[3]
          and any(line.rstrip().endswith(">") for line in t.rows())
          and saved["region_clears"].get("MOUNTAIN", 0) >= 1, route)
    check_help(t, f"{width}×{height} ")
    t.close()

print("=== 屏幕级：白虎杖职业限制 ===")
for width, height in ((100, 30), (60, 26)):
    p = make_player("C01", 12)
    p.update(char_id="staff_screen", mode="town")
    p["equipped"]["weapon"] = mkitem("monkey_weapon", "在用长兵", 0, 10)
    staff = drop.make_item("HG_DROP_DRAGON_OLD", 12, Rng(23), named=(*A.DRAGON_PIECES[1], 3))
    staff["affixes"][0] = {"stat": "matk", "quality": 2, "value": 12}
    p["bag"] = [staff]
    storage.save(p)
    t = VTerm(rows=height, cols=width)
    t.send(b"1\r", 0.3)
    t.send(b"b\r", 0.25)
    selected, worn = comparison_text(t.rows())
    t.send(b"jjj", 0.25)
    affixes, _ = comparison_text(t.rows())
    blocked = t.send(b"\r", 0.25).decode("utf-8", "replace")
    best = t.send(b"w", 0.25).decode("utf-8", "replace")
    t.send(b"q", 0.2)
    command = t.send(b"equip 0\r", 0.25).decode("utf-8", "replace")
    t.send(b"wearbest\r", 0.25)
    t.send(b"g\r", 0.25)
    gear_rows = "\n".join(t.rows())
    t.send(b"q", 0.2)
    t.close()
    saved = storage.load("staff_screen")
    check(f"{width}×{height} 白虎杖显示法攻、专属和当前武器，破妄无法换上",
          "仅持明可穿戴" in selected and "法术攻击 +" in selected
          and "在用长兵" in worn and "[稀有] 法术攻击 +12" in affixes
          and "仅持明可穿戴" in blocked and "仅持明可穿戴" in command
          and "没有更好的装备" in best and "在用长兵" in gear_rows
          and saved["equipped"]["weapon"]["instance_id"] == "monkey_weapon"
          and saved["bag"] == [staff])

print()
print("=" * 60)
print("通过 %d / 失败 %d" % (PASS, FAIL))
for p in PROBLEMS:
    print("  - " + p)
sys.exit(1 if FAIL else 0)
