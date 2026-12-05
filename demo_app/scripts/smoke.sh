#!/bin/sh
# usage: smoke.sh URL  — 5 attempts, 3s apart
for i in 1 2 3 4 5; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "$1" || echo 000)
  [ "$code" = "200" ] && echo "smoke: ok" && exit 0
  echo "smoke: attempt $i/5 got HTTP $code"; sleep 3
done
exit 1
