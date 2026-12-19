# -*- coding: utf-8 -*-
import io

p = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\output\pvdb-report-20261030-1793349587\pipeline-state.yaml"
s = io.open(p, encoding="utf-8").read()

s = s.replace("updated_at: 2026-10-30T17:22:00+08:00", "updated_at: 2026-10-30T16:55:00+08:00")
s = s.replace("started_at: 2026-10-30T17:06:00+08:00", "started_at: 2026-10-30T16:52:00+08:00")
s = s.replace("completed_at: 2026-10-30T17:22:00+08:00", "completed_at: 2026-10-30T16:53:00+08:00")
s = s.replace("last_checked_at: 2026-10-30T17:22:00+08:00", "last_checked_at: 2026-10-30T16:55:00+08:00")
s = s.replace("completed_at: 2026-10-30T17:05:00+08:00", "completed_at: 2026-10-30T16:51:00+08:00")
s = s.replace("started_at: 2026-10-30T16:53:00+08:00", "started_at: 2026-10-30T16:47:00+08:00")

bad = 'output_path: "D:\\桌面\\C-host_classify\\plant_virus_db_pipeline\\output\\pvdb-report-20261030-1793349587\\stage3\\植物病毒分析平台建设汇报.docx"'
good = "output_path: 'D:/桌面/C-host_classify/plant_virus_db_pipeline/output/pvdb-report-20261030-1793349587/stage3/植物病毒分析平台建设汇报.docx'"
if bad in s:
    s = s.replace(bad, good)
else:
    # 兜底：正则替换 stage_3 下的 output_path 行
    import re
    s = re.sub(r"    output_path: .*?植物病毒分析平台建设汇报\.docx\"",
               "    output_path: 'D:/桌面/C-host_classify/plant_virus_db_pipeline/output/pvdb-report-20261030-1793349587/stage3/植物病毒分析平台建设汇报.docx'", s)

s = s.replace('output_docx_path: "D:\\桌面\\C-host_classify\\plant_virus_db_pipeline\\output\\pvdb-report-20261030-1793349587\\stage3\\植物病毒分析平台建设汇报.docx"',
              "output_docx_path: 'D:/桌面/C-host_classify/plant_virus_db_pipeline/output/pvdb-report-20261030-1793349587/stage3/植物病毒分析平台建设汇报.docx'")

io.open(p, "w", encoding="utf-8", newline="\n").write(s)

# 校验 YAML 可解析
try:
    import yaml  # noqa
    d = yaml.safe_load(io.open(p, encoding="utf-8"))
    print("YAML 解析通过 | current_stage =", d["current_stage"])
    print("output_docx_path =", d["output_docx_path"])
except ImportError:
    print("no pyyaml, skip parse")
print("done")
