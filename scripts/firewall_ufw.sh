#!/usr/bin/env bash
# Host firewall for the RAG server (Ubuntu ufw). Review before running; needs root.
#
#   sudo scripts/firewall_ufw.sh --users 10.20.0.0/16 --admins 10.20.5.0/24
#
#   * incoming: HTTPS (443) and HTTP (80, redirects to HTTPS) from the users' network;
#     SSH (22) from the administrators' network only; everything else dropped;
#   * outgoing: denied by default (air-gapped server; the containers' network has no
#     route out either, see docker-compose.prod.yml). --allow-out CIDR may be repeated
#     for internal DNS / NTP / backup targets.
# Docker publishes 80/443 itself (DOCKER-USER chain); ufw rules do not filter published
# container ports, so bind them to the server's LAN address with HTTPS_BIND/HTTP_BIND in
# .env and keep the users' network restriction on the network firewall as well.
set -euo pipefail
USERS=""; ADMINS=""; OUT=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --users) USERS="$2"; shift 2 ;;
    --admins) ADMINS="$2"; shift 2 ;;
    --allow-out) OUT+=("$2"); shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
[[ -n "$USERS" && -n "$ADMINS" ]] || { echo "--users and --admins are required" >&2; exit 2; }
ufw --force reset
ufw default deny incoming
ufw default deny outgoing
ufw allow from "$ADMINS" to any port 22 proto tcp
ufw allow from "$USERS" to any port 443 proto tcp
ufw allow from "$USERS" to any port 80 proto tcp
for net in "${OUT[@]}"; do ufw allow out to "$net"; done
ufw --force enable
ufw status verbose
