# -*- coding: utf-8 -*-
"""终端选择菜单：方向键移动，回车确认，q / Esc 返回上级。

非交互环境（管道/重定向）自动降级为数字输入。

渲染约定（全项目统一）：
    begin()   -> 退掉上一次的菜单区，开始统计行数
    print ... -> 只输出，不做任何光标定位
    settle()  -> 还原 stdout，记住这次真实打印了多少行

块高度由数据决定，调用方按终端行数自己截断；这里只保证
"退回去的行数 = 上次实际打印的行数"，绝不写死。
"""
import os
import sys

IS_WIN = (os.name == "nt")

from zdzm.ui import term as _t

CL = _t._CMAP
COLOR = _t.COLOR

# Esc 序列解析后多读到的字符，留给下一次 _read_key
_PENDING = []


def _c(t, k=None):
    return _t.c(_t.line(t) if not _t.USE_UNICODE else t, k)


_MENU_LINES = 0
_COUNTER = None


# ---------------------------------------------------------------- 按键
def _read_key():
    """读取一个按键，返回 up/down/left/right/enter/back/quit/数字/字母。"""
    if _PENDING:
        return _PENDING.pop(0)
    if IS_WIN:
        return _read_key_win()
    return _read_key_unix()


def _read_key_win():
    """Windows：msvcrt。方向键是两字节，前缀 \x00 或 \xe0。"""
    import msvcrt
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        ch2 = msvcrt.getwch()
        return {"H": "up", "P": "down", "K": "left", "M": "right"}.get(ch2)
    if ch == "\x1b":
        return "back"
    return _key_of(ch)


def _read_key_unix():
    """Unix/pty：raw 模式逐字节读，绕开 sys.stdin 的缓冲。

    单独按 Esc 不能阻塞等下两个字节——用 select 给 60ms 窗口：
    有后续字节才当方向键序列，没有就立刻返回 back。
    """
    import select
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        b = os.read(fd, 1)
        if not b:
            return None
        ch = b.decode("utf-8", "ignore")
        if ch != "\x1b":
            return _key_of(ch)
        r, _, _ = select.select([fd], [], [], 0.06)
        if not r:
            return "back"
        seq = os.read(fd, 2).decode("utf-8", "ignore")
        if seq in ("[A", "[B", "[C", "[D"):
            return {"[A": "up", "[B": "down", "[C": "right", "[D": "left"}[seq]
        if seq[:1] == "[" and seq[1:2].isdigit():
            # \x1b[5~ 之类：吃掉结尾的 ~，当作无名键
            r2, _, _ = select.select([fd], [], [], 0.02)
            if r2:
                os.read(fd, 1)
            return None
        # Esc 后面跟了普通字符：当作 back，字符留到下一次
        for extra in seq:
            k = _key_of(extra)
            if k:
                _PENDING.append(k)
        return "back"
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _key_of(ch):
    if ch in ("\r", "\n"):
        return "enter"
    if ch in ("q", "Q"):
        return "quit"
    if ch.isdigit():
        return ch
    if ch.isalpha():
        return ch.lower()
    return None


# ---------------------------------------------------------------- 行数自动计数
class _LineCounter:
    """透传到真 stdout，同时统计写入的换行数。"""

    def __init__(self, real):
        self._real = real
        self.lines = 0

    def write(self, text):
        self.lines += str(text).count("\n")
        return self._real.write(text)

    def flush(self):
        return self._real.flush()

    def isatty(self):
        return self._real.isatty()

    def fileno(self):
        return self._real.fileno()

    def writable(self):
        return True

    def __getattr__(self, name):
        return getattr(self._real, name)


def _rows():
    return _t.size()[1]


def _write(s):
    """绕过计数代理，直接对真实 stdout 写控制序列。"""
    out = _COUNTER._real if _COUNTER is not None else sys.stdout
    out.write(s)
    out.flush()


def begin():
    """开始一次渲染：先退掉上一次的菜单区，再开始计数。"""
    global _COUNTER, _MENU_LINES
    if _COUNTER is not None:
        settle()
    if _MENU_LINES > 0:
        up = min(_MENU_LINES, _rows() - 1)
        _write("\033[%dA\r\033[J" % up)
        _MENU_LINES = 0
    _COUNTER = _LineCounter(sys.stdout)
    sys.stdout = _COUNTER


