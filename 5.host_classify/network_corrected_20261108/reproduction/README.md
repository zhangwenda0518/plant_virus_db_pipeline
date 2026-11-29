离线重绘：在交付包根目录安装requirements.txt中的依赖，运行 python reproduce.py。
结果写入reproduced/；不访问网络，不要求SSH密码，也不改服务器源表。
audit/保留GenBank和NCBI分类查询快照。第三方来源重新抓取与离线重绘是不同操作。
