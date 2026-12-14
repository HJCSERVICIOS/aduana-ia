#!/usr/bin/env bash
# Aduana IA - blindaje del VPS (Ubuntu 22.04/24.04). Correr como root, una vez.
#
# VPS COMPARTIDO: este script NO cierra lo que ya está en uso. Antes de activar
# el firewall abre todos los puertos que hoy escuchan hacia afuera (por ejemplo
# el bot de otro proyecto), así nada de lo que ya funciona se cae.
#
# Uso:
#   IP_TRONCAL=1.2.3.4 bash seguridad/instalar.sh            # PRUEBA: solo muestra lo que haría
#   IP_TRONCAL=1.2.3.4 APLICAR=si bash seguridad/instalar.sh # lo hace de verdad
set -euo pipefail
: "${IP_TRONCAL:?Falta IP_TRONCAL (IP del proveedor SIP)}"
APLICAR="${APLICAR:-no}"
DIR="$(cd "$(dirname "$0")/.." && pwd)"

correr() { if [ "$APLICAR" = "si" ]; then "$@"; else echo "  (prueba) $*"; fi; }

# Sin la lista de puertos en uso NO se toca el firewall: se podría cortar otro proyecto.
command -v ss >/dev/null || { echo "Falta el comando ss (paquete iproute2). No se cambió nada."; exit 1; }

echo "== 1. Puertos que hoy escuchan hacia afuera (se mantienen abiertos)"
# Todo lo que escucha fuera de 127.0.0.1, menos los puertos que Aduana maneja aparte.
mapfile -t EN_USO < <(ss -H -tuln | awk '$5 !~ /^(127\.|\[::1\])/ {n=split($5,a,":"); print $1" "a[n]}' \
  | grep -v -E ' (5060|8080|8081)$' | sort -u)
for p in "${EN_USO[@]}"; do echo "  ${p#* }/${p%% *}"; done

echo "== 2. Firewall (ufw)"
correr apt-get install -y -q ufw fail2ban
correr ufw allow OpenSSH
for p in "${EN_USO[@]}"; do correr ufw allow "${p#* }/${p%% *}"; done
correr ufw allow 80/tcp
correr ufw allow 443/tcp
correr ufw allow from "$IP_TRONCAL" to any port 5060 proto udp
correr ufw allow from "$IP_TRONCAL" to any port 10000:10200 proto udp
if ! (command -v ufw >/dev/null && ufw status | grep -q "Status: active"); then
  correr ufw default deny incoming
  correr ufw default allow outgoing
  correr ufw --force enable
fi
echo "  El 8080 y el 8081 quedan cerrados hacia afuera: la API y CrowdSec escuchan solo en 127.0.0.1."

echo "== 3. Fail2Ban"
if [ "$APLICAR" = "si" ]; then
  sed -e "s#/srv/aduana-ia/servidor#$DIR#g" -e "s#<IP_PROVEEDOR_TRONCAL>#$IP_TRONCAL#" \
      "$DIR/seguridad/fail2ban/asterisk-aduana.local" > /etc/fail2ban/jail.d/asterisk-aduana.local
fi
correr systemctl enable --now fail2ban
correr systemctl restart fail2ban

echo "== 4. Bouncer de CrowdSec (bloquea en el firewall lo que decide el contenedor)"
if [ "$APLICAR" = "si" ]; then
  curl -s https://install.crowdsec.net | sh
  apt-get install -y -q crowdsec-firewall-bouncer-iptables
  CLAVE=$(docker compose -f "$DIR/docker-compose.yml" exec -T crowdsec cscli bouncers add vps-firewall -o raw)
  sed -i -e "s#^api_url:.*#api_url: http://127.0.0.1:8081/#" -e "s#^api_key:.*#api_key: $CLAVE#" \
      /etc/crowdsec/bouncers/crowdsec-firewall-bouncer.yaml
  systemctl enable --now crowdsec-firewall-bouncer
  systemctl restart crowdsec-firewall-bouncer
  echo "Listo. Revisa: ufw status · fail2ban-client status asterisk · docker compose exec crowdsec cscli decisions list"
else
  echo "  (prueba) instalar crowdsec-firewall-bouncer-iptables y conectarlo a 127.0.0.1:8081"
  echo "Esto fue una PRUEBA: no se cambió nada. Revisa la lista y corre de nuevo con APLICAR=si."
fi
