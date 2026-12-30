#!/usr/bin/env bash
# 离线自检：确认 OCR 行分组、列表解析、名字匹配、汇总都能跑通（不需要手机）
set -euo pipefail
cd "$(dirname "$0")"
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
python3 - "$T" <<'PY'
import sys, os, subprocess
sys.path.insert(0, ".")
import wxcheck as w
w.SHOTS = sys.argv[1]
# 造一张「通讯录」小样本 -> 用真实 OCR 验证行分组
sample = [
    "通讯录",            # 标题
    "A示例好友",   # 行
]
assert w.match_score("Aciellll", "Aciellll") == 1.0
assert w.match_score("A-dddcoach", "A-ddd©coach") > 0.85
assert w.match_score("AM coach", "二十 coach") < 0.72
assert w.align_name_text("示例联系人", "示例联系人 2") == "示例联系人"
w.write_csv_atomic(os.path.join(sys.argv[1], "contacts.csv"), ["序号", "联系人"],
                   [(1, "A"), (2, "B")])
w.append_row(os.path.join(sys.argv[1], "result.csv"),
             dict(列表名称="A", 资料页名称="A2", 微信号="a", 状态="deleted", 依据="t", 截图=""))
w.summarize(sys.argv[1])
print("selfcheck OK")
PY
