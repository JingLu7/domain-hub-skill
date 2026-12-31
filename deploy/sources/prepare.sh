#!/usr/bin/env bash
# prepare.sh —— domain-hub-skill deploy/sources 统一准备脚本(只下载/校验/生成配置,不启动服务)。
#
# 子命令:
#   prepare.sh web2rss                 拉取 JingLu7/web2rss 固定 commit dd11f9f 干净归档并解包
#   prepare.sh we-mp-rss               拉取 JingLu7/we-mp-rss 固定 commit 5011c08b 干净归档并解包
#                                      (默认部署=从该 fork 构建,上下文就绪;上游镜像为备选)
#   prepare.sh secrets                 生成 deploy/sources/.env(随机 secret;已存在则不覆盖)
#   prepare.sh authorize-we-mp-rss     交互确认后写入授权标记(未确认不写,we-mp-rss 拒启)
#   prepare.sh revoke-we-mp-rss        删除授权标记(we-mp-rss 恢复拒启)
#   prepare.sh network [网络名]         检查/创建与独立 AIHOT 实例互通的 docker 网络(默认 aihot-net)
#   prepare.sh check                   静态自检:归档完整性/校验和/compose 语法(不拉镜像不跑服务)
#
# 纪律:
#   - 下载一律进 deploy/sources/.cache/(已 gitignore),不写系统盘根目录之外的路径由调用者保证;
#   - 不创建任何符号链接(绝对/相对都不建);
#   - 不读不写任何既有 .env/凭据;secrets 子命令只新建本目录 .env;
#   - 不挂载任何旧目录,compose 卷全部为命名卷;
#   - 不启动任何服务、不拉大镜像(check 只做 compose config 与本地文件校验)。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CACHE="$HERE/.cache"
ENV_FILE="$HERE/.env"
AUTH_FILE="$HERE/we-mp-rss/.authorized"

# ── 固定版本(钉死,改动须同步更新校验和)────────────────────────────────────
W2RSS_REPO="JingLu7/web2rss"
W2RSS_COMMIT="dd11f9f9f68b7cd0412b46283d26f7778bf0ee02"
W2RSS_SHA256="cae49da173805a35baa0cdca04a938c5b4f01b65d55290c1378277efaa09759a"

WEMP_REPO="JingLu7/we-mp-rss"
WEMP_COMMIT="5011c08b7c7e038d0fd3fb244ecaf3dede983bdf"
WEMP_SHA256="2981bac4fa7eefa11ab8a8811749b4d4ac94c4bffb45104c97c6d9455c8ff869"

log() { printf '[prepare] %s\n' "$*"; }
die() { printf '[prepare][ERROR] %s\n' "$*" >&2; exit 1; }

# 下载固定 commit 干净归档(codeload tar.gz,无 .git、无工作区残留)并校验。
fetch_archive() {
  local repo="$1" commit="$2" sha="$3" tag="$4"
  local dest="$CACHE/${tag}.tar.gz"
  mkdir -p "$CACHE"
  if [ -f "$dest" ]; then
    log "归档已存在: $dest(校验中)"
  else
    log "下载 $repo@$commit -> $dest"
    curl -sL --fail --retry 3 --retry-delay 2 -o "$dest.part" \
      "https://codeload.github.com/$repo/tar.gz/$commit" \
      || { rm -f "$dest.part"; die "下载失败: $repo@$commit"; }
    mv "$dest.part" "$dest"
  fi
  local actual
  actual="$(sha256sum "$dest" | awk '{print $1}')"
  [ "$actual" = "$sha" ] || die "校验和不符: 期望 $sha 实际 $actual($dest)"
  log "sha256 校验通过"
  echo "$dest"
}

extract_archive() {
  local archive="$1" outdir="$2" marker="$3"
  if [ -d "$outdir/$marker" ]; then
    log "已解包: $outdir/$marker"
    return 0
  fi
  mkdir -p "$outdir"
  tar -xzf "$archive" -C "$outdir"
  [ -d "$outdir/$marker" ] || die "解包后未找到 $marker(归档结构异常)"
  log "解包完成: $outdir/$marker"
}

