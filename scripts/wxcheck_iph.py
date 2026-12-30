#!/usr/bin/env python3
"""微信「谁删了我」批量检测 —— iPhone 镜像版

通过 macOS 系统「iPhone 镜像」窗口操控 iPhone 上的微信:
  preflight                     检查镜像窗口 / OCR / 微信前台
  collect  [--work run]         第 1 步: 滑动整个通讯录, 拿到全部联系人名单
  scan     [--work run] [--limit N]  第 2/3 步: 逐个 0.01 转账探测, 边跑边存
  summarize [--work run]        第 4 步: 汇总表

安全红线(与安卓版一致, 不要改):
  * 只输入 0.01, 只点一次绿色「转账」, 看到支付确认页就点「×」关闭, 绝不输入密码
  * 全程不发消息, 不发红包, 不加好友, 不做任何改变关系的操作
  * 任何看不懂的界面: 返回退出, 记为 unknown

iPhone 版与安卓版的差异:
  * 没有 Activity 名可判页, 全靠 OCR 文本判页面
  * 返回 = 反复点左上角返回键 (25,95), 由 OCR 确认回到了哪一页
  * 滚动 = 先点列表空白处(激活手势)再发滚轮事件
  * 每次点击会瞬时挪动真实鼠标、点完归位; 镜像窗口必须在前台
"""
import argparse
import csv
import difflib
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
IPH = os.path.join(HERE, "iph")
OCR_BIN = os.path.join(HERE, "ocr")
MIRROR_APP = "/System/Applications/iPhone Mirroring.app"

# 窗口内坐标(348×766), 实测于 iPhone 微信 8.x/WeChat 4.x
C_BACK = (25, 95)          # 左上角返回
C_PAY_CLOSE = (32, 288)    # 支付弹层左上角 ×
C_SHEET_DOWN = (32, 108)   # 「选择付款方式」底部弹层左上角 ⌄(这页没有返回键, 点返回无效)
C_ALERT_OK = (174, 438)    # 「你不是收款方好友」弹窗的「我知道了」
C_PLUS = (321, 710)        # 聊天页右下角 +(键盘未弹出时; 干净聊天页实测正常)
C_EMOJI = (300, 710)       # 聊天页表情按钮(键盘未弹出时)。先点它把输入行抬到中部
C_PLUS_RISEN = (321, 437)  # 表情面板展开时输入行抬到 y≈437, + 在右端(实测: 直接点 (321,710)
                           # 在有消息记录的聊天会误触浮窗+分享面板, 必须先抬行)
C_KEY_0 = (92, 707)
C_KEY_DOT = (214, 707)
C_KEY_1 = (52, 577)
C_BACKSPACE = (297, 577)   # 键盘右列 ⌫(与 3 同行), 金额输错时清空重输
C_GREEN = (295, 663)       # 键盘区绿色「转账」
C_TRANSFER = (218, 657)    # + 面板第 2 行第 3 个图标 = 转账(OCR 常误读成「特账」, 固定坐标更稳)
C_TAB_CONTACTS = (131, 712)  # 底部「通讯录」标签(实测 x=131; 174 落在「发现」上)
PACE_SEC = float(os.environ.get("WX_PACE", "1.2"))

STATUS_FRIEND, STATUS_DELETED, STATUS_UNKNOWN = "friend", "deleted", "unknown"
LIST_SKIP = {"新的朋友", "群聊", "标签", "公众号", "服务号", "企业微信联系人",
             "我的企业", "企业微信通知", "通讯录", "微信", "发现", "我",
             "微信团队", "文件传输助手", "星标朋友", "我的企业及企业联系人"}
COLS = ["列表名称", "资料页名称", "微信号", "状态", "依据", "截图"]

WID = OX = OY = None  # 镜像窗口 id 与左上角全局坐标


def find_window():
    global WID, OX, OY
    r = subprocess.run([IPH, "win"], capture_output=True, text=True, timeout=15)
    line = r.stdout.strip().splitlines()[0] if r.stdout.strip() else ""
    if not line:
        sys.exit("找不到「iPhone 镜像」窗口: 请先打开 iPhone 镜像并连接手机")
    w, x, y = (int(v) for v in line.split()[:3])
    if WID is not None and (w, x, y) != (WID, OX, OY):
        # 镜像窗口会在主/副屏之间自己挪位置(实测 449,46 <-> -239,-1064), 坐标必须每次刷新
        print(f"  (窗口位置变化: {WID}@{OX},{OY} -> {w}@{x},{y})", flush=True)
    WID, OX, OY = w, x, y


def activate():
    subprocess.run(["open", "-a", MIRROR_APP], check=False)
    subprocess.run(["osascript", "-e", f'tell application "{MIRROR_APP}" to activate'],
                   check=False)
    time.sleep(0.8)


