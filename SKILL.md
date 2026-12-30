---
name: wechat-deleted-friend-check
description: 批量探测微信通讯录好友是否已经把你删除（或拉黑），支持两种驱动方式：macOS 的 iPhone 镜像（无需越狱、无需 ADB）和 Android ADB。流程是逐个点开资料页看「添加到通讯录 / 已停用的微信用户」，再进聊天输入 0.01 元点「转账」，看到支付确认页立刻关闭返回——绝不输入支付密码。边跑边写 CSV，可中断续跑、按微信号去重、待复核重测、每 50 人一轮。触发词：「查谁删了我」「微信好友检测」「清理僵尸粉」。
---

# 微信「谁删了我」批量检测

## 什么时候用

机主本人想把微信通讯录过一遍，找出**已经把自己删除或拉黑**的好友，得到一张可核对的表。
支持两条路径，任选其一：

| 平台 | 驱动脚本 | 前置 |
|---|---|---|
| **iPhone（推荐，macOS）** | `scripts/wxcheck_iph.py` + `scripts/iph` | macOS 自带「iPhone 镜像」、iPhone 已连接（蓝牙/Wi-Fi）、微信已登录 |
| **Android** | `scripts/wxcheck.py` + `scripts/ocr` | `adb`、USB 调试授权、微信在前台 |

**什么时候不要用**：
- 不是机主本人的账号
- 想群发、想批量加好友、想让脚本真转账 —— 这些都不做
- 手机没有稳定连着电脑的时段（中断没关系，结果按人落盘，可续跑）

---

## 硬性安全红线（不可违反，改脚本前先读这一段）

1. **绝不输入支付密码，绝不做指纹/面容确认。**
2. **绝不点击「微信支付」确认卡片或任何「确认支付」按钮。**
3. 到支付确认页（出现「微信支付」/「转账给 X ¥0.01」）即判定**仍是好友**，立刻关闭返回。
4. **UI 树读不到就别猜。** 看不懂的界面一律返回，记 `unknown`，不连续点。
5. 全程不发消息、不发红包、不加好友、不改任何好友关系。
6. 不对非本人账号使用、不试图绕过微信风控。
7. **截图只在磁盘上停一瞬间。** 好友的支付确认页截图**不保存**；只有「已删除 / 待复核」留图人工核对。

> 判定「仍是好友」**不需要**真的付款：微信只在 *点绿色转账之后* 才校验好友关系。
> 到达支付确认页 = 好友关系还在。到此为止，止步。

---

## 目录结构

```
wechat-deleted-friend-check/
├── SKILL.md
├── README.md
├── LICENSE
├── scripts/
│   ├── wxcheck_iph.py     # iPhone 镜像版主脚本: preflight / collect / scan / retry / summarize
│   ├── iph.swift          # iPhone 镜像操控: 点击 / 拖拽 / 滚轮 / 返回 / 激活窗口
│   ├── wxcheck.py         # Android ADB 版主脚本: preflight / collect / scan / summarize
│   ├── ocr.swift          # macOS Vision OCR（输出带视觉行号，同一行多段文字可合并）
│   ├── key.swift          # 按键注入（数字键盘输入 0 / . / 1）
│   ├── report.py          # 把 summary.csv 渲染成静态 report.html（无第三方依赖）
│   ├── build_ocr.sh       # swiftc 编译 ocr + iph 两个二进制
│   └── selfcheck.sh       # 离线自检（无需手机）
└── references/
    └── calibration.md     # Android 坐标校准步骤
```

---

## iPhone 镜像版（macOS）

### 前置条件

- macOS 15+，系统自带「iPhone 镜像」已连接你的 iPhone，微信已登录并停在「通讯录」页
- 首次运行需在「系统设置 → 隐私与安全性 → 辅助功能」给终端（或运行 Python 的宿主程序）授权
- 编译工具：`bash scripts/build_ocr.sh`（需要 Xcode Command Line Tools）

### 快速开始

```bash
# 0. 编译 ocr / iph
bash scripts/build_ocr.sh

# 1. 体检：检查镜像窗口、OCR、当前屏幕是否在通讯录
python3 scripts/wxcheck_iph.py preflight --work run

# 2. （可选）先滑一遍通讯录拿全量名单，用于统计「未跑」
python3 scripts/wxcheck_iph.py collect --work run

# 3. 先小规模：5 个人确认无误
python3 scripts/wxcheck_iph.py scan --work run --limit 5
#    没问题按 50 人一轮跑（每 50 人一轮、看汇总再继续）
python3 scripts/wxcheck_iph.py scan --work run --limit 50

# 4. 看汇总（scan 每判 1 人也会自动刷新 summary.csv）
python3 scripts/wxcheck_iph.py summarize --work run
```

### 断点续跑、去重与重测

