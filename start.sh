#!/usr/bin/env bash
set -euo pipefail

RED='\033[0;31m'
CYAN='\033[0;36m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
NC='\033[0m'

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

find_python() {
  local candidate
  for candidate in "${VIGIL_PYTHON:-}" python3.13 python3.12 python3.11 python3 python; do
    [[ -z "$candidate" ]] && continue
    command -v "$candidate" >/dev/null 2>&1 || continue
    "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1 || continue
    command -v "$candidate"
    return 0
  done
  return 1
}

HOST="127.0.0.1"
PORT=8787
LANG=""
BROWSER=""

usage() {
  echo "Usage: $0 [--host HOST] [--port PORT] [--lang en|zh|ja] [--no-browser]"
  exit 0
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host)   HOST="$2"; shift 2 ;;
    --port)   PORT="$2"; shift 2 ;;
    --lang)   LANG="$2"; shift 2 ;;
    --no-browser) BROWSER="0"; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown flag: $1"; usage ;;
  esac
done

if [[ -z "$BROWSER" ]]; then
  BROWSER="1"
fi

BROWSER_OPEN_CMD=""
if [[ "$BROWSER" == "1" ]]; then
  if command -v open >/dev/null 2>&1; then
    BROWSER_OPEN_CMD="open"
  elif command -v xdg-open >/dev/null 2>&1; then
    BROWSER_OPEN_CMD="xdg-open"
  elif command -v start >/dev/null 2>&1; then
    BROWSER_OPEN_CMD="start"
  fi
fi

if [[ -z "$LANG" ]]; then
  SYSLANG="${LANG:-${LC_ALL:-${LANG:-}}}"
  case "$SYSLANG" in
    zh*|zh-CN|zh-TW|zh-HK|zh-SG) LANG="zh" ;;
    ja*|ja-JP)                     LANG="ja" ;;
    *)                              LANG="en" ;;
  esac
fi

echo -e "${CYAN}Language: ${LANG}${NC}"

need_setup=false

# Always use the venv-local python/vigil, never a global install.  The source
# directory comes first so a copied project cannot accidentally start a stale
# editable installation from another worktree.

VENV_BIN="$SCRIPT_DIR/.venv/bin"
PY="$VENV_BIN/python"
if [[ ! -x "$PY" ]] && [[ -x "$SCRIPT_DIR/.venv/Scripts/python.exe" ]]; then
  VENV_BIN="$SCRIPT_DIR/.venv/Scripts"
  PY="$VENV_BIN/python.exe"
fi
VIGIL="$VENV_BIN/vigil"

if [[ -x "$PY" ]] && ! "$PY" -c 'pass' >/dev/null 2>&1; then
  echo -e "${YELLOW}The bundled virtual environment is not runnable here. Recreating it.${NC}"
  rm -rf "$SCRIPT_DIR/.venv"
fi

if [[ ! -x "$PY" ]]; then
  if ! PYTHON="$(find_python)"; then
    echo -e "${RED}Python 3.11 or newer is required. Install python3 or set VIGIL_PYTHON.${NC}"
    exit 1
  fi
  echo -e "${CYAN}Creating virtual environment with $(basename "$PYTHON")...${NC}"
  "$PYTHON" -m venv .venv
  if [[ ! -x "$PY" ]] && [[ -x "$SCRIPT_DIR/.venv/Scripts/python.exe" ]]; then
    VENV_BIN="$SCRIPT_DIR/.venv/Scripts"
    PY="$VENV_BIN/python.exe"
    VIGIL="$VENV_BIN/vigil"
  fi
  need_setup=true
fi

export PATH="$SCRIPT_DIR/.venv/bin:$PATH"
export PYTHONPATH="$SCRIPT_DIR/src${PYTHONPATH:+:$PYTHONPATH}"
# A headless process can block on macOS Keychain authorization. VIGIL's
# encrypted local vault is owner-readable only and avoids that startup block.
export PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring"

if [[ ! -x "$VIGIL" ]] || ! "$PY" -c "from pathlib import Path; import vigil; assert Path(vigil.__file__).resolve().is_relative_to(Path.cwd())" 2>/dev/null; then
  echo -e "${CYAN}Installing VIGIL into the virtual environment...${NC}"
  "$PY" -m pip install -e ".[tests]" -q 2>&1 | tail -5
  need_setup=true
fi

DEMESNE="${HOME}/.local/share/vigil"
if [[ ! -d "${DEMESNE}/hearth" ]]; then
  echo -e "${CYAN}First run detected — building the VIGIL demesne...${NC}"
  need_setup=true
fi