def shot(path):
    find_window()
    subprocess.run(["screencapture", "-x", "-o", "-l", str(WID), path],
                   check=True, timeout=30)
    # 放大 2 倍再 OCR: 镜像窗口只有 348×766, Vision 在原尺寸下读不出「发消息」等灰色小字
    subprocess.run(["sips", "-Z", "1532", path], check=True, timeout=30,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ocr(path):
    r = subprocess.run([OCR_BIN, path], capture_output=True, text=True, timeout=60)
    out = []
    for ln in r.stdout.splitlines():
        q = ln.split("\t")
        if len(q) != 6 or not q[0].startswith("L"):
            continue
        try:
            out.append(dict(line=int(q[0][1:]), t=q[1], x=float(q[2]) / 2, y=float(q[3]) / 2,
                            w=float(q[4]) / 2, h=float(q[5]) / 2))   # shot() 放大了 2 倍, 坐标除回窗口坐标
        except ValueError:
            pass
    return out


def jt(lines):
    return " ".join(l["t"] for l in lines)


def cx(l):
    return l["x"] + l["w"] / 2


def cy(l):
    return l["y"] + l["h"] / 2


def click(x, y, wait=0.8):
    """窗口内坐标 → 全局点击(iph 内部会把光标放回原处)"""
    find_window()
    subprocess.run([IPH, "click", str(int(OX + x)), str(int(OY + y))],
                   check=True, timeout=15)
    time.sleep(wait)


def scroll(dy, x=170, y=420, wait=1.0, n=1):
    """滚动列表; n=一次连发 n 个滚轮事件(实测单事件只滚 ~3 行, 连发 n 个约 3n 行, n=2 约 6 行)"""
    find_window()
    cmd = [IPH, "scroll", str(dy), str(int(OX + x)), str(int(OY + y))]
    if n > 1:
        cmd.append(str(n))
    subprocess.run(cmd, check=True, timeout=15)
    time.sleep(wait)


def unlock_scroll():
    """点过资料页/聊天返回后滚轮失灵(拖拽也滚不动列表): 向下拖 120px, 列表不动但滚轮立刻恢复(实测可重复)。
    距离要跨过至少 2 行, 40px 短拖会被当成点行 → 误开资料页(实测); 向下=往已判过的行, 就算真滚了也安全"""
    find_window()
    subprocess.run([IPH, "drag", str(int(OX + 170)), str(int(OY + 380)),
                    str(int(OX + 170)), str(int(OY + 500))], check=True, timeout=15)
    time.sleep(0.6)


def grab(shots_dir, tag, keep=False):
    """截图→OCR; 默认即刻删除图片, 只留文本; keep=True 返回路径"""
    p = os.path.join(shots_dir, f"{tag}.png")
    shot(p)
    lines = ocr(p)
    if keep or os.environ.get("WX_DEBUG_KEEP"):
        return lines, p
    os.remove(p)
    return lines, None


def find_close_x(lines):
    """付款确认弹层左上角的 × (键盘弹起时弹层上移: 实测中心 (32,305), 固定坐标 288 会点空)"""
    for l in lines:
        if l["t"].strip() in ("×", "x", "X", "✕") and l["y"] < 360:
            return cx(l), cy(l)
    return None


def back_until(pred, shots_dir, max_back=8, desc=""):
    """反复点返回键直到 pred(OCR) 成立; 返回最后一次 OCR。
    按当前页面选退法: 付款方式弹层点 ⌄, 支付弹层点 ×, 金额页弹窗点「我知道了」"""
    prev_j = ""
    for i in range(max_back):
        lines, _ = grab(shots_dir, "bk")
        if pred(lines):
            return lines
        j = jt(lines)
        if "选择付款方式" in j:
            click(*C_SHEET_DOWN, wait=1.2)
        elif "付款方式" in j:
            click(*(find_close_x(lines) or C_PAY_CLOSE), wait=1.2)
        else:
            if j == prev_j and ("朋友资料" in j or "音视频通话" in j):
                # 封面大图资料页滚在顶部时返回箭头被盖住: 上拖 300px 露出导航栏再点返回
                find_window()
                subprocess.run([IPH, "drag", str(int(OX + 170)), str(int(OY + 420)),
                                str(int(OX + 170)), str(int(OY + 200))], check=True, timeout=15)
                time.sleep(0.8)
            click(*C_BACK, wait=1.1)
            if i % 3 == 2:
                click(*C_ALERT_OK, wait=1.0)
        prev_j = j
        print(f"    back#{i+1} {desc}: {j[:40]}", flush=True)
    lines, _ = grab(shots_dir, "bk")
    return lines


def at_contact_list(lines):
    j = jt(lines)
    # 列表页特征: 顶部标题「通讯录」(y<130); 不能整屏搜「通讯录」, 聊天消息里也可能出现(实测误判→在聊天页长按消息乱点)
    return (any("通讯录" in l["t"] and l["y"] < 130 for l in lines)
            and "微信号" not in j and "转账金额" not in j and "添加到通讯录" not in j)


def at_profile(lines):
    # 「微信号」不一定读得到(封面大图资料页 OCR 常漏); 有 朋友资料/音视频通话/添加到通讯录 也算资料页
    j = jt(lines)
    return ("微信号" in j or "朋友资料" in j or "音视频通话" in j
            or "添加到通讯录" in j)


# ─────────────────────────── 第 1 步: 全量收集 ───────────────────────────
def list_rows(lines):
    """通讯录列表 OCR → [(y, text)]"""
    by_line = {}
    for l in lines:
        by_line.setdefault(l["line"], []).append(l)
    rows = []
    for _, items in sorted(by_line.items()):
        items.sort(key=cx)
        # 名字在左侧 40~300px、字高 ≥12(348 宽窗口)
        name_parts = [l for l in items if 36 <= l["x"] < 300 and l["h"] >= 12]
        if not name_parts:
            continue
        y = cy(items[0])
        if not (130 <= y <= 700):   # 首行 y≈138, 被顶部截断的半行 y<125 不要
            continue
        text = ""
        for l in name_parts:
            if l["t"] not in text:
                text += l["t"]
        if not text.strip() or text.strip() in LIST_SKIP or "搜索" in text:
            continue
        rows.append((round(y), text.strip()))
    return rows


def collect(work, max_pages=600):
    shots = os.path.join(work, "shots")
    os.makedirs(shots, exist_ok=True)
    out_csv = os.path.join(work, "contacts.csv")
    activate()
    # 回到通讯录列表顶部: 点右侧字母索引条「A」直接跳转(实测比滚动可靠)
    lines, _ = grab(shots, "cl")
    if not at_contact_list(lines):
        click(*C_TAB_CONTACTS, wait=1.2)
        lines, _ = grab(shots, "cl")
    click(338, 260, wait=1.5)      # 索引条第一个字母 A
    for i in range(12):
        lines, _ = grab(shots, "cl")
        if "新的朋友" in jt(lines) or "群聊" in jt(lines):
            print(f"已到列表顶部(索引跳转+{i} 次微滚)", flush=True)
            break
        scroll(90)                 # 微调向上, 直到看到功能行「新的朋友」
    else:
        print("警告: 未看到列表顶部功能行, 名单可能不完整", flush=True)
    names, seen = [], set()
    prev_first, same_hits = None, 0
    for page in range(max_pages):
        rows = list_rows(lines)
        new = 0
        for y, text in rows:
            if text in seen:
                continue
            seen.add(text)
            if len(text) == 1 and text.isascii():   # 字母索引噪声
                continue
            names.append(text)
            new += 1
        write_csv_atomic(out_csv, ["序号", "联系人"],
                         [(i + 1, n) for i, n in enumerate(names)])
        print(f"第 {page+1} 屏: 新增 {new}, 累计 {len(names)}", flush=True)
        first = rows[0][1] if rows else ""
        if first and first == prev_first:
            same_hits += 1
            if same_hits >= 3:
                print("连续多屏首行不变, 已到列表底部", flush=True)
                break
        else:
            same_hits = 0
        prev_first = first
        scroll(-160)
        lines, _ = grab(shots, "cl")
    print(f"收集完成: {len(names)} 个联系人 -> {out_csv}", flush=True)
    return names


# ─────────────────────────── 第 2/3 步: 逐个探测 ───────────────────────────
def parse_wxid(j):
    """微信号 → 归一化; OCR 常把首字符认成 $ 等噪声(实测「微信号：$abc123」), 去掉非 [A-Za-z0-9_-] 字符"""
    m = re.search(r"微信号[:：]\s*([^\s，。,;；]+)", j)
    if not m:
        return ""
    w = re.sub(r"[^A-Za-z0-9_\-]", "", m.group(1))
    return w if len(w) >= 3 else ""


def read_profile(lines):
    """资料页 → (deleted, msg_y, name, wxid)"""
    j = jt(lines)
    deleted = ("添加到通讯录" in j) or ("已停用" in j)
    msg_y = None
    for l in lines:
        if "发消息" in l["t"]:
            msg_y = cy(l)
            break
    name = ""
    # 名字: 「微信号」上方最大的那行 (排除红字状态「该账号已无法使用」)
    cand = [l for l in lines if cy(l) < 175 and l["h"] >= 15
            and "微信号" not in l["t"] and "该账号" not in l["t"]]
    cand.sort(key=lambda l: -l["h"])
    if cand:
        name = cand[0]["t"]
    return deleted, msg_y, name.strip(), parse_wxid(j)


def find_line(lines, key):
    for l in lines:
        if key in l["t"]:
            return l
    return None


def open_transfer_panel(shots, tag="panel"):
    """聊天页 → 打开 + 面板。返回该屏 OCR; 打不开返回 None"""
    click(*C_PLUS, wait=1.0)
    lines, _ = grab(shots, tag)
    if find_line(lines, "照片") is None:      # 面板没弹出, 再点一次 +
        click(*C_PLUS, wait=1.0)
        lines, _ = grab(shots, tag)
    if find_line(lines, "照片") is None:
        # 回退: 先点表情按钮把输入行抬到中部, 再点抬升后的 +
        # (聊天右侧挂着浮窗缩略图时, 直接点 (321,710) 会误触浮窗/分享面板)
        click(*C_EMOJI, wait=0.8)
        click(*C_PLUS_RISEN, wait=1.0)
        lines, _ = grab(shots, tag)
        if find_line(lines, "照片") is None:
            return None
    return lines


def is_deleted_alert(j):
    return ("不是" in j and "好友" in j) or "请先添加" in j


def at_amount_page(lines):
    j = jt(lines)
    # OCR 常把「额」读成「額」, 只匹配前缀
    return "转账金" in j or "添加转账说明" in j


def amount_ok(lines):
    """金额页显示 ¥0.01。OCR 常吞小数点(¥001), 去掉符号后比对数字串"""
    j = jt(lines).replace(" ", "")
    m = re.search(r"[¥￥]\s*([0-9.]+)", j)
    return bool(m) and m.group(1).replace(".", "") == "001"


def enter_amount_page(shots):
    """聊天页 → + 面板 → 转账图标 → 确认停在金额页。返回 (lines, status, detail, keep);
    status 为 None 表示已到金额页。开面板/点图标各最多 2 次, 绝不在金额页上重开面板"""
    lines = None
    for attempt in range(2):
        lines = open_transfer_panel(shots, f"panel{attempt}")
        if lines is None:
            return lines, STATUS_UNKNOWN, "no + panel", None
        # 热区是第 2 行第 3 个图标 (218,657); 文字标签点了没反应, 布局恒定, 固定坐标即可
        click(*C_TRANSFER, wait=1.3)
        lines, _ = grab(shots, f"amt{attempt}")
        j = jt(lines)
        if is_deleted_alert(j):
            _, p = grab(shots, "del_amt", keep=True)
            click(*C_ALERT_OK, wait=1.0)
            return lines, STATUS_DELETED, "blocked before amount", p
        if at_amount_page(lines):
            return lines, None, "", None
    return lines, STATUS_UNKNOWN, "no amount page: " + jt(lines)[:60], None


def type_amount(shots):
    """金额页: 必须先键盘输入 0.01 并经 OCR 确认显示 ¥0.01, 最多重输 3 次。
    返回 (lines, status, detail, keep); status 为 None 表示金额已就绪"""
    lines = None
    for attempt in range(3):
        if attempt:
            for _ in range(5):                    # 上一轮残留: ⌫ 清空再重输
                click(*C_BACKSPACE, wait=0.2)
        for c in (C_KEY_0, C_KEY_DOT, C_KEY_0, C_KEY_1):
            click(*c, wait=0.45)
        time.sleep(0.4)
        lines, _ = grab(shots, f"amt_typed{attempt}")
        j = jt(lines)
        if is_deleted_alert(j):
            _, p = grab(shots, "del_amt2", keep=True)
            click(*C_ALERT_OK, wait=1.0)
            return lines, STATUS_DELETED, "blocked on amount page", p
        if amount_ok(lines):
            return lines, None, "", None
    _, p = grab(shots, "bad_amt", keep=True)
    return lines, STATUS_UNKNOWN, "amount not 0.01", p


def transfer_probe(shots):
    """聊天页 → + → 转账 → [金额页: 输 0.01, OCR 确认] → 绿色转账 → 读结果。
    返回 (status, detail, keep_path)。金额未经确认绝不点转账"""
    lines, st, detail, keep = enter_amount_page(shots)
    if st:
        return st, detail, keep
    lines, st, detail, keep = type_amount(shots)
    if st:
        return st, detail, keep
    # 唯一的付款动作: 金额已确认后点一次绿色转账, 绝不输入密码
    click(*C_GREEN, wait=2.0)
    lines, _ = grab(shots, "pay")
    j = jt(lines)
    if is_deleted_alert(j):
        _, p = grab(shots, "del_pay", keep=True)
        click(*C_ALERT_OK, wait=1.0)                  # 点掉「我知道了」, 否则弹窗挡住返回键
        return STATUS_DELETED, "payment rejected: 你不是收款方好友", p
    if "付款方式" in j or ("转账" in j and "0.01" in j) or "微信支付" in j:
        return STATUS_FRIEND, "reached payment confirm", None   # 不留支付页截图
    if "输入密码" in j:
        return STATUS_FRIEND, "reached password page", None
    _, p = grab(shots, "unk_pay", keep=True)
    return STATUS_UNKNOWN, "unrecognized pay screen: " + j[:80], p


def close_pay_layer(shots):
    """支付确认是底部弹层: 点左上角 × 关掉 (按 OCR 定位, 键盘弹起时弹层上移)"""
    lines, _ = grab(shots, "payclose")
    click(*(find_close_x(lines) or C_PAY_CLOSE), wait=1.2)


def probe(shots, wx_done=None, name_done=None):
    """从列表当前屏探测一个已点中的联系人。前置: 已点列表行。返回 dict。
    wx_done: {微信号: 状态}, name_done: {资料页昵称: 状态} 已判过的, 命中就直接复用, 不再转账
    (名单里 OCR 错字变体很多; 有的号微信号 OCR 读不出, 只能靠昵称兜底)"""
    time.sleep(1.0)
    lines, _ = grab(shots, "prof")
    if not at_profile(lines):
        j = jt(lines)
        if "该账号已无法" in j or "无法使用" in j:     # 封号/注销的极简资料页: 无微信号, 只有 发消息/删除
            _, p = grab(shots, "dead_prof", keep=True)
            name = read_profile(lines)[2]
            back_until(at_contact_list, shots, desc="dead")
            return dict(资料页名称=name, 微信号="", 状态=STATUS_UNKNOWN,
                        依据="profile: 该账号已无法使用", 截图=p or "")
        return None                                   # 没进资料页(点到了功能行/索引)
    deleted, msg_y, name, wxid = read_profile(lines)
    if msg_y is None and not deleted and ("朋友资料" in jt(lines) or "视频号" in jt(lines)):
        # 封面大图资料页: 「发消息」在首屏下方, 上拖 300px 露出按钮再读一次
        find_window()
        subprocess.run([IPH, "drag", str(int(OX + 170)), str(int(OY + 420)),
                        str(int(OX + 170)), str(int(OY + 200))], check=True, timeout=15)
        time.sleep(0.9)
        lines, _ = grab(shots, "prof2")
        deleted, msg_y, name, wxid = read_profile(lines)
    pre = wx_done.get(wxid) if wxid and wx_done else None
    if pre is None and name and name_done:
        pre = name_done.get(norm_name(name))
    if pre:
        back_until(at_contact_list, shots, desc="dup")
        return dict(资料页名称=name, 微信号=wxid, 状态=pre,
                    依据="dup wxid, 复用已判结果", 截图="")
    if deleted:
        _, p = grab(shots, "del_prof", keep=True)
        back_until(at_contact_list, shots, desc="del")
        return dict(资料页名称=name, 微信号=wxid, 状态=STATUS_DELETED,
                    依据="profile: 添加到通讯录/已停用", 截图=p or "")
    if msg_y is None:
        _, p = grab(shots, "unk_prof", keep=True)
        back_until(at_contact_list, shots, desc="nomsg")
        return dict(资料页名称=name, 微信号=wxid, 状态=STATUS_UNKNOWN,
                    依据="no 发消息 on profile", 截图=p or "")
    click(cx(find_line(lines, "发消息")), msg_y, wait=1.3)
    status, detail, keep = transfer_probe(shots)
    if not wxid:                                  # 资料页微信号 OCR 没读到: 转账页也有「微信号：」, 补读后按 wxid 去重
        l2, _ = grab(shots, "wxf")
        wxid = parse_wxid(jt(l2))
        pre = wx_done.get(wxid) if wxid and wx_done else None
        if pre:                                   # 同一人换了 OCR 名字变体再被点开 → 当重复跳过, 不落表
            if status == STATUS_FRIEND:
                close_pay_layer(shots)
            back_until(at_contact_list, shots, max_back=10, desc="dup2")
            return dict(资料页名称=name, 微信号=wxid, 状态=pre,
                        依据="dup wxid, 复用已判结果", 截图="")
    if status == STATUS_FRIEND:
        close_pay_layer(shots)
    # 一路返回通讯录列表
    lines = back_until(at_contact_list, shots, max_back=10, desc="ret")
    if not at_contact_list(lines):
        click(*C_TAB_CONTACTS, wait=1.2)             # 底部「通讯录」标签兜底
        lines, _ = grab(shots, "ret2")
    return dict(资料页名称=name, 微信号=wxid, 状态=status, 依据=detail,
                截图=keep or "")


def match_score(a, b):
    a, b = re.sub(r"\s", "", a), re.sub(r"\s", "", b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if b in a:
        return len(b) / len(a)
    if a in b:
        return len(a) / len(b)
    n, m = len(a), len(b)
    if n * m > 100000:
        return 0.0
    prev = [0] * (m + 1)
    for i in range(1, n + 1):
        cur = [0] * (m + 1)
        for j2 in range(1, m + 1):
            cur[j2] = prev[j2 - 1] + 1 if a[i - 1] == b[j2 - 1] else max(prev[j2], cur[j2 - 1])
        prev = cur
    return prev[m] / max(n, m)


def best_row(rows, want):
    best, score = None, 0.0
    for i, (y, t) in enumerate(rows):
        s = match_score(t, want)
        if s > score:
            best, score = i, s
    return (best if score >= 0.72 else None), score


def norm_name(s):
    """只留字母数字汉字: 去掉空格和 OCR 噪声(』_* 等), 同一个人不同读法也能对上"""
    s = (s or "").split(" →")[0]
    return re.sub(r"[^0-9a-z一-鿿]+", "", s.lower())


def is_known_name(n, skip):
    """已判过的名字 → 跳过不点。短名字(归一化后<5字)只做精确匹配, 防误跳"""
    if n in skip:
        return True
    if len(n) >= 5:
        for k in skip:
            if len(k) >= 5 and difflib.SequenceMatcher(None, n, k).ratio() >= 0.9:
                return True
    return False


def same_screen(a, b):
    """滚动后首行、末行都没变才算没滚动(整屏即首行末行都同)"""
    if not a or not b:
        return not a and not b
    return (norm_name(a[0][1]) == norm_name(b[0][1])
            and norm_name(a[-1][1]) == norm_name(b[-1][1]))


def section_letter(name):
    """联系人名 → 通讯录分区字母 A-Z ('#' 表示找不到字母)。用 macOS 自带 ICU 转拼音"""
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e",
        'ObjC.import("Foundation");function run(a){'
        'var s=$.NSString.alloc.initWithUTF8String(a[0]);'
        'return s.stringByApplyingTransformReverse("Any-Latin",false).js;}', name],
        capture_output=True, text=True, timeout=20)
    for ch in r.stdout.strip().lower():
        if "a" <= ch <= "z":
            return ch.upper()
    return "#"


