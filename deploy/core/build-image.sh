#!/usr/bin/env bash
# hub/mvp core A: build the aihot-app image from a CLEAN, pinned source tree.
#
# Portability: the source comes from `git archive` of a fixed commit of the AIHOT repo
# (--repo, default: the AIHOT checkout on this host; override per machine), so a dirty
# working tree can never leak into the image. The archive is extracted to a temp dir,
# built there, and removed. Nothing outside the temp dir and the docker image store is touched.
#
# NOTE: the machine already has a cached aihot-app:latest (built 2026-11-16 from a tree
# slightly newer than a040b22: it carries LLM timeout/no-think knobs and a directFetchHosts
# list, but NOT the uncommitted gnews work). For offline verification the cached image is
# used as-is; this script is the reproducible path when a rebuild is wanted.
set -euo pipefail

usage() {
  cat <<'EOF'
用法: deploy/core/build-image.sh [--repo DIR] [--rev REV] [--tag TAG] [--npm-registry URL]
  --repo          AIHOT 仓库路径（默认取环境变量 AIHOT_REPO，未设则为常见工作路径，可用 --repo 覆盖）
  --rev           固定版本（默认 a040b22）
  --tag           输出镜像 tag（默认 aihot-app:hub-mvp）
  --npm-registry  npm 镜像源（国内可用 https://registry.npmmirror.com）
EOF
}

REPO="${AIHOT_REPO:-$HOME/project/AIHOT}" REV="a040b22" TAG="aihot-app:hub-mvp" REGISTRY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) REPO="${2:?}"; shift 2 ;;
    --rev) REV="${2:?}"; shift 2 ;;
    --tag) TAG="${2:?}"; shift 2 ;;
    --npm-registry) REGISTRY="${2:?}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

command -v docker >/dev/null || { echo "需要 docker" >&2; exit 1; }
[ -d "$REPO/.git" ] || { echo "不是 git 仓库: $REPO" >&2; exit 2; }
git -C "$REPO" cat-file -e "${REV}^{commit}" 2>/dev/null || { echo "仓库里没有版本 $REV" >&2; exit 2; }

FULL_REV="$(git -C "$REPO" rev-parse "${REV}^{commit}")"
echo "固定版本: $FULL_REV"

TMP="$(mktemp -d /tmp/aihot-src-XXXXXX)"
trap 'rm -rf "$TMP"' EXIT
# 干净导出：只含该 commit 已提交内容，绝无未提交/未跟踪文件。
git -C "$REPO" archive --format=tar "$FULL_REV" | tar -x -C "$TMP"
# 导出内容里不允许出现 .env（.gitignore 已排除，双保险）
if [ -e "$TMP/.env" ]; then echo "归档里出现 .env，中止" >&2; exit 3; fi

echo "构建镜像 $TAG（这可能占用较多内存，内存紧张时改用已缓存镜像）..."
# shellcheck disable=SC2086
docker build -t "$TAG" ${REGISTRY:+--build-arg NPM_REGISTRY=$REGISTRY} "$TMP"
echo "完成: $TAG（源版本 $FULL_REV）"