cmd_web2rss() {
  local archive srcdir
  archive="$(fetch_archive "$W2RSS_REPO" "$W2RSS_COMMIT" "$W2RSS_SHA256" web2rss-dd11f9f)"
  extract_archive "$archive" "$CACHE/web2rss-dd11f9f" "web2rss-$W2RSS_COMMIT"
  srcdir="$CACHE/web2rss-dd11f9f/web2rss-$W2RSS_COMMIT"
  # 把项目侧 Dockerfile 复制进构建上下文(复制而非软链——纪律禁软链)。
  cp "$HERE/web2rss/Dockerfile" "$srcdir/Dockerfile"
  log "web2rss 源码+Dockerfile 就绪。构建:cd web2rss && docker compose --profile api build"
}

cmd_wemp() {
  local archive
  archive="$(fetch_archive "$WEMP_REPO" "$WEMP_COMMIT" "$WEMP_SHA256" wemp-5011c08)"
  extract_archive "$archive" "$CACHE/wemp-5011c08" \
    "we-mp-rss-$WEMP_COMMIT"
  # fork 自带 Dockerfile(真实构建依赖:base-full 基础镜像+install.sh+requirements.txt+
  # playwright 浏览器),构建上下文即解出的源码树,项目侧不再另造 Dockerfile。
  local srcdir="$CACHE/wemp-5011c08/we-mp-rss-$WEMP_COMMIT"
  [ -f "$srcdir/Dockerfile" ] || die "归档内缺 Dockerfile(fork 结构异常)"
  log "we-mp-rss fork 源码+自带 Dockerfile 就绪(默认部署=从 fork 构建)。"
  log "构建: cd we-mp-rss && docker compose --profile wemp build(需先拉基础镜像 ghcr.io/rachelos/base-full:latest,"
  log "      GitHub/ghcr 直连不畅时按 README「代理」节临时处理,勿改全局代理)。"
  log "备选(仅 fork 构建不可行时): docker compose --profile wemp-upstream up -d 用上游镜像 ghcr.io/rachelos/we-mp-rss:1.4.5。"
}

cmd_secrets() {
  if [ -f "$ENV_FILE" ]; then
    die "$ENV_FILE 已存在,不覆盖。如需重生成请先人工处理(本脚本不删除既有文件)。"
  fi
  local secret pass user
  secret="$(openssl rand -hex 32)"
  pass="$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-20)"
  user="admin"
  umask 077
  cat > "$ENV_FILE" <<EOF
# deploy/sources 环境配置 —— prepare.sh secrets 生成于 $(date -u +%FT%TZ)
# 已被 .gitignore 排除;勿提交、勿复制进版本库、勿填入 164 等任何既有实例凭据。

# ── we-mp-rss ──
# JWT 签名密钥(随机)
WEMP_SECRET_KEY=$secret
# 管理界面登录账号(首次启动 init 创建;登录后请立即在界面内确认)
WEMP_USERNAME=$user
WEMP_PASSWORD=$pass
# 首次登录后建议改密:删卷重建或走界面改密,勿只改本文件。

# ── web2rss ──
# 以下为可选项,取消注释并按需填值(默认全不启用):
# W2RSS_ALLOW_PRIVATE=1          # 允许订阅私网源(仅内网可信环境)
# OLLAMA_URL=http://127.0.0.1:11434   # 容器内指向宿主 ollama
# W2RSS_DSH_BIN=/path/to/dsh-cli.js   # 容器内可见的 dsh 入口
# W2RSS_NOTIFY_WEBHOOK=          # 告警推送(默认空=只落库)
EOF
  chmod 600 "$ENV_FILE"
  log "已生成 $ENV_FILE(权限 600)。请自行保管,勿外发。"
}

