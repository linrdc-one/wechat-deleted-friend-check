#!/usr/bin/env bash
# 编译 macOS Vision OCR 工具 + iPhone 镜像操控工具（需要 Xcode Command Line Tools）
set -euo pipefail
cd "$(dirname "$0")"
swiftc -O ocr.swift -o ocr
swiftc -O iph.swift -o iph
echo "built: $(pwd)/ocr $(pwd)/iph"
