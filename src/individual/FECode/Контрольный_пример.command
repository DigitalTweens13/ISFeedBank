#!/bin/sh
set -eu
cd "$(dirname "$0")"
export ISFEED_SCENARIO=control
exec ./Запустить.command
