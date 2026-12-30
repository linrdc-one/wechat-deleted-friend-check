#!/usr/bin/env python3
"""微信「谁删了我」批量检测 —— 主脚本

子命令:
  preflight                     检查设备 / 用户空间 / 微信前台, 打印屏幕信息
  collect  [--out contacts.csv]  第 1 步: 滑动整个通讯录, 拿到全部联系人名单
  scan     [--limit N]           第 2/3 步: 逐个点入联系人做 0.01 转账探测, 边跑边存
  summarize                     第 4 步: 输出「已删除 / 未删除 / 未跑」汇总表

安全红线(写死在脚本里, 不要改):
  * 只输入 0.01, 只点一次绿色「转账」, 看到支付确认页就返回, 绝不输入密码
  * 全程不发消息, 不发红包, 不加好友, 不做任何改变关系的操作
  * 任何看不懂的界面: 返回退出, 记为 unknown

用法示例:
  python3 wxcheck.py preflight
  python3 wxcheck.py collect --out run/contacts.csv
  python3 wxcheck.py scan --work run --limit 5
  python3 wxcheck.py scan --work run
  python3 wxcheck.py summarize --work run
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime

# ─────────────────────────── 配置 ───────────────────────────
ADB_BIN = os.environ.get("ADB", "adb")
SERIAL = os.environ.get("WX_SERIAL", "")          # 设备序列号; 留空=adbd 只有一台设备
ANDROID_USER = int(os.environ.get("WX_ANDROID_USER", "0"))     # 0 = 主用户; 应用分身「微信2」一般是 901, 按需覆盖
PKG = "com.tencent.mm"
OCR_BIN = os.environ.get(
    "WX_OCR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr"))

# 坐标 —— 基于 1220×2712 屏幕实测。换机/换分辨率/换微信版本必须重新校准(见 references/calibration.md)。
COORD = {
    "contacts_tab": (456, 2600),
    "plus": (1140, 2518),
    "transfer_item": (747, 2345),
    "key_1": (160, 2002),
    "key_dot": (760, 2515),
    "key_0": (160, 2515),
    "key_green_transfer": (1050, 2345),
    "resolver_wechat2": (212, 2219),
    "resolver_ok": (610, 2219),
}
MSG_BUTTON_OFFSET = 172      # 资料页「发消息」= 「音视频通话」中心 y − 172（发消息是图标, OCR 常读不到）
PACE_SEC = float(os.environ.get("WX_PACE", "3"))   # 每个人之间额外停顿, 防风控

STATUS_FRIEND = "friend"
STATUS_DELETED = "deleted"
STATUS_UNKNOWN = "unknown"

WX_ACT = {
    "list": "com.tencent.mm.ui.LauncherUI",
    "profile": "com.tencent.mm.plugin.profile.ui.ContactInfoUI",
    "chat": "com.tencent.mm.ui.chatting.ChattingUI",
    "remit": "com.tencent.mm.plugin.remittance.ui.RemittanceUI",
    "resolver": "com.android.internal.app.ResolverActivity",
}

# 通讯录列表顶部固定功能行 / 字母索引 / 状态栏噪声, 收集时跳过
LIST_SKIP = {
    "新的朋友", "群聊", "标签", "公众号", "服务号", "企业微信联系人",
    "我的企业及企业联系人", "星标朋友", "通讯录", "微信", "发现", "我",
    "微信团队", "文件传输助手",
}


# ─────────────────────────── 设备基础 ───────────────────────────
def adb_cmd():
    return [ADB_BIN] + (["-s", SERIAL] if SERIAL else [])


def sh(*args, timeout=60):
    return subprocess.run(adb_cmd() + [str(a) for a in args],
                          capture_output=True, text=True, timeout=timeout)


def tap(x, y, wait=0.4):
    sh("shell", "input", "tap", int(x), int(y))
    time.sleep(wait)


def back(wait=0.7):
    sh("shell", "input", "keyevent", "4")
    time.sleep(wait)


def swipe(x1, y1, x2, y2, dur=400, wait=0.9):
    sh("shell", "input", "swipe", x1, y1, x2, y2, dur)
    time.sleep(wait)


def focus():
    r = sh("shell", "dumpsys", "window")
    m = re.search(r"mCurrentFocus=Window\{[^}]* ([\w.]+)/([\w.$]+)\}", r.stdout)
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def is_wechat_ok():
    """前台是微信本地界面(不是 Resolver / 桌面)"""
    f = focus()
    return f.startswith(PKG + "/")


def screencap(path):
    with open(path, "wb") as f:
        subprocess.run(adb_cmd() + ["exec-out", "screencap", "-p"],
                       stdout=f, timeout=90)


def ocr(path):
    """返回 [{'line':int,'t':str,'x':..,'y':..,'w':..,'h':..}]，line = 视觉行号"""
    r = subprocess.run([OCR_BIN, path], capture_output=True, text=True, timeout=90)
    out = []
    for ln in r.stdout.splitlines():
        q = ln.split("\t")
        if len(q) != 6 or not q[0].startswith("L"):
            continue
        try:
            out.append(dict(line=int(q[0][1:]), t=q[1],
                            x=float(q[2]), y=float(q[3]),
                            w=float(q[4]), h=float(q[5])))
        except ValueError:
            pass
    return out


def jt(lines):
    return " ".join(l["t"] for l in lines)


def cx(l):
    return l["x"] + l["w"] / 2


def cy(l):
    return l["y"] + l["h"] / 2


class Shot:
    """一次截图 + 一次 OCR; 只在需要时落盘(默认不保存, 省时间省空间)"""
    def __init__(self, shots_dir, tag, lines):
        self.dir, self.tag, self.lines = shots_dir, tag, lines

    def save(self):
        p = os.path.join(self.dir, f"{self.tag}_{int(time.time()*1000)}.png")
        screencap(p)
        return p


def shoot(shots_dir, tag):
    """截图到临时文件 -> OCR -> 删掉临时文件(只保留文本)"""
    tmp = os.path.join(shots_dir, ".tmp.png")
    screencap(tmp)
    lines = ocr(tmp)
    os.remove(tmp)
    return Shot(shots_dir, tag, lines)


# ─────────────────────────── 导航 ───────────────────────────
def launch_wechat():
    """确保微信(指定用户空间)在前台; 分身会弹 chooser, 自动点「微信 2」+「确定」"""
    for _ in range(6):
        f = focus()
        if f.startswith(PKG + "/"):
            return True
        if "ResolverActivity" in f:
            tap(*COORD["resolver_wechat2"], 1.5)
            tap(*COORD["resolver_ok"], 1.5)
            continue
        sh("shell", "am", "start", "--user", ANDROID_USER, "-n",
           f"{PKG}/.ui.LauncherUI")
        time.sleep(2.0)
    return focus().startswith(PKG + "/")


def to_list(max_back=10):
    """一路返回, 直到停在通讯录/聊天主列表(LauncherUI)"""
    for _ in range(max_back):
        f = focus()
        if f.endswith(WX_ACT["list"]):
            return True
        if f.startswith(PKG + "/"):
            back(0.6)
        else:
            return launch_wechat()
    return focus().endswith(WX_ACT["list"])


def dismiss_popup(lines):
    """点掉「我知道了」提示, 返回是否点了"""
    for l in lines:
        if "我知道了" in l["t"]:
            tap(cx(l), cy(l), 0.8)
            return True
    return False


def contacts_page(go_top=False):
    if not to_list():
        return False
    if go_top:
        for _ in range(3):
            swipe(610, 500, 610, 2500, 150, 0.6)
    for _ in range(4):
        s = shoot(SHOTS, "pf")
        if "通讯录" in jt(s.lines) and "新的朋友" in jt(s.lines):
            return True
        tap(*COORD["contacts_tab"], 1.3)
    return False


# ─────────────────────────── 第 1 步: 全量收集 ───────────────────────────
def list_rows(lines):
    """把通讯录列表 OCR 结果整理成行: [(y, text)]，过滤字母索引 / 状态栏 / 功能行"""
    by_line = {}
    for l in lines:
        by_line.setdefault(l["line"], []).append(l)
    rows = []
    for _, items in sorted(by_line.items()):
        items.sort(key=cx)
        name_parts = [l for l in items if 120 <= l["x"] < 1100 and l["h"] >= 26]
        if not name_parts:
            continue
        y = cy(items[0])
        if not (250 <= y <= 2440):
            continue
        text = ""
        for l in name_parts:
            if l["t"] not in text:
                text += l["t"]
        if not text.strip() or text in LIST_SKIP:
            continue
        rows.append((round(y), text.strip()))
    return rows


def collect(out_csv, max_pages=400):
    names, seen_rows = [], set()
    sig_down = 0
    contacts_page(go_top=True)
    prev_sig = None
    for page in range(max_pages):
        s = shoot(SHOTS, "cl")
        rows = list_rows(s.lines)
        if not rows:
            break
        new = 0
        for y, text in rows:
            key = text
            if key in seen_rows:
                continue
            seen_rows.add(key)
            # 「A」这类单字母行 = 字母索引被 OCR 误认, 丢弃
            if len(text) == 1 and text.isascii():
                continue
            names.append(text)
            new += 1
        write_csv_atomic(out_csv, ["序号", "联系人"],
                         [(i + 1, n) for i, n in enumerate(names)])
        print(f"第 {page+1} 页: 新增 {new}, 累计 {len(names)}", flush=True)
        swipe(610, 2300, 610, 700, 500, 1.1)
        s2 = shoot(SHOTS, "cl")
        rows2 = list_rows(s2.lines)
        if not rows2:
            break
        # 连续两页首行都不变 → 到底了
        if prev_sig is not None and rows2[0][1] == rows[0][1] and rows2[0][1] == prev_sig:
            print("已到列表底部", flush=True)
            break
        prev_sig = rows[0][1]
    print(f"收集完成: {len(names)} 个联系人 -> {out_csv}", flush=True)
    return names


# ─────────────────────────── 第 2 步: 资料页 + 转账探测 ───────────────────────────
def read_profile(lines):
    """返回 (deleted, msg_y, name, wxid)
    deleted : 资料页出现「添加到通讯录」/「已停用」
    msg_y   : 「发消息」按钮中心 y（OCR 读不到就用「音视频通话」− 172）
    """
    j = jt(lines)
    deleted = ("添加到通讯录" in j) or ("已停用的微信用户" in j)
    msg_y = None
    for l in lines:
        if l["t"].strip() == "发消息":
            msg_y = cy(l)
            break
    if msg_y is None:
        for l in lines:
            if "音视频通话" in l["t"]:
                msg_y = cy(l) - MSG_BUTTON_OFFSET
                break
    name = ""
    top = [l for l in lines if 280 <= cy(l) <= 440 and 200 <= l["x"] < 1080
           and not re.match(r"^(昵称|微信号|地区|备注|来源)", l["t"])]
    top.sort(key=cx)
    for l in top:
        name += l["t"]
    m = re.search(r"微信号[:：]\s*([A-Za-z0-9_\-]+)", j)
    return deleted, msg_y, name.strip(), (m.group(1) if m else "")


def transfer_check():
    """在聊天页: + → 转账 → 输入 0.01 → 点绿色转账 → 读结果。返回 (status, detail, shot)"""
    tap(*COORD["plus"], 0.8)
    tap(*COORD["transfer_item"], 1.5)
    f = focus()
    if "RemittanceUI" not in f:
        s = shoot(SHOTS, "nr")
        j = jt(s.lines)
        if ("不是" in j and "好友" in j) or "请先添加" in j:
            s.save()
            return STATUS_DELETED, "blocked before amount: " + j[:120], s
        s.save()
        return STATUS_UNKNOWN, "no remit page f=" + f + " " + j[:100], s

    tap(*COORD["key_0"], 0.35)
    tap(*COORD["key_dot"], 0.35)
    tap(*COORD["key_0"], 0.35)
    tap(*COORD["key_1"], 0.4)
    time.sleep(0.3)
    s = shoot(SHOTS, "amt")
    if dismiss_popup(s.lines):
        s = shoot(SHOTS, "amt2")
        j = jt(s.lines)
        if ("不是" in j and "好友" in j) or "请先添加" in j:
            s.save()
            return STATUS_DELETED, "blocked on amount page: " + j[:120], s
    amts = [l["t"] for l in s.lines if ("¥" in l["t"] or "￥" in l["t"]) and cy(l) < 1200]
    if not any("0.01" in a for a in amts):
        s.save()
        return STATUS_UNKNOWN, "amount not 0.01: " + " ".join(amts)[:60], s

    # 唯一的「付款」动作：点一次绿色转账，随后立即读屏，不做任何确认
    tap(*COORD["key_green_transfer"], 1.8)
    s = shoot(SHOTS, "pay")
    j = jt(s.lines)
    if ("不是" in j and "好友" in j) or "请先添加" in j or "对方不是" in j:
        s.save()
        return STATUS_DELETED, "payment rejected: 你不是收款方好友", s
    if (("转账给" in j or "向" in j) and "0.01" in j) or "微信支付" in j or "输入密码" in j:
        # 到了支付确认页 = 对方仍是好友。删掉截图, 不保留任何支付相关画面。
        return STATUS_FRIEND, "reached payment confirm", s
    if dismiss_popup(s.lines):
        s2 = shoot(SHOTS, "pay2")
        j2 = jt(s2.lines)
        if ("不是" in j2 and "好友" in j2):
            s2.save()
            return STATUS_DELETED, "payment rejected(popup): 你不是收款方好友", s2
        s2.save()
        return STATUS_UNKNOWN, "popup after pay: " + j2[:100], s2
    s.save()
    return STATUS_UNKNOWN, "unrecognized pay screen: " + j[:100], s


def probe(row_y):
    """点列表某一行 → 资料页 → 判删 → (好友则)转账探测 → 退回列表。返回 dict 或 None(没进资料页)"""
    tap(500, row_y, 0.5)
    time.sleep(1.1)
    if "ContactInfoUI" not in focus():
        return None
    s = shoot(SHOTS, "prof")
    deleted, msg_y, name, wxid = read_profile(s.lines)
    if not deleted and msg_y is None:
        swipe(610, 2000, 610, 1400, 400, 0.7)
        s2 = shoot(SHOTS, "prof")
        d2, m2, n2, w2 = read_profile(s2.lines)
        deleted, msg_y = d2, m2
        name, wxid, s = n2 or name, w2 or wxid, s2

    if deleted:
        s.save()
        to_list()
        return dict(real_name=name, wxid=wxid, status=STATUS_DELETED,
                    detail="profile: 添加到通讯录/已停用", shot=str(s.save()))

    if msg_y is None:
        s.save()
        to_list()
        return dict(real_name=name, wxid=wxid, status=STATUS_UNKNOWN,
                    detail="no 发消息 on profile", shot=str(s.save()))

    tap(488, msg_y, 1.3)
    if "ChattingUI" not in focus():
        tap(488, msg_y + 45, 1.3)
    if "ChattingUI" not in focus():
        to_list()
        return dict(real_name=name, wxid=wxid, status=STATUS_UNKNOWN,
                    detail="cannot open chat", shot="")

    status, detail, ps = transfer_check()
    kept = ""
    if status != STATUS_FRIEND:          # 只有异常/删除才留图, 好友不留支付截图
        kept = ps.save()
    to_list()
    return dict(real_name=name, wxid=wxid, status=status, detail=detail, shot=kept)


# ─────────────────────────── CSV / 状态 ───────────────────────────
COLS = ["列表名称", "资料页名称", "微信号", "状态", "依据", "截图"]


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
        w.writerow([row[c] for c in COLS])
        f.flush()
        os.fsync(f.fileno())


def load_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if r.get("列表名称")]


def load_names(path):
    out = []
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            n = (r.get("联系人") or "").strip()
            if n:
                out.append(n)
    return out


def suggest_order(names):
    """微信通讯录按拼音/字母排序; 用拼音排一遍, 也就是手机上手滑的顺序"""
    def key(n):
        s = n.lstrip("~!@#$%^&*()_+-=[]{}|;:'\",.<>/?·•")
        return (s.lower(), n)
    return sorted(names, key=key)


# ─────────────────────────── 主流程: scan ───────────────────────────
SELF_SIG = []


def page_sig(rows):
    return tuple(t for _, t in rows)


def scroll_one_screen():
    """向下滑动, 返回滑动前最后一行的名字(用于判断是否到底)"""
    s = shoot(SHOTS, "lst")
    before = list_rows(s.lines)
    swipe(610, 2300, 610, 700, 500, 1.1)
    s2 = shoot(SHOTS, "lst")
    after = list_rows(s2.lines)
    return before, after


def scan(work, limit=0):
    names_csv = os.path.join(work, "contacts.csv")
    result_csv = os.path.join(work, "result.csv")
    if not os.path.exists(names_csv):
        sys.exit(f"缺少 {names_csv}，先跑 collect")
    all_names = load_names(names_csv)
    done = {r["列表名称"] for r in load_rows(result_csv)
            if r["状态"] in (STATUS_FRIEND, STATUS_DELETED)}
    todo = [n for n in suggest_order(all_names) if n not in done]
    if limit:
        todo = todo[:limit]
    print(f"名单 {len(all_names)}，已完成 {len(done)}，本轮待办 {len(todo)}", flush=True)
    if not todo:
        summarize(work)
        return
    if not contacts_page(go_top=True):
        sys.exit("打不开通讯录页，检查手机/微信状态")

    # todo_idx: 前 todo_idx 个已处理完；它们的位置一定在列表当前位置之上
    todo_idx = processed = 0
    t0 = time.time()
    bottom_hits = 0

    while todo_idx < len(todo):
        if not is_wechat_ok():
            contacts_page()
        s = shoot(SHOTS, "lst")
        rows = list_rows(s.lines)
        if not rows:
            before, rows = scroll_one_screen()
            bottom_hits = bottom_hits + 1 if page_sig(before) == page_sig(rows) else 0
            if bottom_hits >= 3:
                print("已到列表底部", flush=True)
                break
            continue

        pos, _ = best_row(rows, todo[todo_idx])
        if pos is None:            # 本屏没有本轮第一个待办 → 往下找
            before, after = scroll_one_screen()
            if page_sig(before) == page_sig(after):
                print(f"已到列表底部，剩余 {len(todo)-todo_idx} 人留待下一轮", flush=True)
                break
            continue

        # 从上一行开始点: 若 pos 是误匹配, 也会在下一步的「资料页昵称比对」里暴露出来
        for k in range(max(pos - 1, 0), len(rows)):
            if todo_idx >= len(todo):
                break
            y, text = rows[k]
            target = todo[todo_idx]
            try:
                r = probe(y)
            except Exception as e:
                to_list()
                r = dict(real_name="", wxid="", status=STATUS_UNKNOWN,
                         detail="exception: " + repr(e)[:120], shot="")
            if r is None:
                continue
            r["列表名称"] = target
            shown = align_name(target, r)
            r["列表名称"] = shown
            append_row(result_csv, r)
            processed += 1
            todo_idx += 1
            el = time.time() - t0
            print(f"[{processed}/{len(todo)}] {shown} -> {r['status']}"
                  f"  ({el/max(processed,1):.1f}s/人) | {r['detail'][:50]}", flush=True)
            if shown != target:
                print(f"   ↳ 注意: 名单「{target}」进入后看到的是「{r.get('real_name')}」", flush=True)
            time.sleep(PACE_SEC)
            s = shoot(SHOTS, "lst")
            rows = list_rows(s.lines)
            if not rows:
                break

        before, after = scroll_one_screen()
        if page_sig(before) == page_sig(after):
            if todo_idx < len(todo):
                print(f"已到列表底部，剩余 {len(todo)-todo_idx} 人留待下一轮", flush=True)
            break

    print(f"结束: 本轮处理 {processed}，耗时 {time.time()-t0:.0f}s", flush=True)
    summarize(work)


def rows_index_after(rows, name):
    """在可见行里找该联系人对应的行, 返回其索引; 找不到返回 None"""
    return best_row(rows, name)[0]


def best_row(rows, name):
    best, score = None, 0.0
    for i, (y, text) in enumerate(rows):
        s = match_score(text, name)
        if s > score:
            best, score = i, s
    return (best if score >= 0.72 else None), score


def lcs_ratio(a, b):
    n, m = len(a), len(b)
    if n * m > 400000:
        return 0.0
    prev = [0] * (m + 1)
    for i in range(1, n + 1):
        cur = [0] * (m + 1)
        ai = a[i - 1]
        for j in range(1, m + 1):
            cur[j] = prev[j - 1] + 1 if ai == b[j - 1] else (prev[j] if prev[j] > cur[j - 1] else cur[j - 1])
        prev = cur
    return prev[m] / max(n, m)


def match_score(row_text, want):
    """通讯录行文字 vs 名单名字 的相似度（0~1）。
    通讯录行名会被 OCR 拆并、加/漏头像首字, 所以:
      * 完全相同 / 双向包含 = 1.0
      * 一方是另一方前缀（截断）按长度比例
      * 再取「按短名算的比例」与「按长名算的比例」，取较大者作为包含方向
      * 兜底用 LCS 比例
    """
    a, b = re.sub(r"\s", "", row_text), re.sub(r"\s", "", want)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if b in a:
        return len(b) / len(a)
    if a in b:
        return len(a) / len(b)
    if b.startswith(a) or a.startswith(b):
        return 0.35 * min(len(a), len(b)) / max(len(a), len(b))
    return lcs_ratio(a, b)


def align_name_text(target, real):
    """用资料页读到的真实昵称确认: 记录里的联系人名是否要校正"""
    real = (real or "").strip()
    if not real:
        return target
    a, b = re.sub(r"\s", "", real), re.sub(r"\s", "", target)
    if a == b or a.startswith(b) or b.startswith(a) or b in a or a in b:
        return target
    return target + " →" + real


def align_name(target, r):
    return align_name_text(target, r.get("real_name"))


# ─────────────────────────── 第 3 步: 汇总 ───────────────────────────
def summarize(work):
    names = load_names(os.path.join(work, "contacts.csv"))
    rows = load_rows(os.path.join(work, "result.csv"))
    def dedup(items, key="列表名称"):
        seen, out = set(), []
        for r in items:
            k = r[key]
            if k in seen:
                continue
            seen.add(k)
            out.append(r)
        return out

    rows = dedup(rows)
    deleted = [r for r in rows if r["状态"] == STATUS_DELETED]
    friend = [r for r in rows if r["状态"] == STATUS_FRIEND]
    unknown = [r for r in rows if r["状态"] == STATUS_UNKNOWN]
    done_keys = {r["列表名称"] for r in rows}
    notrun = [n for n in names if n not in done_keys]
    out = os.path.join(work, "summary.csv")
    write_csv_atomic(out, ["分类", "联系人", "资料页名称", "微信号", "依据"],
                     [("已删除", r["列表名称"], r["资料页名称"], r["微信号"], r["依据"]) for r in deleted] +
                     [("未删除", r["列表名称"], r["资料页名称"], r["微信号"], "") for r in friend] +
                     [("待复核", r["列表名称"], r["资料页名称"], r["微信号"], r["依据"]) for r in unknown] +
                     [("未跑", n, "", "", "") for n in notrun])
    pct = 100.0 * (len(friend) + len(deleted)) / max(len(names), 1)
    print(f"\n═══ 汇总 ═══  名单 {len(names)}  已判 {len(friend)+len(deleted)} ({pct:.1f}%)")
    print(f"  已删除 {len(deleted)}   未删除 {len(friend)}   待复核 {len(unknown)}   未跑 {len(notrun)}")
    if deleted:
        print("  已删除名单:", "、".join(r["列表名称"] for r in deleted))
    print("  →", out, flush=True)
    try:
        from report import generate_report
        print("  报告:", generate_report(work), flush=True)
    except Exception as e:
        print("  ! 报告生成失败:", e, flush=True)
    return out


# ─────────────────────────── preflight ───────────────────────────
def preflight():
    r = sh("devices")
    print(r.stdout.strip())
    if "device" not in r.stdout.replace("List of devices attached", ""):
        sys.exit("没有可用设备：检查 USB 调试授权")
    sz = sh("shell", "wm", "size").stdout.strip()
    ui = sh("shell", "am", "get-current-user").stdout.strip()
    print("屏幕:", sz, "| 当前用户:", ui, "| 目标用户:", ANDROID_USER)
    print("焦点:", focus())
    print("OCR:", "OK" if os.path.exists(OCR_BIN) else f"缺失 {OCR_BIN}，先 bash build_ocr.sh")


def main():
    global SHOTS
    ap = argparse.ArgumentParser(description="微信「谁删了我」批量检测")
    ap.add_argument("cmd", choices=["preflight", "collect", "scan", "summarize"])
    ap.add_argument("--work", default="wxcheck_run", help="工作目录（存名单、结果、截图）")
    ap.add_argument("--out", default="", help="collect 输出路径")
    ap.add_argument("--limit", type=int, default=0, help="本轮最多处理几个人")
    args = ap.parse_args()

    os.makedirs(args.work, exist_ok=True)
    SHOTS = os.path.join(args.work, "shots")
    os.makedirs(SHOTS, exist_ok=True)

    if args.cmd == "preflight":
        preflight()
    elif args.cmd == "collect":
        collect(args.out or os.path.join(args.work, "contacts.csv"))
    elif args.cmd == "scan":
        scan(args.work, args.limit)
    elif args.cmd == "summarize":
        summarize(args.work)


SHOTS = "."
if __name__ == "__main__":
    main()