C_INDEX_TOP = (338, 246)   # 右侧字母索引 A 的位置(窗口坐标)
INDEX_STEP = 12.4          # 每下移一个字母的像素(实测: 260->B, 430->P)


def screen_letter(rows):
    """整屏行名拼音首字母多数票 → 当前所在分区(单个名字 OCR 误读如 πA 读成 TA 不影响)"""
    letters = [section_letter(t) for _, t in rows]
    return max(set(letters), key=letters.count)


def revive_scroll(rows):
    """滚动停摆 → 点当前分区的索引字母: 表格被程序滚动后滚轮手势立即恢复(实测点资料页返回后必停摆)"""
    ch = screen_letter(rows)
    i = ord(ch) - ord("A") if "A" <= ch <= "Z" else 26
    y = int(round(C_INDEX_TOP[1] + i * INDEX_STEP))
    print(f"  ! 滚动停摆, 点索引字母 {ch} (y={y}) 恢复", flush=True)
    click(C_INDEX_TOP[0], min(max(y, C_INDEX_TOP[1]), 570), wait=1.5)


def goto_top(shots):
    """点右侧索引条 A 回列表顶部, 再向上微滚直到「新的朋友」功能行出现(实测需 ~26 次)"""
    lines, _ = grab(shots, "top")
    if "新的朋友" in jt(lines):          # 已在顶部就不用点索引条
        return lines
    click(338, 260, wait=1.5)
    lines = None
    for _ in range(40):
        lines, _ = grab(shots, "top")
        if "新的朋友" in jt(lines):
            return lines
        scroll(90, wait=0.8, n=2)
    return lines


