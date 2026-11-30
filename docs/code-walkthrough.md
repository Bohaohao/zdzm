# 代码走读：一次击杀，从按键到日志

> 给第一次读这个仓库的人。按**真实调用链**走，每个节点给「文件:行号 + 一句话职责」。
> 读完你应该能自己回答三个问题：改伤害去哪、改掉落去哪、日志为什么长这样。
>
> 行号基准：`main@5fdbc2d`（v0.4.0）。代码改动后行号会漂，用 `grep -n "def 函数名"` 重新定位，
> 本文每个节点都写了函数名，就是为这个准备的。

---

## 0. 三条主链，先建立地图

这个项目只有三条链，其余都是枝叶：

```
① 入口链   main → load_or_new → Campaign        「读档，造出一个世界」
② 战斗链   run_realtime → Campaign.run → Battle.run → Timeline   「推进时间，处理事件」
③ 回调链   Battle._kill → Campaign.on_kill → drop.roll → BattleLogger   「事情发生了，谁负责记账」
```

分别对应三个问题：**状态从哪来、时间怎么走、结果怎么落**。

---

## 1. 入口链：从敲 `zdzm` 到出现提示符

```
zdzm/__main__.py
└── cli.main()                                    cli.py:1621
    ├─ argparse（--new / --no-color / --speed）    1623
    ├─ _t.set_color(False)                       1632   ← --no-color 在这里生效
    ├─ load_or_new(args)                          1640
    │   ├─ storage.list_saves()                   读档列表
    │   ├─ create_character()            cli.py:1207   建号（4 职业选 1、昵称）
    │   └─ return (p, data)                       玩家 dict + 存档原始数据
    ├─ Campaign(p, Rng(...), mode, stage,
    │           log_kill=logger.kill,
    │           say=logger.say,
    │           on_event=logger.event)           1651
    └─ while True: input → 命令分发               1671
```

**要记住的一件事**：`Campaign` 是唯一同时持有「玩家 / 当前战斗 / 挂机模式」的对象。
REPL 循环本身不存状态，它只负责解析命令、调用 `camp.xxx()`。所以"状态在哪"的答案永远是 `camp`。

`BattleLogger` 用 `ref = [None]` 的写法（1648）是因为它需要反向拿到 `camp`（日志要读波次、限时），
而 `camp` 又要 `logger` 作为回调——典型的环，用可变容器打破。

### 命令分发不是 if-elif 链

`main` 里是一串独立的 `if cmd in (...)`，每个都 `continue`（1690 起）。
这意味着**加命令只需要插一个 if 块**，不用改别处。想找某个命令的实现在哪，
`grep -n 'cmd == "strengthen"'` 比从头读快得多。

---

## 2. 战斗链：时间是怎么走的

```
run_realtime(camp, speed)                        cli.py:1601
└─ while not stop():
    ├─ dt = (now - last) * speed                 真实流逝 × 倍速
    ├─ camp.run(camp.t + dt)                      campaign.py:489
    │   └─ while self.t < until and 未暂停 and 不是城镇:
    │       ├─ battle.run(until)                  combat.py:61
    │       ├─ 副本超时？ → on_instance_fail()     campaign.py:396
    │       ├─ battle.cleared？ → on_stage_clear() campaign.py:301
    │       ├─ 玩家死了？ → on_death()             campaign.py:442
    │       └─ 否则 break
    └─ hud.tick()                                 刷新底部两行
```

`Battle.run` 是纯事件循环，**它自己不看真实时间**：

```python
# combat.py:61
while not self.tl.empty() and not self.over:
    if self.tl.peek_time() > until:   # 超出本次预算，停
        break
    kind, kw = self.tl.pop()          # 取最早事件
    getattr(self, "_on_" + kind)(**kw)  # 分发到 _on_ready / _on_attack / ...
```

所以 `--speed 4` 不需要改战斗逻辑，只是把"每帧推进多少游戏秒"乘以 4。
**事件名和处理器方法名是绑定的**：事件 `"ready"` → `_on_ready`。加事件类型 = 加事件 + 加同名方法。

`Timeline` 是个堆（`timeline.py:13`），`push(t, kind)` 按绝对时间排，`push_delay` 是相对时间。

---

## 3. 核心：一次击杀的完整链路

这是本文的重点。假设玩家普攻打死了一只山猴，按时间顺序：