def settle():
    """结束渲染，记住本次实际打印的行数。"""
    global _COUNTER, _MENU_LINES
    if _COUNTER is None:
        return 0
    n = _COUNTER.lines
    sys.stdout = _COUNTER._real
    _COUNTER = None
    _MENU_LINES = n
    return n


def clear_menu():
    """清除当前菜单区域，并复位行数。"""
    global _MENU_LINES
    if _MENU_LINES > 0:
        up = min(_MENU_LINES, _rows() - 1)
        _write("\033[%dA\r\033[J" % up)
    _MENU_LINES = 0


def capacity(rows_used):
    """列表区最多能放几行：整块必须留在屏幕内，否则回退会失效。"""
    return max(1, _rows() - rows_used - 1)


# ---------------------------------------------------------------- 通用菜单
def menu(title, options, subtitle=None, allow_back=True, max_rows=None):
    """options: [(label, value, note), ...]

    返回选中项的 value；返回上级返回 "back"；退出返回 None。
    """
    if not options:
        return None

    interactive = sys.stdin.isatty()

    if not interactive:
        # 降级：数字输入
        print("  " + _c(title, "cyan"))
        if subtitle:
            print("  " + _c(subtitle, "gray"))
        for i, (label, _v, note) in enumerate(options):
            print("   %s %s%s" % (_c("[%d]" % (i + 1), "gold"), label,
                                  _c("  " + note, "gray") if note else ""))
        if allow_back:
            print("   %s 返回" % _c("[0]", "gold"))
        try:
            raw = input(_c("  选择: ", "cyan")).strip()
        except EOFError:
            return None
        if not raw.isdigit():
            return "back"
        n = int(raw)
        if n == 0:
            return "back"
        if 1 <= n <= len(options):
            return options[n - 1][1]
        return "back"

    n = len(options)
    # 菜单本体占的行数：标题 + 副标题 + 选项 + 提示
    chrome = 1 + (1 if subtitle else 0) + 1
    limit = max_rows or capacity(chrome)
    view = min(n, max(1, limit))
    idx = 0
    top = 0

    clear_menu()
    while True:
        if idx < top:
            top = idx
        elif idx >= top + view:
            top = idx - view + 1
        top = max(0, min(top, n - view))

        begin()
        print("  " + _c("◆ " + title, "cyan"))
        if subtitle:
            print("  " + _c(subtitle, "gray"))
        for i in range(top, top + view):
            label, _v, note = options[i]
            if i == idx:
                line = "  %s %s" % (_c("▶", "gold"), _c(label, "bold"))
            else:
                line = "    %s" % label
            if note:
                line += "  " + _c(note, "gray")
            print(line)
        if view < n:
            tip = "  ↑↓ 选择 (%d/%d)" % (idx + 1, n)
        else:
            tip = "  ↑↓ 选择"
        tip += "   回车 确认"
        if allow_back:
            tip += "   Esc/q 返回"
        print(_c(tip, "gray"))
        settle()

        key = _read_key()
        if key == "up":
            idx = (idx - 1) % n
        elif key == "down":
            idx = (idx + 1) % n
        elif key == "enter":
            clear_menu()
            return options[idx][1]
        elif key in ("back", "quit"):
            clear_menu()
            return "back" if allow_back else None
        elif key and key.isdigit():
            d = int(key)
            if 1 <= d <= n:
                clear_menu()
                return options[d - 1][1]


def confirm(prompt, default=False):
    """菜单内联确认：只读一个键，y 确认，其它取消。返回 bool。

    必须在 settle() 之后调用（stdout 已还原），不会破坏菜单行数记账。
    """
    if not sys.stdin.isatty():
        try:
            raw = input(prompt + (" [Y/n] " if default else " [y/N] ")).strip().lower()
        except EOFError:
            return False
        return raw == "y" or (default and raw == "")
    _write("  " + _c(prompt, "yellow")
           + _c("  [Y/n] " if default else "  [y/N] ", "gray"))
    while True:
        k = _read_key()
        if k == "y":
            _write(_c("y", "green") + "\n")
            return True
        if k in ("enter", "back", "quit", "n") or (k and k.isdigit()):
            _write(_c("n", "gray") + "\n")
            return False
