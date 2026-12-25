#!/usr/bin/env bash
# 第一层密钥扫描：下载固定版本 gitleaks（校验 SHA256）并扫描。
# 用法：
#   ci-gitleaks.sh                 # 全量扫描仓库历史（无可用基线/定时/手动触发）
#   ci-gitleaks.sh <base_commit>   # 只扫 base..HEAD 之间新增或修改的行
set -euo pipefail

GITLEAKS_VERSION="v8.30.1"
GITLEAKS_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
GITLEAKS_TAR="https://github.com/gitleaks/gitleaks/releases/download/${GITLEAKS_VERSION}/gitleaks_8.30.1_linux_x64.tar.gz"

WORKDIR="${RUNNER_TEMP:-/tmp}/gitleaks-bin"
mkdir -p "$WORKDIR"

if [ ! -x "$WORKDIR/gitleaks" ]; then
  curl -sSL --retry 5 --retry-all-errors --retry-delay 3 --max-time 180 \
    -o "$WORKDIR/gitleaks.tar.gz" "$GITLEAKS_TAR"
  echo "${GITLEAKS_SHA256}  $WORKDIR/gitleaks.tar.gz" | sha256sum -c -
  tar -xzf "$WORKDIR/gitleaks.tar.gz" -C "$WORKDIR"
fi
BIN="$WORKDIR/gitleaks"
chmod +x "$BIN"
"$BIN" version

BASE="${1:-}"
if [ -n "$BASE" ]; then
  echo "密钥扫描（只扫本次改动新增行）：${BASE}..HEAD"
  "$BIN" git --no-banner --redact --exit-code 1 -c .gitleaks.toml \
    --log-opts="--diff-filter=AM ${BASE}..HEAD" .
else
  echo "密钥扫描（全量历史）"
  "$BIN" git --no-banner --redact --exit-code 1 -c .gitleaks.toml .
fi