| # | 位置 | 做了什么 |
|---:|---|---|
| 1 | `combat.py:65` | `Timeline` 弹出最早事件 `ready` |
| 2 | `combat.py:73` `_on_ready` | 判断是谁的回合：玩家 → `_player_act`，怪 → `_monster_act` |
| 3 | `combat.py:120` `_player_act` | 先结算回春（每 5 秒），再问 AI |
| 4 | `combat.py:143` | `self.ai.choose(self, p)` 返回技能键或 None |
| 5 | `combat.py:149` `_start_skill` | 有读条 → 排 `cast_done`；瞬发 → 直接结算 |
| 6 | `combat.py:162` `_do_normal` | 没技能就普攻（含连段） |
| 7 | `combat.py:399` `_deal_damage` | **伤害公式全在这里**（399–433） |
| 8 | `combat.py:435` `_kill` | `hp<=0` 后进来：`alive=False`、计数 +1、`_emit("kill")` |
| 9 | `combat.py:440` | `self.on_kill(m)` → 回到 `Campaign` |
| 10 | `campaign.py:199` `on_kill` | 记账：区域击杀数、BOSS 数、收集检查 |
| 11 | `campaign.py:211` | 掷金币 → 加钱 |
| 12 | `campaign.py:213` | `gain_xp()` → 可能升级 / 满级折金 |
| 13 | `campaign.py:219` | `drop.roll(...)` → 返回 `(settlements, receipts)` |
| 14 | `campaign.py:235` | `gear.try_equip()` 逐件比较战力：更好就换上，旧的进包 |
| 15 | `campaign.py:241` | 没换上 → `put_bag()`（满 100 格自动卖） |
| 16 | `campaign.py:243` | `self.log_kill(mon, gold, settlements)` → 就是第 9 步传进来的 `logger.kill` |
| 17 | `cli.py:1024` `BattleLogger.kill` | 把这一堆数字渲染成屏幕上那一行 |
| 18 | `combat.py:443` | `push_delay(RESPAWN_DELAY, "spawn")` → 排下一只 |
| 19 | `combat.py:111` `_on_spawn` → `campaign.py:147` `spawn` | 按 `waves[wave][idx]` 取下一只怪 |

### 三个容易踩的点

**① 掉落不是"杀死就进包"，中间有三道关**

```
on_kill → drop.roll 产出 settlement（四字段：品质/稀有资格/保底/归属）
        → try_equip 先比战力，能换就换
        → 换不下来的才 put_bag
```

所以"打到了却没在包里"多半是**已经穿上了**（旧装备被换进包）。日志里 `[换上]` / `[入包]` 就是区分这个的。

**② 副本里不掉落**

`campaign.py:215`：`mode == "instance"` 时 `settlements = []`，掉落统一攒到通关结算
（`on_instance_clear`，357）。所以在副本里杀怪看不到掉落行，是设计不是 bug。

**③ 怪是"排"出来的，不是"循环"出来的**

`_kill` 末尾排一个 `spawn` 事件，`_on_spawn`（111）再调 `Campaign.spawn()` 取下一只。
`spawn()` 里维护 `wave` / `idx` 两个游标，取完所有波次返回 `None`。
`None` 一路传到 `combat.py:477 _spawn`：`monster=None` 且 `cleared=True`，
`_on_spawn` 发现没有怪就不再排 `ready` 事件 —— 事件堆空了，战斗自然停下。
**这就是"清关"的判定方式**：不是数杀了几只，是 `spawn` 返回了 `None`。

---

## 4. 战斗结束的三个分支

都从 `Campaign.run`（489）里分流：

| 分支 | 条件 | 去处 | 结果 |
|---|---|---|---|
| 清关 | `battle.cleared` | `campaign.py:301` `on_stage_clear` | push 推下一关 / farm 重开 / 篇章末转城镇 |
| 死亡 | `not p["alive"]` | `campaign.py:442` `on_death` | 扣 5% 金与经验 → 复活；连死 5 次暂停 |
| 超时 | 副本且 `now - t0 >= limit` | `campaign.py:396` `on_instance_fail` | 判失败、清 `instance`、回城镇 |

`on_stage_clear` 是最长的一个（301–356），因为它要判断四件事：
是否首通（发奖励）、是否篇章末（转城镇）、当前是 push 还是 farm（决定去下一关还是重开）、
要不要落盘（`save_now`）。

> 这里有个历史坑：早期版本"篇章末自动转 farm"，被判定为系统替玩家做决定，已改成**停在城镇**。
> DESIGN §13.4 第 24 条专门写了这条，别改回去。

---

## 5. 存档链：什么时候写、写了什么

```
Campaign.save_now()                 campaign.py:246
└─ storage.save(p, self)            storage.py:78
    ├─ serialize(p, campaign)        storage.py:62   ← PERSIST 白名单在这里
    ├─ 写 .tmp
    └─ os.replace(.tmp, 正式文件)                     ← 原子替换，断电不留半截档
```

读档是反向：

