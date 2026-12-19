#!/bin/bash
set -e
MOD=/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/serratus_explorer
mkdir -p "$MOD"
cp /tmp/serratus_module/serratus.db "$MOD/"
cp /tmp/serratus_module/serratus_app.py "$MOD/"
cp /tmp/serratus_module/index.html "$MOD/"
cat > /etc/systemd/system/serratus-explorer.service <<UNIT
[Unit]
Description=Plant Virus Serratus Explorer (port 5011)
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$MOD
ExecStart=/usr/local/bin/gunicorn -w 1 --threads 4 -b 127.0.0.1:5011 serratus_app:app --timeout 120 --graceful-timeout 60 --max-requests 3000 --max-requests-jitter 300 --access-logfile /var/log/serratus-explorer-access.log --error-logfile /var/log/serratus-explorer-error.log --log-level warning
Restart=always
RestartSec=5
StandardOutput=append:/var/log/serratus-explorer.log
StandardError=append:/var/log/serratus-explorer.log

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now serratus-explorer
sleep 3
python3 - <<PYNGX
conf = open('/etc/nginx/conf.d/plant-virus.conf').read()
if 'location /serratus/' in conf:
    print('nginx location already present')
else:
    import shutil
    shutil.copy('/etc/nginx/conf.d/plant-virus.conf', '/etc/nginx/conf.d/plant-virus.conf.bak_serratus')
    block = '''    location /serratus/ {
        proxy_pass http://127.0.0.1:5011;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }

'''
    marker = '    location /sra/ {'
    conf = conf.replace(marker, block + marker, 1)
    open('/etc/nginx/conf.d/plant-virus.conf', 'w').write(conf)
    print('nginx location inserted')
PYNGX
nginx -t && systemctl reload nginx
sleep 2
echo "--- smoke ---"
curl -s -o /dev/null -w "local:5011 -> %{http_code}\n" "http://127.0.0.1:5011/serratus/"
curl -s -o /dev/null -w "via nginx -> %{http_code}\n" "http://127.0.0.1/serratus/"
