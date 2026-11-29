import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = "cat /sys/fs/cgroup/cpu.max 2>/dev/null; cat /sys/fs/cgroup/cpu/cpu.cfs_quota_us 2>/dev/null; cat /sys/fs/cgroup/cpu/cpu.cfs_period_us 2>/dev/null; uptime; ps -eo pcpu,comm --sort=-pcpu | head -8; cat /sys/fs/cgroup/pids.max 2>/dev/null"
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
stdout.channel.settimeout(40)
print(stdout.read().decode(errors="replace"))
c.close()
