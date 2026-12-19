#!/bin/bash
# Update server cron for weekly literature tracking
crontab -l 2>/dev/null | grep -v "literature\|fetch_pubmed\|fetch_linked" > /tmp/new_cron

echo "0 6 * * 1 bash /opt/plant_virus_db/plant_virus_db_pipeline/src/knowledge/literature_tracker/literature_cron.sh >> /var/log/literature-weekly.log 2>&1" >> /tmp/new_cron

crontab /tmp/new_cron
echo "=== New cron ==="
crontab -l | grep literature
echo "=== Done ==="
