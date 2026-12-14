#!/usr/bin/env bash
# Aduana IA - blindaje del VPS (Ubuntu 24.04). Correr como root, una vez.
# Uso: IP_TRONCAL=1.2.3.4 bash seguridad/instalar.sh
set -euo pipefail
: "${IP_TRONCAL:?Falta IP_TRONCAL (IP del proveedor SIP)}"
DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "== Firewall (ufw): SIP y audio solo desde la troncal; API solo por HTTPS"
apt-get update -q && apt-get install -y -q ufw fail2ban
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw allow 80/tcp   # Caddy: certificado de Let's Encrypt
ufw allow 443/tcp  # API por HTTPS
ufw allow from "$IP_TRONCAL" to any port 5060 proto udp
ufw allow from "$IP_TRONCAL" to any port 10000:10200 proto udp
ufw --force enable   # el 8080 queda cerrado: la API escucha solo en 127.0.0.1

echo "== Fail2Ban"
sed -e "s#/srv/aduana-ia/servidor#$DIR#g" -e "s#<IP_PROVEEDOR_TRONCAL>#$IP_TRONCAL#" \
    "$DIR/seguridad/fail2ban/asterisk-aduana.local" > /etc/fail2ban/jail.d/asterisk-aduana.local
systemctl enable --now fail2ban && systemctl restart fail2ban

echo "== Bouncer de CrowdSec (bloquea en el firewall lo que decide el contenedor)"
curl -s https://install.crowdsec.net | sh
apt-get install -y -q crowdsec-firewall-bouncer-iptables
CLAVE=$(docker compose -f "$DIR/docker-compose.yml" exec -T crowdsec cscli bouncers add vps-firewall -o raw)
sed -i -e "s#^api_url:.*#api_url: http://127.0.0.1:8081/#" -e "s#^api_key:.*#api_key: $CLAVE#" \
    /etc/crowdsec/bouncers/crowdsec-firewall-bouncer.yaml
systemctl enable --now crowdsec-firewall-bouncer && systemctl restart crowdsec-firewall-bouncer

echo "Listo. Revisa: ufw status · fail2ban-client status asterisk · docker compose exec crowdsec cscli decisions list"
