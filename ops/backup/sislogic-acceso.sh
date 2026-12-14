#!/usr/bin/env bash
# En el servidor nuevo (iyd-server-zymo), con sudo:
#   sudo bash sislogic-acceso.sh "ssh-ed25519 AAAA... sislogic@SERVERAPP-01"
# Crea la cuenta con la que SERVERAPP-01 SUBE el respaldo diario de SISLOGIC: solo SFTP, encerrada,
# con escritura únicamente en /srv/respaldo-entrada/sislogic. Sin shell.
set -euo pipefail
pub="${1:?falta la llave publica de SERVERAPP-01}"
getent group respaldos >/dev/null || groupadd --system respaldos
id respaldo_sislogic >/dev/null 2>&1 || useradd --system -g respaldos -d /nonexistent -s /usr/sbin/nologin respaldo_sislogic
install -d -o root -g root -m 755 /srv/respaldo-entrada /etc/ssh/llaves
install -d -o respaldo_sislogic -g respaldos -m 750 /srv/respaldo-entrada/sislogic
echo "$pub" > /etc/ssh/llaves/respaldo_sislogic; chmod 644 /etc/ssh/llaves/respaldo_sislogic
grep -q '^AllowGroups.*respaldos' /etc/ssh/sshd_config.d/10-iyd.conf || \
  sed -i 's/^AllowGroups.*/AllowGroups admins agentes respaldos/' /etc/ssh/sshd_config.d/10-iyd.conf
cat > /etc/ssh/sshd_config.d/91-respaldo-sislogic.conf <<'CFG'
Match User respaldo_sislogic
    AuthorizedKeysFile /etc/ssh/llaves/respaldo_sislogic
    ChrootDirectory /srv/respaldo-entrada
    ForceCommand internal-sftp
    AllowTcpForwarding no
    X11Forwarding no
Match all
CFG
ufw allow from 192.168.2.7 to any port 22 proto tcp comment "SERVERAPP-01 sube respaldo SISLOGIC" >/dev/null
sshd -t && systemctl reload ssh && echo "listo"