def goto_last(shots, result_csv):
    """不回顶: 点上次最后判过的人所在分区索引字母, 再向下滚到那一屏(他本身就判过会被跳过, 直接从下一个人继续)。
    找不到/失败回落 goto_top。"""
    done = load_rows(result_csv)
    if not done:
        return goto_top(shots)
    last = done[-1]["列表名称"]
    want = norm_name(last)
    ch = section_letter(last)
    i = ord(ch) - ord("A") if "A" <= ch <= "Z" else 26
    y = min(max(int(round(C_INDEX_TOP[1] + i * INDEX_STEP)), C_INDEX_TOP[1]), 570)
    print(f"续跑定位: 上次最后判过「{last}」→ 点索引 {ch} (y={y})", flush=True)
    activate()
    click(C_INDEX_TOP[0], y, wait=1.5)
    prev = None
    for _ in range(40):
        lines, _ = grab(shots, "last")
        if not at_contact_list(lines):
            click(*C_TAB_CONTACTS, wait=1.2)
            lines, _ = grab(shots, "last")
            if not at_contact_list(lines):
                break
        rows = list_rows(lines)
        for _, t in rows:
            n = norm_name(t)
            if n == want or (len(want) >= 4 and match_score(n, want) >= 0.88):
                return lines
        if rows and prev and same_screen(prev, rows):
            break
        prev = rows
        scroll(-420, wait=1.0, n=2)
    print("  ! 续跑定位没找到上次位置, 回落顶部", flush=True)
    return goto_top(shots)


