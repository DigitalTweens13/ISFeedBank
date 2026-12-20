#!/bin/sh
set -eu
cd "$(dirname "$0")"
. ./env.sh
echo "ISFeedBank · http://127.0.0.1:4180/panel/ · Ctrl+C для остановки"
exec python run.py
