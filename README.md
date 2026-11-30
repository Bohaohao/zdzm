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

需要 Python 3.9+。安装时会自动装 pipx，不需要管理员权限。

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
skills       技能加点（方向键 + 回车）
loadout      技能装配
bag          背包（穿上 / 锁定 / 卖出）
g            装备 / 套装 / 强化
strengthen 武器   强化 +1（不碎不降）
advance 武器      进阶：品质 +1、ilvl +4
collect      收集进度
artifact     法宝
titles       称号
clear        清屏
quit         存档退出
```

连续死亡 5 次会自动暂停推图，回提示符等你决定——系统不会替你换关或降级。

## 开发 / 接手

- 设计纲要与实现铁律：[`DESIGN.md`](DESIGN.md)
- 交接说明（仓库结构、代码地图、已知缺口、第一周建议）：[`HANDOFF.md`](HANDOFF.md)
- 易用性走查记录（63 条，已全修）：[`docs/qa/qa-report-v0.4.md`](docs/qa/qa-report-v0.4.md)

改完代码跑三套测试，全绿再提交：

```bash
python3 tools/dev_selftest.py    # 逻辑 147 条
python3 tools/dev_smoke.py       # 交互 49 条
python3 tools/dev_screen.py      # 屏幕级 31 条（需要 pyte）
```
