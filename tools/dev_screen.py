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

try:
    import pyte
except ImportError:
    print("需要 pyte: pip install pyte")
    sys.exit(2)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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
    def __init__(self):
        self.screen = pyte.Screen(COLS, ROWS)
        self.stream = pyte.ByteStream()
        self.stream.attach(self.screen)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(ROOT)
            os.execvp("python3", ["python3", "-m", "zdzm", "--no-color"])
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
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
    check("菜单贴底", last >= ROWS - 2, "最后非空行 %d/%d" % (last, ROWS))
    start = min(menu_rows)
    # 菜单区域内不应有装备面板残留
    overlap = [r for n, r in ne if n >= start and "│" in r and ("戒指" in r or "护腕" in r)]
    check("菜单无装备残留交错", not overlap, "; ".join(overlap[:2]))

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
print("=" * 60)
print("通过 %d / 失败 %d" % (PASS, FAIL))
for p in PROBLEMS:
    print("  - " + p)
sys.exit(1 if FAIL else 0)
