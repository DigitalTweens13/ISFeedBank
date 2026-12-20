#!/bin/sh
set -eu
# Separate durable queues for the archive and the control database.
export HOME="$W/.run/rabbit"
if [ "$ISFEED_DB" = "$W/.run/data.sqlite" ]; then
    export HOME="$W/.run/rabbit-control"
fi
mkdir -p "$HOME"
export ERL_EPMD_ADDRESS=127.0.0.1 ERL_EPMD_PORT=14369
export RABBITMQ_BASE="$HOME" RABBITMQ_MNESIA_BASE="$HOME/data" RABBITMQ_LOG_BASE="$HOME/log"
export RABBITMQ_NODENAME=isit@localhost RABBITMQ_PID_FILE="$HOME/isit.pid"
export RABBITMQ_NODE_IP_ADDRESS=127.0.0.1 RABBITMQ_NODE_PORT=5693 RABBITMQ_DIST_PORT=25693
export RABBITMQ_CONFIG_FILE="$HOME/rabbitmq.conf"
export RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS="+S 2:2 -kernel inet_dist_use_interface {127,0,0,1}"
printf 'listeners.tcp.1 = 127.0.0.1:5693\ndistribution.listener.interface = 127.0.0.1\n' > "$RABBITMQ_CONFIG_FILE"
exec "$W/.runtime/rabbit/sbin/rabbitmq-server"
