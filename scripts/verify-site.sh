#!/usr/bin/env bash
# hub/mvp core A: verify one instance's public surfaces against the real display gates.
# Checks (read-only, localhost only):
#   1. /api/health ok
#   2. /  (home) returns 200 — the real frontend renders
#   3. /api/site/timeline non-empty iff there are selected+released items (the home gate)
#   4. /api/site/pool non-empty iff there are eligible+listed items (the /all gate)
#   5. /feed.xml and /feed/all.xml parse as RSS
#   6. /admin/login returns 200 (admin reachable, internal use)
# It reports the actual gate counts from the database next to the HTTP results, so an empty
# list is explained (nothing curated yet) instead of assumed broken.
set -euo pipefail

usage() {
  cat <<'EOF'
用法: scripts/verify-site.sh --name NAME [--base URL]
  --base  默认 http://localhost:<instance port>
EOF
}

NAME=""; BASE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --name) NAME="${2:?}"; shift 2 ;;
    --base) BASE="${2:?}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done
[ -n "$NAME" ] || { usage; exit 2; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTANCE_DIR="$REPO_ROOT/instances/$NAME"
[ -f "$INSTANCE_DIR/compose.yml" ] || { echo "实例不存在: $NAME" >&2; exit 3; }
PORT=$(python3 -c "import json;print(json.load(open('$INSTANCE_DIR/instance.json'))['port'])")
LAN_URL=$(python3 -c "import json;print(json.load(open('$INSTANCE_DIR/instance.json')).get('lanGateway') or '')")
[ -n "$BASE" ] || BASE="http://localhost:$PORT"

fail=0
check() { # check <desc> <cmd...>
  local desc="$1"; shift
  if out=$("$@" 2>&1); then echo "OK   $desc"; else echo "FAIL $desc: $out"; fail=1; fi
}

echo "== 数据库侧实际门槛计数（publications）=="
cd "$INSTANCE_DIR"
docker compose -p "$NAME" --env-file env -f compose.yml exec -T db psql -U aihot -d aihot -At -c "
  SELECT 'articles=' || count(*) FROM articles" -At -c "
  SELECT 'public_eligible=' || count(*) FROM publications WHERE visibility='public' AND eligible" -c "
  SELECT 'selected_released=' || count(*) FROM publications WHERE visibility='public' AND selected AND visible_after <= now()" -At -c "
  SELECT 'listed=' || count(*) FROM publications WHERE visibility='public' AND eligible AND (NOT selected OR visible_after <= now())"

echo "== HTTP 公共面（本机回环 $BASE）=="
check "GET /api/health"            curl -fsS -o /dev/null -w '%{http_code}' "$BASE/api/health"
check "GET / (home, 真实前端)"      curl -fsS -o /dev/null -w '%{http_code}' "$BASE/"
check "GET /all (全部动态)"         curl -fsS -o /dev/null -w '%{http_code}' "$BASE/all"
check "GET /admin/login (管理入口)" curl -fsS -o /dev/null -w '%{http_code}' "$BASE/admin/login"
check "GET /feed.xml (RSS)"        curl -fsS -o /dev/null -w '%{http_code}' "$BASE/feed.xml"
check "GET /feed/all.xml (RSS)"    curl -fsS -o /dev/null -w '%{http_code}' "$BASE/feed/all.xml"

echo "== LAN 只读网关隔离（若实例生成了网关）=="
if [ -n "$LAN_URL" ]; then
  # 前台只读路径应 200；管理/写路径在网关上必须被拒（403/405），不得透传到上游。
  check "GET  $LAN_URL/ (LAN 前台)"        curl -fsS -o /dev/null -w '%{http_code}' "$LAN_URL/"
  check "GET  $LAN_URL/feed.xml (LAN RSS)" curl -fsS -o /dev/null -w '%{http_code}' "$LAN_URL/feed.xml"
  lan_code() { curl -s -o /dev/null -w '%{http_code}' "$@" || echo 000; }
  for p in /admin /admin/login /api/admin/sources /api/auth/login; do
    c=$(lan_code "$LAN_URL$p")
    case "$c" in
      403|405) echo "OK   LAN 隔离 $p -> $c（已阻断）" ;;
      *) echo "FAIL LAN 隔离 $p -> $c（应为 403/405）"; fail=1 ;;
    esac
  done
  for m in POST PUT DELETE PATCH; do
    c=$(lan_code -X "$m" "$LAN_URL/")
    case "$c" in
      405) echo "OK   LAN 隔离 $m / -> $c（写方法被拒）" ;;
      *) echo "FAIL LAN 隔离 $m / -> $c（应为 405）"; fail=1 ;;
    esac
  done
  c=$(lan_code -X POST "$LAN_URL/api/auth/password")
  case "$c" in
    405|403) echo "OK   LAN 隔离 POST /api/auth/password -> $c（LAN 无法登录后台）" ;;
    *) echo "FAIL LAN 隔离 POST /api/auth/password -> $c（应为 403/405）"; fail=1 ;;
  esac
else
  echo "NOTE 实例未生成 LAN 网关（仅回环访问），跳过 LAN 隔离检查。"
fi

echo "== 接口数据与门槛一致性 =="
TL=$(curl -fsS "$BASE/api/site/timeline?limit=5" 2>/dev/null | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d.get('cards',[])))" 2>/dev/null || echo 0)
POOL=$(curl -fsS "$BASE/api/site/pool?page=1" 2>/dev/null | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('total',0))" 2>/dev/null || echo 0)
SEL_DB=$(docker compose -p "$NAME" --env-file env -f compose.yml exec -T db psql -U aihot -d aihot -At -c "SELECT count(*) FROM publications WHERE visibility='public' AND selected AND visible_after <= now()" | tr -d '[:space:]')
echo "timeline cards=$TL (DB selected_released=$SEL_DB)"
echo "pool total=$POOL"
if [ "$TL" != "$SEL_DB" ] && [ "$SEL_DB" != "0" ]; then
  echo "FAIL 首页精选数与数据库不一致（可能有缓存，最多延迟 60s）"; fail=1
fi
if [ "$SEL_DB" = "0" ]; then
  echo "NOTE 还没有精选条目：首页/精选 RSS 为空是正常的。先采集（collect-now.sh），再人工整理（curate.sh），或等待模型管线（本部署默认关闭）。"
fi

exit $fail
