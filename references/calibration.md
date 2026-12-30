# 坐标校准

`scripts/wxcheck.py` 顶部的 `COORD` 是 **1220×2712 屏幕** 上实测出来的。
换手机、换分辨率、换微信版本、换字体大小，**必须重新校准**，否则会出现「金额不是 0.01」或「点不到发消息」。

`preflight` 会打印 `wm size`，和 1220×2712 不一致就必须校准。

## 为什么不能读无障碍树

微信屏蔽了 `uiautomator dump`（返回空节点），所以只能：

```
adb -s <serial> exec-out screencap -p > s.png
./scripts/ocr s.png        # 每行: L<视觉行号>\t文本\tx\ty\tw\th
```

点击点取文本框中心 `(x + w/2, y + h/2)`。`L` 相同的几段文字是同一视觉行。

## 需要校准的 8 个点

| KEY | 界面 | 怎么找 |
|---|---|---|
| `contacts_tab` | 底部 tab | 屏幕最下方「微信/通讯录/发现/我」四个 tab 里的「通讯录」中心 |
| `plus` | 聊天页 | 右下角「+」按钮中心 |
| `transfer_item` | 附件面板 | 面板是 2 行 4 列，第 2 行第 3 格「转账」的中心 |
| `key_0` `key_dot` `key_1` | 转账金额页 | 数字键盘：`1` 在第 1 行第 1 列；`0` 在最后一行左；`.` 在 `0` 右边 |
| `key_green_transfer` | 转账金额页 | 键盘右下角绿色「转账」按钮中心 |
| `resolver_wechat2` | 分身选择 | 弹窗里「微信 2」那一行的中心 |
| `resolver_ok` | 分身选择 | 弹窗底部「确定/打开」按钮中心 |

`MSG_BUTTON_OFFSET` 是资料页「发消息」相对「音视频通话」的上移量。
实测 **172px**；校准方法：截一张资料页，`发消息` = `音视频通话` 中心 y − 172，
点 (488, y) 应该进聊天页（`dumpsys window | grep mCurrentFocus` 看到 `ChattingUI`）。

## 校准步骤

1. 手动在手机上打开微信，停在要校准的界面
2. `adb shell exec-out screencap -p > s.png`
3. `scripts/ocr s.png` 找到目标按钮的文本 / 推断图标位置
4. `adb shell input tap X Y` 点一下，看是不是点对了
5. 把确认的坐标写进 `scripts/wxcheck.py` 的 `COORD`

## 关键验证：金额必须是 0.01

`transfer_check()` 在输完 4 个键之后会 OCR 屏幕，只接受屏幕上出现 `¥0.01`。
**这是最后一道保险**：坐标漂了只会导致 `unknown`，绝不会点到绿色按钮。
不要为了"提高成功率"把这个检查放宽。