- **续跑不回头**：`goto_last()` 读 `result.csv` 最后一行名字 → 拼音首字母点右侧字母索引 → 向下滚到该名字那一屏，已判过的人自动跳过，从下一个人继续；找不到自动回落顶部。每轮启动不必重扫全表。
- **按微信号/昵称去重**：资料页或转账页读到的微信号记入 `wx_done`；同一人换了个 OCR 变体名被再次点开时，命中即跳过，不重复转账探测。
- **本人账号不测**：`run/self.txt` 每行写本人微信名或微信号，命中行直接跳过，汇总归「本人」。
- **待复核重测**：把待复核/跳过者的名字写进 `run/retry.txt`（每行一个），执行
  `python3 scripts/wxcheck_iph.py retry --work run`：从头扫一遍但只点名单内的人，其余全跳过，全部处理完自动停。
- **跑偏恢复**：不在通讯录时 `back_until()` 逐级返回；发现页直接点底部「通讯录」标签；滚动停摆时先短拖拽解锁，再不行点当前分区索引字母恢复。

### 单轮实测耗时（348×766 镜像窗口 + iPhone 微信 8.x/WeChat 4.x）

| 步骤 | 耗时 |
|---|---|
| 已删好友（资料页即判删） | ~10–20s |
| 未删好友（完整 0.01 探测到支付确认页） | ~30–45s |
| 每 50 人一轮 | ~25–30 分钟 |

---

## Android ADB 版

### 前置条件

- `adb` 在 PATH 里，手机已开 USB 调试并授权；`adb devices` 能看到 `device`
- 微信已打开并停在「通讯录」，建议保持屏幕常亮（`adb shell svc power stayon usb`）
- 微信若是**应用分身**（常见「微信2」= Android 用户 901），用环境变量指定：
  `export WX_ANDROID_USER=901`（默认 `0` 主用户）；多设备用 `export WX_SERIAL=<序列号>`

### 快速开始

```bash
bash scripts/build_ocr.sh
python3 scripts/wxcheck.py preflight --work run
python3 scripts/wxcheck.py collect --work run
python3 scripts/wxcheck.py scan --work run --limit 5
python3 scripts/wxcheck.py scan --work run --limit 50
python3 scripts/wxcheck.py summarize --work run
```

- `collect` 纯滑动 OCR，不点任何人，写出 `run/contacts.csv`（序号,联系人）
- `scan` 先 `collect` 的名单顺序，单指针单向下滑、测过的不回头；`--limit 50` 每轮 50 人
- 屏幕分辨率/微信版本变化后按 `references/calibration.md` 重校坐标（`wxcheck.py` 顶部 `COORD`）

---

## 每次探测的流程（两种平台一致）

1. 点开通讯录那一行 → 进到资料页
2. OCR 资料页：
   - 出现「添加到通讯录」或「已停用的微信用户」→ **已删除**，返回
   - 出现「该账号已无法使用」（极简资料页，无微信号）→ `unknown`（待复核），返回
3. 找「发消息」→ 进聊天页
4. 点「+」→ 点「转账」→ 输入 `0` `.` `0` `1`
5. **OCR 确认金额是 `¥0.01`**；不是就退出记 `unknown`，**不点绿色转账**
6. 点一次绿色「转账」，等 2s，OCR 读屏：
   - 「你不是收款方好友 / 对方添加你为好友后才能发起转账」→ **已删除**
   - 「转账给 … ¥0.01」或「微信支付」→ **未删除**（不留图，立刻关掉弹层）
   - 其他 → 返回，记 `unknown`
7. 返回通讯录列表，写一行 CSV 并 fsync，立刻刷新 `summary.csv`

---

## 判定规则

| 现象 | 状态 | 备注 |
|---|---|---|
| 资料页出现「添加到通讯录」 | `deleted` | 铁证，不用转账 |
| 资料页显示「已停用的微信用户」 | `deleted` | 号没了 |
| 点转账后弹「你不是收款方好友」 | `deleted` | 铁证 |
| 出现支付确认页（转账给…¥0.01 / 微信支付 / 输入密码） | `friend` | 立即返回，绝不输密码 |
| 进不了聊天 / 金额不是 0.01 / 看不懂的界面 | `unknown` | 待复核，不算结论 |
| 资料页打不开（点到了功能行） | 不写入 | 滑过去，下轮重试 |
| 资料页「该账号已无法使用」 | `unknown` | 封号/注销账号，无法判定 |

## 输出

所有产物都在 `--work` 目录（默认 `wxcheck_run/`）：

- `result.csv` — 每测一个人追加一行：`列表名称, 资料页名称, 微信号, 状态, 依据, 截图`
- `summary.csv` — 汇总：`分类, 联系人, 资料页名称, 微信号, 依据`，分类 ∈ 已删除 / 未删除 / 待复核 / 本人 / 未跑
- `report.html` — 静态报告（每次 `summarize` 或 `scan` 结束自动生成，可单独运行 `python3 scripts/report.py --work run` 重生成）：分类计数卡片 + 可搜索的「已删除好友」表 + 「待复核」表，双击即可用浏览器打开（无外网、无依赖）
- `contacts.csv` — 全量名单（`collect` 生成）
- `shots/` — 只保留「已删除 / 待复核」的截图
- `self.txt` — 本人微信名/微信号（每行一个），命中不测
- `retry.txt` — iPhone 版重测名单（每行一个名字）
- `skip_extra.txt` — iPhone 版自动记录的重复变体名（下轮跳过）

