import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
/root/miniconda3/bin/python - <<'PY'
p='/root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/predict.py'
s=open(p).read()
if 'NOATTN_PATCH' not in s:
    anchor='from structRFM.infer import structRFM_infer\n'
    ins = anchor + """
# NOATTN_PATCH: transformers>=5 defaults to sdpa -> outputs.attentions is empty.
# Zfold only uses mat_feat (seq_feat @ seq_feat.T); compute it without attentions.
def _extract_feature_noattn(self, seq, is_training=False):
    outputs = self.model_forward(seq, output_attentions=False, is_training=is_training)
    last = outputs.hidden_states[-1][0]
    seq_feat = last[1:-1, :]
    mat_feat = seq_feat @ seq_feat.transpose(-1, -2)
    return {'cls_feat': last[0, :], 'seq_feat': seq_feat, 'mat_feat': mat_feat}

structRFM_infer.extract_feature = _extract_feature_noattn
"""
    s=s.replace(anchor, ins, 1)
    open(p,'w').write(s)
    print('PATCHED')
else:
    print('ALREADY_PATCHED')
PY
grep -c NOATTN_PATCH /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/predict.py
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
print(stdout.read().decode(errors="replace"))
print("ERR:", stderr.read().decode(errors="replace")[-400:])
# launch separately
cmd2 = r'''
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
cd /root/autodl-tmp/zfold_pstvd
rm -f run/PSTVd_full.npz
nohup bash run_predict.sh > run/predict_outer.log 2>&1 &
echo LAUNCHED=$!
'''
stdin, stdout, stderr = c.exec_command(cmd2, timeout=60)
print(stdout.read().decode(errors="replace"))
c.close()
