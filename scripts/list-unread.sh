#!/usr/bin/env bash
# hub/mvp core A: list real collected articles of one instance that are not public yet,
# so the executing Agent can read their real text and hand-edit the curation file.
# Read-only. Prints JSON lines: articleId, url, title, publishedAt, processingState, hasBody.
set -euo pipefail

usage() {
  cat <<'EOF'
用法: scripts/list-unread.sh --name NAME [--limit N] [--state STATE]
  --state  new|analyzed|failed|blocked|skipped（默认全部未公开的）
EOF
}

NAME=""; LIMIT=50; STATE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --name) NAME="${2:?}"; shift 2 ;;
    --limit) LIMIT="${2:?}"; shift 2 ;;
    --state) STATE="${2:?}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done
[ -n "$NAME" ] || { usage; exit 2; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTANCE_DIR="$REPO_ROOT/instances/$NAME"
[ -f "$INSTANCE_DIR/compose.yml" ] || { echo "实例不存在: $NAME" >&2; exit 3; }
case "$LIMIT" in ''|*[!0-9]*) echo "limit 须为数字" >&2; exit 2 ;; esac

cd "$INSTANCE_DIR"
if [ -n "$STATE" ]; then
  docker compose -p "$NAME" --env-file env -f compose.yml exec -T db psql -U aihot -d aihot -At -c "
    SELECT json_build_object('articleId', a.id, 'url', a.url, 'title', a.title,
      'publishedAt', a.published_at, 'processingState', a.processing_state,
      'hasBody', (coalesce(a.body_text,'') <> ''), 'excerpt', left(coalesce(a.excerpt,''), 300))
    FROM articles a LEFT JOIN publications p ON p.article_id = a.id
    WHERE p.article_id IS NULL AND a.processing_state = '$STATE'
    ORDER BY a.discovered_at DESC LIMIT $LIMIT"
else
  docker compose -p "$NAME" --env-file env -f compose.yml exec -T db psql -U aihot -d aihot -At -c "
    SELECT json_build_object('articleId', a.id, 'url', a.url, 'title', a.title,
      'publishedAt', a.published_at, 'processingState', a.processing_state,
      'hasBody', (coalesce(a.body_text,'') <> ''), 'excerpt', left(coalesce(a.excerpt,''), 300))
    FROM articles a LEFT JOIN publications p ON p.article_id = a.id
    WHERE p.article_id IS NULL
    ORDER BY a.discovered_at DESC LIMIT $LIMIT"
fi
