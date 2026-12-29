#!/usr/bin/env bash
# 用法: bash feishu_send.sh <file_path> <display_name> [text_message]
# 上传任意文件到飞书本会话聊天 + 可选附带一条文本消息
set -euo pipefail

FILE=${1:?file path}
NAME=${2:?display name}
TEXT=${3:-}

ENV=/c/Users/shiel/.hermes/.env
APP_ID=$(grep '^FEISHU_APP_ID=' "$ENV" | cut -d= -f2- | tr -d '\r')
APP_SECRET=$(grep '^FEISHU_APP_SECRET=' "$ENV" | cut -d= -f2- | tr -d '\r')
CHAT_ID=oc_27cdc2ff3bcc32a42f96de7abc204c19

TOKEN=$(curl -s -X POST 'https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal' \
  -H 'Content-Type: application/json' \
  -d "{\"app_id\":\"$APP_ID\",\"app_secret\":\"$APP_SECRET\"}" | python -c "import sys,json;print(json.load(sys.stdin)['tenant_access_token'])")

KEY=$(curl -s -X POST 'https://open.feishu.cn/open-apis/im/v1/files' \
  -H "Authorization: Bearer $TOKEN" \
  -F 'file_type=stream' -F "file_name=$NAME" -F "file=@$FILE" \
  | python -c "import sys,json;d=json.load(sys.stdin);print(d.get('data',{}).get('file_key','') or 'ERR:'+json.dumps(d,ensure_ascii=False)[:400])")
case "$KEY" in ERR:*|"") echo "FAIL upload: $KEY"; exit 2;; esac

R=$(curl -s -X POST "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "{\"receive_id\":\"$CHAT_ID\",\"msg_type\":\"file\",\"content\":\"{\\\"file_key\\\":\\\"$KEY\\\"}\"}")
echo "file_send=$(echo "$R" | python -c "import sys,json;d=json.load(sys.stdin);print(d.get('code'),d.get('msg'))")"

if [ -n "$TEXT" ]; then
  TJSON=$(python -c "import json,sys;print(json.dumps({'text':sys.argv[1]},ensure_ascii=False))" "$TEXT")
  R2=$(curl -s -X POST "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id" \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
    -d "$(python -c "import json,sys;print(json.dumps({'receive_id':sys.argv[1],'msg_type':'text','content':sys.argv[2]},ensure_ascii=False))" "$CHAT_ID" "$TJSON")")
  echo "text_send=$(echo "$R2" | python -c "import sys,json;d=json.load(sys.stdin);print(d.get('code'),d.get('msg'))")"
fi
