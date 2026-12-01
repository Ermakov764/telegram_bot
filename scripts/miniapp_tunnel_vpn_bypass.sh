#!/usr/bin/env sh
# cloudflared при full-tunnel VPN (tun0): трафик к edge Cloudflare — мимо VPN.
# Cursor/Telegram остаются на VPN. Перед запуском: sudo -v
#
#   sh scripts/miniapp_tunnel_vpn_bypass.sh
# или:
#   TUNNEL_PROTOCOL=http2 TUNNEL_VPN_BYPASS=1 sh scripts/miniapp_tunnel.sh
set -e

# edge (argotunnel) + CDN/API quick tunnel (trycloudflare.com, api.trycloudflare.com)
CF_CIDRS="${TUNNEL_CF_CIDRS:-198.41.192.0/24 198.41.200.0/24 104.16.230.0/24 104.16.231.0/24}"
LAN_IF="${TUNNEL_LAN_IF:-}"
RULE_PREF="${TUNNEL_BYPASS_RULE_PREF:-}"
ADDED_CIDRS=""

if [ -z "$LAN_IF" ]; then
  for iface in wlp4s0 eth0 enp0s31f6 eno1; do
    if ip link show "$iface" 2>/dev/null | grep -q 'state UP'; then
      LAN_IF="$iface"
      break
    fi
  done
fi
if [ -z "$LAN_IF" ]; then
  echo "Не найден LAN-интерфейс (Wi‑Fi/Ethernet). Задайте: TUNNEL_LAN_IF=wlp4s0" >&2
  exit 1
fi

GW="$(ip -4 route show dev "$LAN_IF" 2>/dev/null | awk '/^default / {print $3; exit}')"
if [ -z "$GW" ]; then
  GW="$(ip -4 route show table main 2>/dev/null | awk '/^default / {print $3; exit}')"
fi
if [ -z "$GW" ]; then
  echo "Нет default gateway на $LAN_IF. Задайте TUNNEL_LAN_GW=… TUNNEL_LAN_IF=…" >&2
  exit 1
fi
GW="${TUNNEL_LAN_GW:-$GW}"

if [ -z "$RULE_PREF" ]; then
  vpn_pref=""
  for n in $(ip rule show | sed -n 's/^\([0-9]*\):.*lookup 2022.*/\1/p'); do
    vpn_pref="$n"
    break
  done
  if [ -n "$vpn_pref" ] && [ "$vpn_pref" -gt 0 ]; then
    RULE_PREF=$((vpn_pref - 1))
  else
    RULE_PREF=50
  fi
fi

cleanup() {
  for cidr in $ADDED_CIDRS; do
    sudo ip rule del to "$cidr" pref "$RULE_PREF" 2>/dev/null \
      || sudo ip rule del to "$cidr" 2>/dev/null \
      || true
    sudo ip route del "$cidr" via "$GW" dev "$LAN_IF" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

echo "VPN bypass: $CF_CIDRS → via $GW dev $LAN_IF (ip rule pref $RULE_PREF lookup main)" >&2

rule_exists() {
  ip rule show | grep -q "to ${1} .* lookup main"
}

for cidr in $CF_CIDRS; do
  rule_err=""
  if rule_exists "$cidr"; then
    echo "Правило ip rule для $cidr уже есть — используем." >&2
  elif rule_err="$(sudo ip rule add to "$cidr" pref "$RULE_PREF" lookup main 2>&1)"; then
    ADDED_CIDRS="$ADDED_CIDRS $cidr"
  elif printf '%s' "$rule_err" | grep -qiE 'File exists|уже существует|EEXIST'; then
    echo "Правило ip rule для $cidr уже есть — используем." >&2
  else
    echo "Не удалось ip rule для $cidr: $rule_err" >&2
    exit 1
  fi
  if ! sudo ip route replace "$cidr" via "$GW" dev "$LAN_IF"; then
    echo "Не удалось маршрут для $cidr" >&2
    exit 1
  fi
done

route_line="$(ip route get 198.41.200.63 2>/dev/null | head -1 || true)"
echo "Маршрут к edge: $route_line" >&2
case $route_line in
  *tun0*)
    echo "Предупреждение: всё ещё tun0 — задайте TUNNEL_BYPASS_RULE_PREF=40 или split tunnel в VPN-клиенте." >&2
    ;;
esac

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
export TUNNEL_VPN_BYPASS_DONE=1
export TUNNEL_PROTOCOL="${TUNNEL_PROTOCOL:-http2}"
exec sh "${SCRIPT_DIR}/miniapp_tunnel.sh"