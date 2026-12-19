#!/usr/bin/env bash
set -euo pipefail
image=${1:?supply a tested image}
container=$(docker run -d --network none -e MA_USERNAME=test -e MA_PASSWORD=test "$image")
trap 'docker rm -f "$container" >/dev/null' EXIT
for attempt in {1..20}; do
  if docker exec "$container" python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/health')"; then
    exit 0
  fi
  sleep 1
done
docker logs "$container"
exit 1
