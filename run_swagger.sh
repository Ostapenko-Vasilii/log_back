#!/bin/bash
set -e
echo "--- Activating Python virtual environment ---"
source .venv/bin/activate
echo "--- Starting gunicorn server on 0.0.0.0:$PORT ---"
# The 'exec' command replaces the shell with the gunicorn process.
exec .venv/bin/gunicorn \
    --worker-class geventwebsocket.gunicorn.workers.GeventWebSocketWorker \
    -w 1 \
    --bind "0.0.0.0:$PORT" \
    app:app