> 这些文件都是个人数据，**不要提交到 git**（`.gitignore` 已忽略）。

---

## 典型坑与故障排查

### iPhone 镜像版

| 症状 | 处理 |
|---|---|
| 滚动不生效 / 时灵时不灵 | ① `iph scroll` 内置 `ensureFront`：镜像窗口必须是**前台应用**（NSRunningApplication.activate → AXFrontmost → osascript 兜底）；② 窗口坐标 y≈550–660 是**滚动死区**（实测 y=600 滚 0 次生效，y=420 每次生效），`scroll()` 默认 y=420、拖拽起点也改 420；事件补 `ev.location` 并先发 `mouseMoved` |
| 从资料页/转账页返回列表后滚轮失灵 | 在列表上做一次**向下 120px 拖拽**（列表不动）滚轮立刻恢复，`unlock_scroll()` 已内置；点索引字母跳分区头只作兜底。⚠ 40px 短拖会被 iOS 当成点行 → 误开资料页 |
| 每轮启动都回列表顶部浪费 3–8 分钟 | `goto_last()`：读 `result.csv` 最后一行名字 → 拼音首字母点右侧索引字母 → 向下滚直到该名字所在屏（已判过自动跳过）；找不到自动回落 `goto_top()` |
| 一直「点 2 次没进资料页, 跳过」且名字是聊天文字/日期 | 界面其实是聊天页（消息里出现「通讯录」让 `at_contact_list` 误判）；已改为**只认顶部标题**「通讯录」(y<130)。确认回到通讯录后再续跑 |
| 同一好友换个 OCR 名字被重复测 | 资料页微信号 OCR 缺失 → `wx_done` 无记录；`parse_wxid()` 容忍 `$` 噪声，且资料页读不到时从转账页补读微信号再查 `wx_done`；变体名自动写入 `skip_extra.txt` |
| 资料页无「微信号」，只有红字「该账号已无法使用」+ 发消息/删除 | 封号/注销账号的极简资料页；`probe()` 记 `unknown`（待复核）并留图，返回列表 |
| 通讯录里出现和本人微信同名的联系人 | **不测**：写进 `work/self.txt`（本人微信名/微信号），`scan()` 自动跳过，`summarize()` 归入「本人」 |
| 提示「因 iPhone 被使用，iPhone 镜像已结束」/ 锁屏 | 手机被同时使用或镜像断开；脚本会卡在返回循环，先停进程，解锁手机、重连镜像回到通讯录后再续跑 |
| 点击瞬时移动真实鼠标 | `iph` 用 `CGWarpMouseCursorPosition` 把指针挪到目标、点完归位；运行期间别动鼠标 |

### Android ADB 版

| 症状 | 处理 |
|---|---|
| 点了没反应，焦点是 `NotificationShade` | `adb shell input keyevent 82` 再 `keyevent 3`，重新 `am start --user <用户> -n com.tencent.mm/.ui.LauncherUI` |
| 启动起来是主微信/桌面 | 应用分身用户没指定：`export WX_ANDROID_USER=901` |
| 金额不是 0.01 | 键盘坐标漂了 → 按 `references/calibration.md` 重新校准；`transfer_check()` 的 `¥0.01` 校验是最后一道保险，别放宽 |
| 资料页进不去、老是点到字母索引 | 点 x 用 500（左半边），不要点右侧索引条 |
| 结果里出现「→」 | 资料页昵称和名单名对不上，说明列表匹配错位，看截图人工确认 |
| 某一屏 `list_rows` 为空 | 弹窗/加载中；脚本重试下滑，连续空三次停下 |
| 结果只在最后才写 | 每测完一个人立刻 append 并 fsync |

---

## 速度参考（Android 1220×2712 + 微信 8.x）

| 步骤 | 截图次数 | 耗时 |
|---|---|---|
| 资料页判删（已删的人） | 1–2 | ~3–4s |
| 好友完整转账探测 | 4（资料 / 金额 / 支付确认） | ~12–15s |
| 回到列表 + 重新 OCR 列表 | 1 | ~2s |

实测中位数 ~29s/人。真要压耗时，优先：回到列表复用上次行坐标（每 N 人整屏 OCR 校准一次）、`input tap` 合并、`WX_PACE` 调小（注意风控，别一直 1s 跑几百人）。
推荐节奏：**每次跑 50 人一轮**，看一眼 `summary.csv`，再继续下一轮。

---

## 严禁事项

- 不要把 `scan` 改成真付款、群发、批量加好友
- 不要把安全红线里的 sleep 去掉去做高速全量（风控 + 误判）
- 不要在别人的账号上跑
- 不要把 `run/` 下的任何个人数据（名单、微信号、截图、日志）提交到 git
