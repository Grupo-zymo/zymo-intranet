#!/usr/bin/env bash
# En el servidor nuevo (iyd-server-zymo), con sudo:
#   sudo bash pc-acceso.sh "ssh-ed25519 AAAA... respaldo_pc@PC-andres"
# Cuenta con la que el PC del administrador DESCARGA los respaldos: solo SFTP, solo lectura, encerrada.
# Ve dos carpetas (montajes de solo lectura): datos (respaldo cifrado) y sislogic (copia diaria de SISLOGIC).
set -euo pipefail
pub="${1:?falta la llave publica del PC}"
getent group respaldos >/dev/null || groupadd --system respaldos
id respaldo_pc >/dev/null 2>&1 || useradd --system -g respaldos -d /nonexistent -s /usr/sbin/nologin respaldo_pc
install -d -o root -g root -m 755 /srv/respaldo-pc /srv/respaldo-pc/datos /srv/respaldo-pc/sislogic /etc/ssh/llaves
for par in "/srv/respaldo-salida/datos /srv/respaldo-pc/datos" "/srv/respaldo-entrada/sislogic /srv/respaldo-pc/sislogic"; do
  grep -qF "$par none bind,ro" /etc/fstab || echo "$par none bind,ro 0 0" >> /etc/fstab
done
systemctl daemon-reload; mount -a
echo "$pub" > /etc/ssh/llaves/respaldo_pc; chmod 644 /etc/ssh/llaves/respaldo_pc
grep -q '^AllowGroups.*respaldos' /etc/ssh/sshd_config.d/10-iyd.conf || \
  sed -i 's/^AllowGroups.*/AllowGroups admins agentes respaldos/' /etc/ssh/sshd_config.d/10-iyd.conf
cat > /etc/ssh/sshd_config.d/92-respaldo-pc.conf <<'CFG'
Match User respaldo_pc
    AuthorizedKeysFile /etc/ssh/llaves/respaldo_pc
    ChrootDirectory /srv/respaldo-pc
    ForceCommand internal-sftp -R
    AllowTcpForwarding no
    X11Forwarding no
Match all
CFG
sshd -t && systemctl reload ssh && echo "listo"