if [[ "$need_setup" == "true" ]]; then
  echo -e "${CYAN}Running Vigil bootstrap...${NC}"
  "$VIGIL" env setup --yes || {
    echo -e "${RED}Bootstrap failed — check logs above.${NC}"
    exit 1
  }
fi

PIDFILE="/tmp/vigil-web-${PORT}.pid"
CAPABILITY_FILE="${DEMESNE}/hearth/dashboard-capability.url"
if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo -e "${YELLOW}VIGIL already running on port ${PORT}.${NC}"
  if [[ -s "$CAPABILITY_FILE" ]]; then
    URL="$(head -n 1 "$CAPABILITY_FILE")"
    if [[ "$URL" != "http://${HOST}:${PORT}/?token="* ]]; then
      echo -e "${RED}The owner URL belongs to a different dashboard instance. Stop and restart this port to create a fresh capability.${NC}"
      exit 1
    fi
    echo -e "${GREEN}Opening the authenticated dashboard URL.${NC}"
    if [[ "$BROWSER" == "1" ]] && [[ -n "$BROWSER_OPEN_CMD" ]]; then
      "$BROWSER_OPEN_CMD" "$URL" 2>/dev/null || true
    else
      echo -e "${GREEN}${URL}${NC}"
    fi
  else
    echo -e "${RED}The running dashboard did not expose its owner URL. Stop it and run this script again.${NC}"
    exit 1
  fi
  exit 0
fi

# Another dashboard on a different port shares this demesne and its capability
# file, which strands browser tabs still pointed at the older instance.
if command -v pgrep >/dev/null 2>&1; then
  OTHERS="$(pgrep -fl "vigil web --host" 2>/dev/null | grep -v -- "--port ${PORT} " || true)"
  if [[ -n "$OTHERS" ]]; then
    echo -e "${YELLOW}Warning: another VIGIL dashboard instance is running:${NC}"
    echo "$OTHERS"
    echo -e "${YELLOW}Browser tabs opened from it keep a stale capability URL. Consider stopping it first.${NC}"
  fi
fi

# The pid file can vanish (reboot, /tmp cleanup) while the dashboard process
# survives, so the "already running" check above passes and a fresh start
# collides with Errno 48. Detect any listener still bound to the port and stop
# it when it belongs to VIGIL; otherwise fail fast instead of fighting over it.
if command -v lsof >/dev/null 2>&1; then
  STALE_PIDS="$(lsof -nP -t -iTCP:"${PORT}" -sTCP:LISTEN 2>/dev/null || true)"
  if [[ -n "$STALE_PIDS" ]]; then
    OWNERS="$(ps -p ${STALE_PIDS//$'\n'/ } -o command= 2>/dev/null || true)"
    if grep -qi 'vigil' <<<"$OWNERS"; then
      echo -e "${YELLOW}Stopping a stale VIGIL dashboard still bound to port ${PORT}...${NC}"
      kill $STALE_PIDS 2>/dev/null || true
      for _ in {1..20}; do
        kill -0 $STALE_PIDS 2>/dev/null || break
        sleep 0.1
      done
      kill -9 $STALE_PIDS 2>/dev/null || true
    else
      echo -e "${RED}Port ${PORT} is used by another program:${NC}"
      echo "$OWNERS"
      exit 1
    fi
  fi
fi

rm -f "$CAPABILITY_FILE"
echo -e "${GREEN}Starting VIGIL with localhost-only access.${NC}"

cleanup() {
  if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    kill "$(cat "$PIDFILE")" 2>/dev/null || true
  fi
  rm -f "$PIDFILE"
}
trap cleanup EXIT

nohup "$VIGIL" web --host "$HOST" --port "$PORT" --lang "$LANG" --no-browser > /tmp/vigil-web.log 2>&1 &
echo $! > "$PIDFILE"

sleep 1.2

if ! kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo -e "${RED}Failed to start. See /tmp/vigil-web.log${NC}"
  cat /tmp/vigil-web.log
  exit 1
fi

for _ in {1..30}; do
  if [[ -s "$CAPABILITY_FILE" ]]; then
    break
  fi
  sleep 0.2
done

if [[ ! -s "$CAPABILITY_FILE" ]]; then
  echo -e "${RED}Dashboard started but did not create its owner URL. See /tmp/vigil-web.log${NC}"
  exit 1
fi

URL="$(head -n 1 "$CAPABILITY_FILE")"
echo -e "${GREEN}Dashboard ready. Opening the authenticated localhost URL.${NC}"

if [[ "$BROWSER" == "1" ]] && [[ -n "$BROWSER_OPEN_CMD" ]]; then
  "$BROWSER_OPEN_CMD" "$URL" 2>/dev/null || true
else
  echo -e "${GREEN}${URL}${NC}"
fi

wait "$(cat "$PIDFILE")"
