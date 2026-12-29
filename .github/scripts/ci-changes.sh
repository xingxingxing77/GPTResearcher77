#!/usr/bin/env bash
# 计算本次 CI 要跑到哪一层：改动模块、是否触发第四层完整集成测试、密钥扫描模式与比较基线。
# 输出写入 GITHUB_OUTPUT（本地调试可设 GITHUB_OUTPUT=/dev/stdout）。
#
# 输出：
#   docs_only                                : 本次改动是否只有文档文件（true/false）；true 时工作流跳过全部检查层，只留 ci-gate 通过
#   memory / pipeline / multiagent / backend : 第三层各模块是否要跑（true/false）
#   full                                     : 是否跑第四层完整集成测试
#   base                                     : 对比基线提交（diff 模式用；空表示无可用基线）
#   scan                                     : gitleaks 模式 diff（只扫本次新增行）/ full（全量）/ none（docs_only 跳过）
set -euo pipefail

out() { echo "$1=$2" >> "${GITHUB_OUTPUT:-/dev/stdout}"; }

base=""
scan="diff"
full="false"
no_base="false"
docs_only="false"

# 合并请求带 ci/full 标签 ⇒ 强制跑第四层
if printf '%s' "${PR_LABELS:-[]}" | grep -q '"ci/full"'; then
  full="true"
fi

case "${EVENT_NAME:-}" in
  pull_request)
    base="${PR_BASE:-}"
    # 目标分支是主分支（main）时强制第四层；dev 目标按改动路径判定
    if [ "${PR_BASE_REF:-}" = "main" ]; then
      full="true"
    fi
    ;;
  push)
    base="${PUSH_BEFORE:-}"
    case "$base" in
      0000000000000000000000000000000000000000) base=""; no_base="true" ;;
    esac
    # 合并进开发分支 dev 或主分支 main ⇒ 第四层
    if [ "${REF:-}" = "refs/heads/dev" ] || [ "${REF:-}" = "refs/heads/main" ]; then
      full="true"
    fi
    ;;
  schedule)
    scan="full"
    full="true"
    ;;
  workflow_dispatch)
    scan="full"
    case "${DISPATCH_FULL:-true}" in
      true|1|yes|Yes|TRUE) full="true" ;;
    esac
    ;;
esac

# PR 只比较分叉点之后的改动，避免源分支落后时把主干上的改动算进来
if [ "${EVENT_NAME:-}" = "pull_request" ] && [ -n "$base" ] \
   && git rev-parse --verify "$base^{commit}" >/dev/null 2>&1; then
  mb="$(git merge-base "$base" HEAD 2>/dev/null || true)"
  [ -n "$mb" ] && base="$mb"
fi

if [ -n "$base" ] && ! git rev-parse --verify "$base^{commit}" >/dev/null 2>&1; then
  # 给了基线但本地没有这个提交（浅克隆等）⇒ 无法比较，按最保守处理
  base=""
  no_base="true"
fi

if [ -z "$base" ] && [ "$no_base" != "true" ]; then
  # 定时/手动触发等没有显式基线的场景，与上一提交比较
  if git rev-parse --verify HEAD~1 >/dev/null 2>&1; then
    base="$(git rev-parse HEAD~1)"
  fi
fi

if [ -n "$base" ]; then
  changed="$(git diff --name-only "$base" HEAD)"
else
  # 没有可用基线（新建分支首次推送、浅克隆、基线不可用）按最保守处理：
  # 全部文件都算改动、全量密钥扫描
  changed="$(git ls-files)"
  scan="full"
fi

# 纯文档提交规则：只有 pull_request / push 自动触发且改动全部是文档文件时，
# docs_only=true，工作流跳过所有检查层（ci-gate 因全部 skipped 仍通过）。
# 定时与手动触发保持原行为（始终跑）；没有基线时保守判 false。
if [ "${EVENT_NAME:-}" = "pull_request" ] || [ "${EVENT_NAME:-}" = "push" ]; then
  if [ -n "$base" ] && [ -n "$changed" ]; then
    docs_only="true"
    while IFS= read -r f; do
      [ -z "$f" ] && continue
      case "$f" in
        *.md|*.mdx|*.markdown|*.rst)
          ;;
        *.txt)
          case "$f" in
            *requirements*.txt|*runtime.txt) docs_only="false" ;;
          esac
          ;;
        *)
          docs_only="false" ;;
      esac
    done <<< "$changed"
  fi
fi

memory="false"
pipeline="false"
multiagent="false"
backend="false"
shared="false"
structural="false"

while IFS= read -r f; do
  [ -z "$f" ] && continue
  case "$f" in
    # 共享/核心文件：影响多个模块，四个模块都算改动
    gpt_researcher/context/*|gpt_researcher/config/*|gpt_researcher/events/*|gpt_researcher/agent.py|gpt_researcher/stages/*|gpt_researcher/tools/contract.py|gpt_researcher/tools/executor.py|gpt_researcher/tools/model_gateway.py|backend/server/*|backend/chat/*)
      shared="true" ;;
  esac
  case "$f" in
    gpt_researcher/memory/*|tests/memory/*|tests/integration/test_qdrant_episodic_store_it.py)
      memory="true" ;;
    gpt_researcher/context/*|gpt_researcher/stages/*|gpt_researcher/tools/*|gpt_researcher/agent.py|gpt_researcher/actions/*|gpt_researcher/retrievers/*|gpt_researcher/scraper/*|gpt_researcher/llm_provider/*|gpt_researcher/events/*|gpt_researcher/config/*|tests/context/*|tests/stages/*|tests/tools/*|tests/working_memory/*|tests/agent/*|tests/actions/*|tests/retrievers/*|tests/scraper/*|tests/eval_scorers/*|tests/config/*|tests/document/*|tests/events/*|tests/llm_provider/*|tests/utils/*)
      pipeline="true" ;;
    multi_agents/*|tests/multi_agents/*)
      multiagent="true" ;;
    backend/*|tests/backend/*|tests/integration/test_backend_api_it.py)
      backend="true" ;;
  esac
  case "$f" in
    # 结构性改动：构建/依赖/前端清单/测试基座/共享核心 → 触发第四层
    pyproject.toml|setup.py|requirements.txt|requirements-ci.txt|Dockerfile|Dockerfile.fullstack|docker-compose.yml|frontend/nextjs/package.json|frontend/nextjs/package-lock.json|tests/integration/*|tests/context/golden_harness.py|tests/multi_agents/ma_harness.py|tests/fixtures/*)
      structural="true" ;;
  esac
done <<< "$changed"

if [ "$shared" = "true" ]; then
  memory="true"
  pipeline="true"
  multiagent="true"
  backend="true"
fi

if [ "$structural" = "true" ]; then
  full="true"
fi

if [ "$full" = "true" ]; then
  memory="true"
  pipeline="true"
  multiagent="true"
  backend="true"
fi

if [ "$docs_only" = "true" ]; then
  memory="false"
  pipeline="false"
  multiagent="false"
  backend="false"
  full="false"
  scan="none"
fi

out docs_only "$docs_only"
out memory "$memory"
out pipeline "$pipeline"
out multiagent "$multiagent"
out backend "$backend"
out full "$full"
out base "$base"
out scan "$scan"
