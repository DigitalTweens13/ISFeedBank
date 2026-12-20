#!/bin/bash
# Install the release gate once on the existing, initialized team VM.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
[[ $EUID -eq 0 ]] || { echo "Run with sudo"; exit 1; }
team=${1:?Absolute path to the initialized team directory}
[[ $team =~ ^/[a-zA-Z0-9_./-]+$ && -s $team/team.env ]]
state=/var/lib/isfeedbank-auto
bin=/usr/local/lib/isfeedbank
install -d -m 700 "$state/previous-compose" "$bin"
if [[ ! -s $state/current ]]; then
    old=$(cat "$team/deployed-main")
    [[ $old =~ ^[0-9a-f]{40}$ && $(git -c safe.directory="$team/repo" -C "$team/repo" rev-parse HEAD) == "$old" ]]
    path="$team/repo/deploy"
    if [[ ! -f $path/compose.team.yaml ]]; then path="$team/repo/src/individual/FECode"; fi
    cp "$path"/compose*.yaml "$state/previous-compose/"
    printf '%s\n' "$old" > "$state/current"
fi
origin=$(docker exec isfeedbank-team-gateway-1 printenv DEMO_ORIGIN)
certs=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' isfeedbank-team-https-1)
weights=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/models"}}{{.Name}}{{end}}{{end}}' isfeedbank-team-worker-1)
[[ $origin =~ ^https://[a-zA-Z0-9.-]+$ && $certs =~ ^[a-zA-Z0-9_.-]+$ && $weights =~ ^[a-zA-Z0-9_.-]+$ ]]
printf 'TEAM_DIR=%s\nDEMO_ORIGIN=%s\nMODEL_VOLUME=%s\nCERT_VOLUME=%s\n' "$team" "$origin" "$weights" "$certs" > /etc/isfeedbank-auto.env
install -m 700 watch.py release.sh "$bin/"
install -m 644 isfeedbank-update.{service,timer} /etc/systemd/system/
systemd-analyze verify /etc/systemd/system/isfeedbank-update.{service,timer}
systemctl daemon-reload
systemctl enable --now isfeedbank-update.timer
systemctl start isfeedbank-update.service
systemctl is-active isfeedbank-update.timer
echo "Current release $(cat "$state/current")"