```
storage.load(char_id)               storage.py:91
└─ apply(p, data)                   storage.py:148
    └─ 按 DEFAULTS 逐字段兜底                        ← 老存档缺字段也不会 KeyError
```

**两条铁律**（DESIGN §13.2）：

1. 新增玩家字段 → `PERSIST` 和 `DEFAULTS` **两处都要加**，只加一处就是"这次有、下次没"。
2. 运行态不落盘。`SAFE_MODES` 只允许 `push/farm/stage_loop/town`，`instance`/`region` 读档时归一化成 `town`。
   所以副本打到一半退出，重开在城镇——这是设计。

`save_now` 的调用点很密（`grep -n "save_now()" zdzm/`，二十多处），原则是
**"玩家看得见的状态一变就落盘"**：升级、换装、买卖、通关、死亡、技能加点。

---

## 6. UI 层：一次按键怎么不把屏幕搞乱

```
menu.menu(title, options)           menu.py:190
├─ begin()      记下起始行，接管计数        menu.py:150
├─ 循环：_read_key() → 重绘
└─ settle() / clear_menu()   回到起始行，清零行数   menu.py:163 / 175
```

按键读取在 `menu.py:58 _read_key_unix`：`os.read(fd, 1)` 读一个字节，
再用 `select` 等 60ms —— 等到后续字节就是方向键序列（`\x1b[A`），等不到就是单独一个 Esc。

**为什么不写死菜单高度**：终端尺寸、窗口滚动、日志多少都会变，
写死就必然出现"退出后重影"或"吃掉一行日志"。现在的做法是记实际打印了多少行，退出时按这个数回退。

战斗 HUD（`cli.py:1476 Hud`）用的是另一套：ANSI 滚动区把日志限制在 `1..rows-2`，
最下两行常驻。它在 `start()` 里先 `clear_screen()` 再定日志起点——
**不清屏就会在最后一行留半截残字**，这是踩过的坑。

---

## 7. 建议的阅读顺序

按这个顺序读，大约 2–3 小时能通：

| 顺序 | 读什么 | 为什么 |
|---:|---|---|
| 1 | `data/zones.py` | 数据最直观：18 关长什么样、每关几波什么怪 |
| 2 | `data/classes.py` + `data/skills.py` | 一个职业的资源循环和 8 个技能 |
| 3 | `core/timeline.py`（40 行） | 整个 DES 的地基，读完就懂"时间"怎么来的 |
| 4 | `core/combat.py:61 run` + `_on_ready` + `_deal_damage` | 一条主链，其余 `_on_*` 用到再查 |
| 5 | `core/campaign.py:489 run` + `199 on_kill` + `301 on_stage_clear` | 战斗之外的那层"世界规则" |
| 6 | `core/storage.py`（168 行） | 存档白名单 + 兜底，读完全局就闭环了 |
| 7 | `cli.py` 的 `main` + 命令分发 | **最后读**。前面都懂了，这里只是"胶水" |

`cli.py` 有 2000 行，但真正需要精读的只有 `main`（1621–2070，含命令分发）、
`BattleLogger`（982–1183）、`Hud`（1476–1600）。面板函数（`show_*`）用的时候再翻。

---

## 8. 改动落点速查（函数级）

| 想改 | 具体函数 | 连带要改 |
|---|---|---|
| 伤害公式 | `combat._deal_damage` 399 | 加数值用例到 `dev_selftest` |
| 技能效果 | `combat._resolve_skill` 196 + `data/skills.py` | 同上 |
| AI 选技能 | `core/ai.py` | 跑 `dev_app.py` 看 60 秒循环 |
| 掉落概率/品质 | `core/drop.py:100 roll` | `dev_selftest` 掉落章节 |
| 关卡/怪物 | `data/zones.py`、`monsters.py` | 改完跑 selftest（关卡数有断言） |
| 清关奖励/推进 | `campaign.on_stage_clear` 301 | 文档 §6.3 |
| 死亡惩罚 | `campaign.on_death` 442 | 文档 §13.4 第 21 条 |
| 存档字段 | `storage.PERSIST` 20 + `DEFAULTS` 34 | 两处都要，跑存档往返用例 |
| 日志格式 | `BattleLogger.kill` 1024 / `say` 1048 | 屏幕级用例 |
| 菜单/按键 | `ui/menu.py` | **必须**加 60×26 用例 |
| 面板排版 | `cli.py` 的 `panel` 80 / `show_*` | 100×30 与 60×26 都看 |

---

## 9. 一句话

**读代码的顺序应该是"数据 → 时间 → 战斗 → 世界 → 存档 → 胶水"，而不是从上到下翻文件。**
`cli.py` 最像"主程序"，但它恰恰是最后才需要精读的那一层。
