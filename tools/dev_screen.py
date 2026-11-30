# -*- coding: utf-8 -*-
"""屏幕级验证：用 pyte 模拟真实终端，检查菜单贴底/无乱码/无交错。

用法：python3 tools/dev_screen.py
"""
import os
import sys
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
    def __init__(self, rows=ROWS, cols=COLS):
        self.rows_n, self.cols_n = rows, cols
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream()
        self.stream.attach(self.screen)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(ROOT)
            os.execvp("python3", ["python3", "-m", "zdzm", "--no-color"])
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

    def nonempty(self):
        return [(i + 1, r.rstrip()) for i, r in enumerate(self.rows()) if r.strip()]

    def close(self):
        try:
            self.send(b"quit\r", 0.3)
            os.close(self.fd)
            os.waitpid(self.pid, 0)
        except Exception:
            pass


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
    sep_rows = [n for n, r in ne if "──────" in r]
    idx_item = max([n for n, r in ne if "[ 0]" in r or "（空）" in r] or [0])
    sep_after = [n for n in sep_rows if n > idx_item]
    check("菜单无多余空行", bool(sep_after) and min(sep_after) - idx_item <= 2,
          "间隔 %s" % (min(sep_after) - idx_item if sep_after else "?"))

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
check("背包 [0] 是评分最高的那件", "[ 0]" in rows_txt and "测试好" in rows_txt, "")
t.send(b"q", 0.4)
t.send(b"equip 0\r", 0.6)
t.send(b"g\r", 0.6)
geartxt = "\n".join(t.rows())
check("equip 0 与面板编号一致", "测试好" in geartxt and "测试差" not in geartxt, "")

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
print("=== 屏幕级：60x26 窄屏 ===")
t = VTerm(rows=26, cols=60)
t.send(b"1\r", 0.6)
t.send(b"sk\r", 0.8)
lines = [r.rstrip() for r in t.rows() if r.strip()]
over = [r for r in lines if len(r) > 60]
dup = sum(1 for r in lines if "技能加点" in r)
check("窄屏技能页不超宽", not over, over[:1])
check("窄屏标题不重复", dup == 1, "标题 %d 次" % dup)
check("窄屏无孤立边框", not any(r.strip() in ("│", "|") for r in lines), "")
t.send(b"q", 0.4)

t.send(b"b\r", 0.9)
lines = [r.rstrip() for r in t.rows() if r.strip()]
over = [r for r in lines if len(r) > 60]
check("窄屏背包不超宽", not over, over[:1])
check("背包详情行有 ilvl", any("ilvl" in r for r in lines) or any("（空）" in r for r in lines),
      [r.strip() for r in lines if "ilvl" in r][:1])
t.send(b"q", 0.4)
t.close()

print()
print("=" * 60)
print("通过 %d / 失败 %d" % (PASS, FAIL))
for p in PROBLEMS:
    print("  - " + p)
sys.exit(1 if FAIL else 0)
