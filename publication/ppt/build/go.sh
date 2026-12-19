#!/bin/bash
# 用法: bash go.sh <页码两位> <index> [--new]
cd "D:/桌面/C-host_classify/plant_virus_db_pipeline/publication/ppt/build" || exit 1
SP="C:/Users/17711/.workbuddy-ai/binaries/node/versions/22.22.2-6/slidep.cmd"
PPTX="植物病毒数据库与智能分析平台.pptx"
P="$1"; IDX="$2"
if [ "$3" = "--new" ]; then
  "$SP" upsert-dsl "$PPTX" --dsl-file "slides/$P.slide" 2>&1 | grep -o '"ok":[a-z]*\|"error":"[^"]*"' | head -3
else
  "$SP" upsert-dsl "$PPTX" --dsl-file "slides/$P.slide" --page-index "$IDX" 2>&1 | grep -o '"ok":[a-z]*\|"error":"[^"]*"' | head -3
fi
"$SP" lint "$PPTX" --dsl-file "slides/$P.slide" --page-index "$IDX" --visual 2>&1 | grep -o '"ok":[a-z]*\|"ruleId":"[^"]*"\|"message":"[^"]*"' | head -20
