#!/usr/bin/env bash
# Start the bot inside a tmux session named sgcarpark.
#
#   ./run.sh          start it, or attach if it is already running
#   ./run.sh restart  stop the session and start a fresh one
#   ./run.sh stop     kill the session
#   ./run.sh logs     tail the log file without attaching
#
# Attach later with: tmux attach -t sgcarpark
# Detach again with: Ctrl-b then d

set -euo pipefail

SESSION="${TMUX_SESSION:-sgcarpark}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${PYTHON:-$DIR/.venv/bin/python}"
LOG_DIR="$DIR/logs"
LOG_FILE="$LOG_DIR/bot.log"

command -v tmux >/dev/null || { echo "tmux is not installed. Run: sudo apt install tmux"; exit 1; }
[ -x "$PYTHON" ] || { echo "No interpreter at $PYTHON. Create the venv first, see README.md"; exit 1; }
[ -f "$DIR/.env" ] || { echo "No .env found in $DIR. Copy .env.example and fill it in."; exit 1; }

mkdir -p "$LOG_DIR"

start() {
  if tmux has-session -t "$SESSION" 2>/dev/null; then
    echo "Session $SESSION is already running. Attaching."
    tmux attach -t "$SESSION"
    return
  fi
  tmux new-session -d -s "$SESSION" -c "$DIR" \
    "$PYTHON -u bot.py 2>&1 | tee -a '$LOG_FILE'"
  echo "Started in tmux session $SESSION. Attach with: tmux attach -t $SESSION"
}

stop() {
  if tmux has-session -t "$SESSION" 2>/dev/null; then
    tmux kill-session -t "$SESSION"
    echo "Stopped $SESSION."
  else
    echo "Session $SESSION is not running."
  fi
}

case "${1:-start}" in
  start)   start ;;
  stop)    stop ;;
  restart) stop || true; sleep 1; start ;;
  logs)    touch "$LOG_FILE"; tail -f "$LOG_FILE" ;;
  status)
    if tmux has-session -t "$SESSION" 2>/dev/null; then
      echo "Running."
    else
      echo "Not running."
      exit 1
    fi
    ;;
  *) echo "Usage: $0 {start|stop|restart|logs|status}"; exit 1 ;;
esac
