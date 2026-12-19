q = chr(34); t3 = chr(39) * 3; s1 = chr(39)
lines = open('patch_rel.py', encoding='utf-8').readlines()
content = ('            ' + s1 + '<p class=' + q + 'legend' + q + ' style=' + q
           + 'margin-top:6px' + q + ' ' + s1 + ' + LBLAH(' + q + 'audit_p' + q
           + ') + ' + s1 + '>' + s1 + ' + LBL[' + q + 'audit_p' + q + '][0] + '
           + q + '</p>' + q)
lines[267] = t3 + content + t3 + chr(10)
open('patch_rel.py', 'w', encoding='utf-8').write(''.join(lines))
print('line 268 =', repr(lines[267]))
