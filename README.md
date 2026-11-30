# 造梦终端 · 破妄法门

终端挂机 RPG。花果山篇，6 个区域 18 关、2 个副本，Lv1–20。

## 安装

**macOS / Linux**

```bash
curl -fsSL https://raw.githubusercontent.com/Bohaohao/zdzm/main/install.sh | bash
```

**Windows（PowerShell）**

```powershell
irm https://raw.githubusercontent.com/Bohaohao/zdzm/main/install.ps1 | iex
```

需要 Python 3.9+，不需要管理员权限。Windows 更新时先退出游戏，再运行同一条 PowerShell 命令；角色存档和显示偏好会保留。

**手动安装（三平台通用）**

```bash
pipx install git+https://github.com/Bohaohao/zdzm.git
```

## 使用

```bash
zdzm              # 读档，没有存档就进创建界面
zdzm --new        # 强制新建角色
zdzm --speed 4    # 战斗倍速（默认 1，面板里会显示 ×4）
zdzm --no-color   # 关颜色（管道 / 日志 / 不支持 ANSI 的终端）
```

存档在 `~/.zdzm/`，纯本地，不联网。升级、通关、换装都会立刻自动存一次，
敲 `save` 会打印这次落盘的精确时间和文件路径。

## 战斗中

进副本会独占一屏：上面是滚动战斗日志，最下面两行是常驻底栏，显示
生命 / 战势（含洞明）/ 第几波 / 当前目标血量 / 副本剩余时间 / 金币。
主线、隐藏副本和整区循环每次从入口开始时满血，战势重置为 0；同一轮换关或换波不刷新。
按 Ctrl+C 停战，底栏会自动撤掉、滚动区复位，提示符紧接最后一行日志。

不是真终端、或窗口小于 44×12 时，底栏自动不启用，只输出纯日志。
想强制关掉底栏：`ZDZM_NO_HUD=1 zdzm`。

## 命令

```
status       角色面板
push         自动推图（到 6-4 篇章末停下，不自动跨篇）
farm 1-1     循环刷单关
farm 1-*     循环刷整个区域（也可写 farm MOUNTAIN）
enter        选区域 / 副本进入（只能从区域入口开始）
skills       技能详情、学习/升级（方向键选中，回车加点）
loadout      技能装配
bag / b      背包（选中看属性和词条、穿上 / 锁定 / 卖出）
gear / g     装备（选部位看属性、词条、套装与强化材料）
wearbest     一键换装（只换能提升战力的装备，背包也可按 w）
strengthen 武器   强化 +1（不碎不降）
advance 武器      进阶：品质 +1、ilvl +4
collect      收集进度
artifact     法宝
titles       称号
help / h     查看命令、详情操作与强化／进阶费用
setting      切换朴素模式 / 色彩模式（立即生效并记住）
clear        清屏
quit         存档退出
```

装备、背包和技能都用 ↑↓ 选择、Esc 或 q 返回。`b` 在列表下方左边显示选中装备、右边显示对应槽位当前穿戴；
`g` 只在列表下方显示选中槽位当前穿戴。详情放不下时按 `j` 向下、`k` 向上滚动。

从 `help` 可找到 `setting`。朴素模式用终端默认色；色彩模式沿用品质色、日志与底栏配色。
切换立即影响后续输出，重启仍记住；`--no-color` 和无色终端优先。

普通、精良、稀有、史诗、传说的新随机掉落分别有 0 / 2 / 3 / 4 / 5 条词条。
每条独立抽类型、品质和数值，同类可以重复并叠加；旧装备和固定首通套装不补掷。
平值攻击、物防、生命随掉落阶段成长；暴击率、攻速、全能吸血和减伤只按词条品质取值。
`g` 和 `b` 按装备及词条各自的品质着色：普通灰、精良绿、稀有蓝、史诗紫、传说金；关闭颜色仍显示品质文字。
词条穿上才生效。`status` 会标出全能吸血（8%）和装备减伤（10%）是否已满。
背包仍按单件评分编号，详情另显示换装后预计战力的变化；超过上限的词条不增加换装收益。
强化只加主属性，进阶保留已有词条。

强化和进阶不会随角色升级自动发生。`strengthen` 只花金币；`advance` 花金币和 3 个进阶材料，两者都要先确认。

连续死亡 5 次会自动暂停推图，回提示符等你决定——系统不会替你换关或降级。

## 开发 / 接手

- 设计纲要与实现铁律：[`DESIGN.md`](DESIGN.md)
- 交接说明（仓库结构、代码地图、已知缺口、第一周建议）：[`HANDOFF.md`](HANDOFF.md)
- 易用性走查记录（63 条，已全修）：[`docs/qa/qa-report-v0.4.md`](docs/qa/qa-report-v0.4.md)

改完代码跑三套测试，全绿再提交：

```bash
python3 tools/dev_selftest.py    # 逻辑 177 条
python3 tools/dev_smoke.py       # 交互 52 条
python3 tools/dev_screen.py      # 屏幕级 67 条（需要 pyte）
```
