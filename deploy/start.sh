#!/bin/sh
# Start the mock tools in the background on 127.0.0.1:8081 (not reachable from outside),
# wait until they answer, then run the agent on the port the host gives us ($PORT).
# --no-access-log: tool URLs contain customer phone numbers, keep them out of the host's logs.
set -e
(cd mock-tools && uvicorn app:app --host 127.0.0.1 --port 8081 --no-access-log) &
for i in $(seq 1 30); do
  python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/health')" 2>/dev/null && break
  sleep 0.5
done
exec uvicorn agent.app:app --host 0.0.0.0 --port "${PORT:-8000}"
