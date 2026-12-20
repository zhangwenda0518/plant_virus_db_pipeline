import json
from evidence_challenge import check

INDEX='Atlas A contains indexes of articles, reports and images.'
SINGLE='Atlas A contains articles, reports and images.'
MULTI='Atlas A contains images. Atlas B contains no images.'
CASES=[
    (INDEX,'该平台收录图片。','证据不足'),
    (INDEX,'该数据库不收录报告。','证据不足'),
    (SINGLE,'该平台收录图片。','支持'),
    (SINGLE,'该数据库不收录报告。','矛盾'),
    (SINGLE,'该平台不收录地图。','证据不足'),
    (SINGLE,'Atlas B 不收录图片。','证据不足'),
    (MULTI,'该平台收录图片。','证据不足'),
    (MULTI,'Atlas B 收录图片。','矛盾'),
]

if __name__=='__main__':
    for case in CASES:
        print(json.dumps(check(case),ensure_ascii=False),flush=True)