cmd_authorize() {
  [ -f "$ENV_FILE" ] || die "先运行 prepare.sh secrets 生成 .env"
  if [ -f "$AUTH_FILE" ]; then
    log "授权标记已存在: $AUTH_FILE"
    return 0
  fi
  printf '即将启用 we-mp-rss(微信公众号采集)。确认已知悉:\n  1) 需人工扫码完成公众号授权后方可采集;\n  2) 本 profile 不占宿主默认端口、不挂载旧目录;\n输入 yes 确认: '
  read -r ans
  [ "$ans" = "yes" ] || die "未确认,不写入授权标记。"
  mkdir -p "$(dirname "$AUTH_FILE")"
  {
    echo "authorized_at=$(date -u +%FT%TZ)"
    echo "authorized_by=$(id -un)@$(hostname)"
    echo "note=we-mp-rss opt-in profile;login+QR authorization required before any fetching"
  } > "$AUTH_FILE"
  chmod 600 "$AUTH_FILE"
  log "授权标记已写入 $AUTH_FILE"
}

cmd_revoke() {
  if [ -f "$AUTH_FILE" ]; then
    rm -f "$AUTH_FILE"
    log "授权标记已删除(we-mp-rss 将拒绝启动)"
  else
    log "无授权标记,无需操作"
  fi
}

cmd_network() {
  local net="${1:-aihot-net}"
  if docker network inspect "$net" >/dev/null 2>&1; then
    log "网络 $net 已存在"
  else
    log "创建网络 $net(bridge;供与独立 AIHOT 实例按私网 DNS/容器名互通)"
    docker network create "$net"
  fi
  log "互通用法:独立 AIHOT 实例与本 profile 加入同一网络后,"
  log "  - compose 内把 aihot-net 改为 external:true 并 name:$net;"
  log "  - 或以该实例的私网 DNS/容器名直接访问(如 http://<aihot-host>:<port>)。"
}

cmd_check() {
  local fail=0 tag want f got
  # 1) 归档完整性
  for pair in "web2rss-dd11f9f:$W2RSS_SHA256" "wemp-5011c08:$WEMP_SHA256"; do
    tag="${pair%%:*}"; want="${pair##*:}"; f="$CACHE/${tag}.tar.gz"
    if [ -f "$f" ]; then
      got="$(sha256sum "$f" | awk '{print $1}')"
      if [ "$got" = "$want" ]; then log "OK 归档 $tag"; else log "FAIL 归档 $tag 校验和"; fail=1; fi
    else
      log "SKIP 归档 $tag 未下载(prepare.sh 对应子命令)"
    fi
  done
  # 2) 无符号链接(纪律:禁绝对软链,这里连相对软链也不建)
  if find "$HERE" -type l | grep -q .; then
    log "FAIL 发现符号链接: $(find "$HERE" -type l | head -3)"; fail=1
  else
    log "OK 无符号链接"
  fi
  # 3) compose 语法(静态渲染,不拉镜像不启动)。
  #    we-mp-rss 的 ${VAR:?} 门控在缺 .env 时必然报错——这是设计行为;
  #    这里用临时 dummy 变量渲染以校验语法本身,不读写真实 .env。
  for c in web2rss/docker-compose.yaml we-mp-rss/docker-compose.yaml; do
    if (cd "$HERE" && WEMP_SECRET_KEY=check WEMP_PASSWORD=check \
        docker compose -f "$c" config >/dev/null 2>&1); then
      log "OK compose 语法 $c"
    else
      log "FAIL compose 语法 $c"; (cd "$HERE" && WEMP_SECRET_KEY=check WEMP_PASSWORD=check \
        docker compose -f "$c" config 2>&1 | tail -5); fail=1
    fi
  done
  # 4) .env 不应入库
  if git -C "$HERE" check-ignore -q .env 2>/dev/null || grep -qx '.env' "$HERE/.gitignore" 2>/dev/null; then
    log "OK .env 已被忽略"
  else
    log "WARN .env 忽略规则未确认(检查 .gitignore)"; fi
  [ "$fail" -eq 0 ] && log "check 全部通过" || die "check 存在失败项"
}

usage() { sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

case "${1:-}" in
  web2rss) cmd_web2rss ;;
  we-mp-rss) cmd_wemp ;;
  secrets) cmd_secrets ;;
  authorize-we-mp-rss) cmd_authorize ;;
  revoke-we-mp-rss) cmd_revoke ;;
  network) shift; cmd_network "${1:-}" ;;
  check) cmd_check ;;
  -h|--help|help) usage ;;
  *) usage; exit 1 ;;
esac