def scan(work, limit=0, retry=False):
    """严格从上到下逐屏扫描通讯录: 每屏只处理第一个"未判过"的行, 已判过的直接跳过不点击。
    每判 1 人立即写 result.csv + summary.csv。
    retry=True: 只重测 retry.txt 列出的待复核/跳过者(从头到尾过一遍, 其他全跳过)。"""
    shots = os.path.join(work, "shots")
    os.makedirs(shots, exist_ok=True)
    result_csv = os.path.join(work, "result.csv")
    skip, wx_done = set(), {}
    for r in load_rows(result_csv):
        skip.add(norm_name(r["列表名称"]))
        if r["资料页名称"]:
            skip.add(norm_name(r["资料页名称"]))
        if r["微信号"] and r["状态"] in (STATUS_FRIEND, STATUS_DELETED):
            wx_done[r["微信号"]] = r["状态"]
    name_done = {}
    for r in load_rows(result_csv):
        if r["状态"] in (STATUS_FRIEND, STATUS_DELETED):
            for k in (r["列表名称"], r["资料页名称"]):
                if norm_name(k):
                    name_done[norm_name(k)] = r["状态"]
    skip.discard("")
    extra = os.path.join(work, "skip_extra.txt")   # 上轮点开后靠 微信号/昵称 认出的 OCR 变体名, 下轮直接跳过不再点
    if os.path.exists(extra):
        skip |= {l.strip() for l in open(extra, encoding="utf-8") if l.strip()}
    selfs = load_self(work)                        # 本人账号不测, 直接跳过
    skip |= {norm_name(x) for x in selfs}
    targets = {}
    if retry:
        retry_file = os.path.join(work, "retry.txt")
        if not os.path.exists(retry_file):
            sys.exit(f"缺少 {retry_file}：每行写一个要重测的联系人名字")
        for l in open(retry_file, encoding="utf-8"):
            l = l.strip()
            if l:
                targets[norm_name(l)] = l
        for k in targets:
            skip.discard(k)

    def drop_targets(*names):
        if not retry:
            return
        for n in names:
            nn = norm_name(n)
            for t in list(targets):
                if t == nn or (len(t) >= 4 and match_score(t, nn) >= 0.85):
                    targets.pop(t, None)

    print(f"已判 {len(skip)} 个名字, 本轮新判上限 {limit or '∞'}"
          + (f", 重测目标 {len(targets)}: {'、'.join(targets.values())}" if retry else ""), flush=True)

    activate()
    # 跑的时候别让屏幕/系统睡, 否则镜像窗口截不到图
    subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(os.getpid())])
    lines, _ = grab(shots, "st")
    if not at_contact_list(lines):
        back_until(at_contact_list, shots, desc="start")
    lines = goto_top(shots) if retry else goto_last(shots, result_csv)
    print(f"启动: {'重测从头扫' if retry else '已续跑到上次位置'} (首屏: {' | '.join(t for _, t in list_rows(lines)[:3])})", flush=True)

    processed, t0, same, missed, stall_sig = 0, time.time(), 0, {}, None
    while True:
        if limit and processed >= limit:
            break
        if retry and not targets:
            print("重测目标已全部处理", flush=True)
            break
        if not at_contact_list(lines):        # 跑偏了(如误进搜索页): 先退回列表
            print("  ! 不在通讯录列表, 返回中: " + jt(lines)[:36], flush=True)
            if "发现" in jt(lines) and "朋友圈" in jt(lines):   # 发现页: 返回键只会越点越深(实测), 直接切底部标签
                click(*C_TAB_CONTACTS, wait=1.2)
                lines, _ = grab(shots, "st")
                if at_contact_list(lines):
                    continue
            lines = back_until(at_contact_list, shots, desc="page")
            if not at_contact_list(lines):
                click(*C_TAB_CONTACTS, wait=1.2)
                lines, _ = grab(shots, "st")
            continue
        rows = list_rows(lines)
        if not rows:
            scroll(-420, wait=1.0, n=2)
            lines, _ = grab(shots, "st")
            same = same + 1 if not list_rows(lines) else 0
            if same >= 3:
                print("已到列表底部", flush=True)
                break
            continue
        if retry:
            def hit_target(nm):
                n = norm_name(nm)
                return n in targets or any(
                    len(t) >= 4 and match_score(n, t) >= 0.85 for t in targets)
            nxt = next(((y, nm) for y, nm in rows if norm_name(nm) and hit_target(nm)), None)
        else:
            nxt = next(((y, nm) for y, nm in rows
                        if norm_name(nm) and not is_known_name(norm_name(nm), skip)), None)
        if nxt is None:                      # 本屏全是已判过的 → 往下滚一屏
            prev_rows = rows
            scroll(-420, wait=1.0, n=2)
            lines, _ = grab(shots, "st")
            new_rows = list_rows(lines)
            if new_rows and same_screen(prev_rows, new_rows):
                sig = (norm_name(prev_rows[0][1]), norm_name(prev_rows[-1][1]))
                if sig == stall_sig:         # 同一屏恢复后又一次停摆 → 真到底了
                    print("已到列表底部", flush=True)
                    break
                stall_sig = sig
                unlock_scroll()                    # 返回列表后滚轮失灵: 短拖拽解锁, 无需跳分区
                scroll(-420, wait=1.0, n=2)
                lines, _ = grab(shots, "st")
                if list_rows(lines) and same_screen(prev_rows, list_rows(lines)):
                    revive_scroll(prev_rows)       # 兜底: 点当前分区索引字母(会跳回分区头)
                    lines, _ = grab(shots, "rv")
                    if not at_contact_list(lines):
                        continue
                    rv_rows = list_rows(lines)
                    if rv_rows and same_screen(prev_rows, rv_rows):
                        scroll(-420, wait=1.5, n=2)
                        lines, _ = grab(shots, "st")
                same = 0
            else:
                same = 0
                stall_sig = None
            continue
        same = 0
        y, name = nxt
        click(174, y, wait=0.6)              # 点 x=174(列表左中部), 避开右侧字母索引
        r = probe(shots, wx_done, name_done)
        unlock_scroll()                       # 从资料页/转账页返回后滚轮失灵, 短拖拽解锁(列表不动)
        if r is None:                        # 没进资料页; 重读当前屏
            missed[name] = missed.get(name, 0) + 1
            if missed[name] >= 2:            # 同一行点 2 次都进不去 → 跳过, 防死循环
                skip.add(norm_name(name))
                drop_targets(name)
                print(f"  ! {name} 点 2 次没进资料页, 跳过", flush=True)
            lines, _ = grab(shots, "st")
            continue
        if r["依据"].startswith("dup wxid"):   # 同微信号已在别名下判过: 不重复记, 记住名字下次直接跳
            drop_targets(name, r["资料页名称"])
            skip.add(norm_name(name))
            with open(extra, "a", encoding="utf-8") as f:
                f.write(norm_name(name) + "\n")
            if r["资料页名称"]:
                skip.add(norm_name(r["资料页名称"]))
            print(f"  = {name} 已判过(同微信号), 跳过", flush=True)
            lines, _ = grab(shots, "st")
            continue
        r["列表名称"] = name
        drop_targets(name, r["资料页名称"])
        append_row(result_csv, r)
        summarize(work, quiet=True)          # 实时: 每判 1 人立刻刷新
        skip.add(norm_name(name))
        if r["资料页名称"]:
            skip.add(norm_name(r["资料页名称"]))
        if r["微信号"] and r["状态"] in (STATUS_FRIEND, STATUS_DELETED):
            wx_done[r["微信号"]] = r["状态"]
        processed += 1
        print(f"[{processed}] {name} -> {r['状态']} ({(time.time()-t0)/processed:.1f}s/人) | {r['依据'][:44]}", flush=True)
        lines, _ = grab(shots, "st")
    if retry and targets:
        print("  ! 没找到的重测目标: " + "、".join(targets.values()), flush=True)
    print(f"结束: 本轮处理 {processed}, 耗时 {time.time()-t0:.0f}s", flush=True)
    summarize(work)

