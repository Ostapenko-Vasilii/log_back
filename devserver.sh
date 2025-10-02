#!/bin/sh
if [ -f .env ]; then
  export $(grep -v '^#' .env | xargs)
fi
source .venv/bin/activate
ngrok-asgi gunicorn --bind 127.0.0.1:5000 app:app
