#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
cp -f "$SRC_DIR/traffic_tool.py" /root/traffic_tool.py
cp -f "$SRC_DIR/traffic_web.py" /root/traffic_web.py
chmod +x /root/traffic_tool.py /root/traffic_web.py
python3 -m py_compile /root/traffic_tool.py /root/traffic_web.py

PASS=$(openssl rand -hex 6)

cat << SERVICE_EOF > /etc/systemd/system/traffic-web.service
[Unit]
Description=SLK Traffic Web Manager
After=network.target

[Service]
Type=simple
Environment="TW_USER=admin"
Environment="TW_PASS=${PASS}"
ExecStart=/usr/bin/python3 /root/traffic_web.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
SERVICE_EOF

systemctl daemon-reload
systemctl enable --now traffic-web.service

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
    ufw allow 7929/tcp
else
    iptables -C INPUT -p tcp --dport 7929 -j ACCEPT 2>/dev/null || iptables -I INPUT -p tcp --dport 7929 -j ACCEPT
fi

IP=$(hostname -I | awk '{print $1}')
echo "========================================"
echo "Установлено: /root/traffic_tool.py и /root/traffic_web.py"
echo "Веб-панель: http://${IP}:7929"
echo "Логин:      admin"
echo "Пароль:     ${PASS}"
echo "Статус:     $(systemctl is-active traffic-web.service)"
echo "========================================"