def align_name(target, real):
    real = (real or "").strip()
    if not real:
        return target
    a, b = re.sub(r"\s", "", real), re.sub(r"\s", "", target)
    if a == b or a.startswith(b) or b.startswith(a) or b in a or a in b:
        return target
    return target + " →" + real


# ─────────────────────────── CSV / 汇总 ───────────────────────────
def write_csv_atomic(path, cols, rows):
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    os.replace(tmp, path)


def append_row(path, row):
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(COLS)
        w.writerow([row.get(c, "") for c in COLS])
        f.flush()
        os.fsync(f.fileno())


def load_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if r.get("列表名称")]


def load_names(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return [(r.get("联系人") or "").strip() for r in csv.DictReader(f)
                if (r.get("联系人") or "").strip()]


def load_self(work):
    """self.txt: 本人微信号/本人微信名(每行一个); 命中者不测, 汇总归「本人」"""
    p = os.path.join(work, "self.txt")
    if not os.path.exists(p):
        return set()
    return {l.strip() for l in open(p, encoding="utf-8") if l.strip()}


def is_self_row(r, selfs):
    if not selfs:
        return False
    self_norm = {norm_name(x) for x in selfs} | {"".join(x.split()).lower() for x in selfs}
    keys = [r.get("微信号", "")] + [norm_name(r.get(k, "")) for k in ("列表名称", "资料页名称")]
    return any(k and (k in selfs or k in self_norm or "".join(k.split()).lower() in self_norm) for k in keys)


def summarize(work, quiet=False):
    names = load_names(os.path.join(work, "contacts.csv"))
    rows = load_rows(os.path.join(work, "result.csv"))
    selfs = load_self(work)
    seen, dedup = {}, []
    for r in rows:                                # 同微信号算一个人, 取最后一条; dup 行沿用原依据
        key = r.get("微信号") or r["列表名称"]
        if key in seen:
            i = seen[key]
            if r["依据"].startswith("dup wxid"):
                r = dict(r, 依据=dedup[i]["依据"], 截图=dedup[i]["截图"])
            dedup[i] = r
        else:
            seen[key] = len(dedup)
            dedup.append(r)
    selfrows = [r for r in dedup if is_self_row(r, selfs)]
    deleted = [r for r in dedup if r["状态"] == STATUS_DELETED and not is_self_row(r, selfs)]
    friend = [r for r in dedup if r["状态"] == STATUS_FRIEND and not is_self_row(r, selfs)]
    unknown = [r for r in dedup if r["状态"] == STATUS_UNKNOWN and not is_self_row(r, selfs)]
    done_keys = {r["列表名称"].split(" →")[0] for r in rows}   # 含被合并的变体名
    notrun = [n for n in names if n not in done_keys]
    out = os.path.join(work, "summary.csv")
    write_csv_atomic(out, ["分类", "联系人", "资料页名称", "微信号", "依据"],
                     [("已删除", r["列表名称"], r["资料页名称"], r["微信号"], r["依据"]) for r in deleted] +
                     [("未删除", r["列表名称"], r["资料页名称"], r["微信号"], "") for r in friend] +
                     [("待复核", r["列表名称"], r["资料页名称"], r["微信号"], r["依据"]) for r in unknown] +
                     [("本人", r["列表名称"], r["资料页名称"], r["微信号"], "self.txt") for r in selfrows] +
                     [("未跑", n, "", "", "") for n in notrun])
    pct = 100.0 * (len(friend) + len(deleted)) / max(len(names), 1)
    if quiet:                                       # 逐人实时刷新, 不刷屏
        return
    print(f"\n═══ 汇总 ═══  名单 {len(names)}  已判 {len(friend)+len(deleted)} ({pct:.1f}%)")
    print(f"  已删除 {len(deleted)}  未删除 {len(friend)}  待复核 {len(unknown)}  未跑 {len(notrun)}"
          + (f"  本人 {len(selfrows)}" if selfrows else ""))
    if deleted:
        print("  已删除:", "、".join(r["列表名称"] for r in deleted))
    print("  →", out, flush=True)
    try:
        from report import generate_report
        print("  报告:", generate_report(work), flush=True)
    except Exception as e:
        print("  ! 报告生成失败:", e, flush=True)


def preflight():
    find_window()
    print(f"镜像窗口: id={WID} @({OX},{OY})")
    print("OCR:", "OK" if os.path.exists(OCR_BIN) else f"缺失 {OCR_BIN}, 先 bash build_ocr.sh")
    print("iph:", "OK" if os.path.exists(IPH) else f"缺失 {IPH}, 先 bash build_ocr.sh")
    shots = "/tmp/wxiph_pf"
    os.makedirs(shots, exist_ok=True)
    activate()
    lines, _ = grab(shots, "pf")
    j = jt(lines)
    print("当前屏幕:", j[:80])
    print("通讯录列表" if at_contact_list(lines) else
          ("资料页" if at_profile(lines) else "其他页面(请手动回到微信通讯录)"))


def main():
    ap = argparse.ArgumentParser(description="微信「谁删了我」iPhone 镜像版")
    ap.add_argument("cmd", choices=["preflight", "collect", "scan", "retry", "summarize"])
    ap.add_argument("--work", default="wxcheck_run")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    if args.cmd in ("collect", "scan", "retry") and not (
            os.path.exists(OCR_BIN) and os.path.exists(IPH)):
        sys.exit("缺少编译产物 scripts/ocr 或 scripts/iph，先执行: bash scripts/build_ocr.sh")
    os.makedirs(args.work, exist_ok=True)
    find_window()
    if args.cmd == "preflight":
        preflight()
    elif args.cmd == "collect":
        collect(args.work)
    elif args.cmd == "scan":
        scan(args.work, args.limit)
    elif args.cmd == "retry":
        scan(args.work, 0, retry=True)
    elif args.cmd == "summarize":
        summarize(args.work)


if __name__ == "__main__":
    main()
