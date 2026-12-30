# wechat-deleted-friend-check

一个给 Claude Code / 任意脚本调用的 **Skill**：批量检测微信通讯录里哪些好友已经把你删除（或拉黑）。
零真实支付：只输入 0.01 元并点一次「转账」，看到支付确认页就立即关闭返回，**绝不输入支付密码、绝不点确认支付**。

支持两种驱动：

- **iPhone 镜像（macOS，推荐）** — 用系统自带的 iPhone Mirroring 窗口，配合 macOS Vision OCR 和 CGEvent 点击/滚轮，无需越狱、无需 ADB。
- **Android ADB** — USB 调试驱动，坐标基于 1220×2712 屏幕（换机需重新校准，见 `references/calibration.md`）。

完整使用说明见 **[SKILL.md](SKILL.md)**。

## 快速开始（iPhone 镜像）

```bash
# 前置：macOS 已连接「iPhone 镜像」，iPhone 微信停在「通讯录」页
bash scripts/build_ocr.sh                                   # 编译 ocr + iph（需 Xcode CLT）
python3 scripts/wxcheck_iph.py preflight --work run         # 体检
python3 scripts/wxcheck_iph.py collect   --work run         # （可选）先滑出全量名单
python3 scripts/wxcheck_iph.py scan      --work run --limit 5    # 先 5 人试跑
python3 scripts/wxcheck_iph.py scan      --work run --limit 50   # 之后每 50 人一轮
python3 scripts/wxcheck_iph.py summarize --work run         # 汇总
```

## 快速开始（Android ADB）

```bash
bash scripts/build_ocr.sh
export WX_ANDROID_USER=901          # 应用分身「微信2」；主微信默认 0 可不设
python3 scripts/wxcheck.py preflight --work run
python3 scripts/wxcheck.py collect   --work run
python3 scripts/wxcheck.py scan      --work run --limit 50
python3 scripts/wxcheck.py summarize --work run
```

## 结果文件

都在 `--work` 目录（默认 `wxcheck_run/`，**已被 .gitignore 忽略，不要提交**）：

| 文件 | 内容 |
|---|---|
| `result.csv` | 逐条原始结果（每测 1 人立即追加并 fsync） |
| `summary.csv` | 分类汇总：已删除 / 未删除 / 待复核 / 本人 / 未跑 |
| `report.html` | 静态 HTML 报告（结束自动生成；也可 `python3 scripts/report.py --work run` 重生成）：计数卡片 + 可搜索的已删除名单 |
| `contacts.csv` | 全量联系人名单（`collect` 生成） |
| `shots/` | 仅「已删除 / 待复核」保留截图；好友支付确认页不留图 |
| `self.txt` | 本人微信名/微信号（命中跳过不测） |
| `retry.txt` | 待复核/跳过者的重测名单（iPhone 版 `retry` 命令） |

## 特点

- 严格从上到下、单指针不回头；每测 1 人立刻落盘，可随时中断续跑
- 按微信号 + 昵称去重，OCR 变体名不会重复转账探测
- `goto_last()` 续跑按拼音索引定位上次位置，不必每轮回顶
- `retry` 模式只重测 `retry.txt` 里的待复核/跳过者
- 本人账号（`self.txt`）自动跳过
- 跑完自动输出 `report.html` 静态报告，浏览器直接打开看已删除名单
- 安全红线写死：金额未 OCR 确认 `¥0.01` 绝不点转账；支付确认页即关闭返回

## 免责声明

- 仅供在**本人账号、本人设备**上自查通讯录使用，请遵守微信用户协议与当地法律法规。
- 本工具只做最小化的好友关系探测（0.01 元转账请求），不会真正付款，也不会发送消息或修改任何好友关系。
- 使用本工具产生的任何风险（包括但不限于账号风控、界面变化导致误判）由使用者自行承担。

## License

MIT — 见 [LICENSE](LICENSE)。
