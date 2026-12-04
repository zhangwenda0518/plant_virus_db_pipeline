#!/usr/bin/env python3
"""AI 对话绘图服务: LLM 工具调用 → 本地绘图管线 → 网页展示.

启动:
    venv/Scripts/python.exe -m uvicorn server:app --port 8600
配置:
    webapp/config.json  {"api_key", "base_url", "model"}
    (OpenAI 兼容端点均可: 智谱 open.bigmodel.cn/api/paas/v4, DeepSeek, 本地 vLLM...)
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
RUN = Path('D:/acdrun')

from jobqueue import JobQueue


app = FastAPI(title='Plant Virus Docking Plot Chat')

def load_config():
    cfg = {}
    for p in (HERE / 'config.json', HERE / 'config.example.json'):
        if p.exists():
            cfg = json.load(open(p, encoding='utf-8'))
            break
    cfg.setdefault('base_url', 'https://open.bigmodel.cn/api/paas/v4')
    cfg.setdefault('model', 'glm-4.6')
    key = cfg.get('api_key') or os.environ.get('OPENAI_API_KEY', '')
    if not key or not key.isascii():
        key = ''
    cfg['api_key'] = key

    return cfg


CFG = load_config()
QUEUE = JobQueue(max_workers=int((CFG or load_config()).get('queue', {}).get('max_workers', 1)),
                 default_timeout=int((CFG or load_config()).get('queue', {}).get('tool_timeout', 900)))


TOOLS = [
    {"type": "function", "function": {
        "name": "list_available_data",
        "description": "列出已完成对接批次的受体、蛋白全名、化合物数、最佳分数",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_top_scores",
        "description": "查某受体排名前 N 的化合物(含名称/关联病毒/分数)",
        "parameters": {"type": "object", "properties": {
            "receptor": {"type": "string", "description": "受体标签, 如 7XCD"},
            "n": {"type": "integer", "description": "前 N 名, 默认 10"}}, "required": ["receptor"]}}},
    {"type": "function", "function": {
        "name": "draw_affinity_ranking",
        "description": "画某受体的亲和力排名条形图",
        "parameters": {"type": "object", "properties": {
            "receptor": {"type": "string"}, "n": {"type": "integer"}}, "required": ["receptor"]}}},
    {"type": "function", "function": {
        "name": "draw_2d_diagram",
        "description": "画 DS 风格 2D 相互作用图(配体居中+残基气泡)",
        "parameters": {"type": "object", "properties": {
            "receptor": {"type": "string"},
            "compound_id": {"type": "string", "description": "如 CID44472893"},
            "label": {"type": "string"}}, "required": ["receptor", "compound_id"]}}},
    {"type": "function", "function": {
        "name": "render_3d_figure",
        "description": "PyMOL 渲染 3D 全景+口袋放大图",
        "parameters": {"type": "object", "properties": {
            "receptor": {"type": "string"},
            "compound_id": {"type": "string"},
            "cartoon": {"type": "string", "description": "PyMOL 颜色名, 默认 grey80"},
            "lig_carbon": {"type": "string", "description": "配体碳原子色, 默认 yellow"}},
            "required": ["receptor", "compound_id"]}}},
    {"type": "function", "function": {
        "name": "compose_publication_figure",
        "description": "组合出版图: style2=多面板(全景|放大|2D)+BE字幕; style1=全景+放大+虚线引出",
        "parameters": {"type": "object", "properties": {
            "receptor": {"type": "string"},
            "compound_ids": {"type": "array", "items": {"type": "object", "properties": {
                "cid": {"type": "string"}, "label": {"type": "string"}, "score": {"type": "string"}},
                "required": ["cid"]}},
            "style": {"type": "integer", "enum": [1, 2]}},
            "required": ["receptor", "compound_ids"]}}},
    {"type": "function", "function": {
        "name": "run_docking_batch",
        "description": "提交批量对接任务(长任务, 自动排队)。limit 建议先小量验证",
        "parameters": {"type": "object", "properties": {
            "pdb_id": {"type": "string", "description": "如 7XCD, 需在 structures_pdb 有 .cif"},
            "limit": {"type": "integer", "description": "只对接前 N 个化合物, 0=全库 346 个"},
            "cpu": {"type": "integer", "description": "CPU 核数, 默认 8"}},
            "required": ["pdb_id"]}}},
]

SYSTEM = """你是植物病毒数据库的分子对接绘图助手。用户用自然语言要图,你调用工具生成。
工具产物会作为图片返回给用户。工作规则:
- 先用 list_available_data 看有哪些受体批次;不确定化合物 ID 时先 get_top_scores 查询。
- 常用 receptor 标签: 7XCD(水稻条纹病毒核蛋白)。
- 画组合出版图时,用 get_top_scores 拿到分数,再 compose_publication_figure(style=2 最常用)。
- 回答用中文, 简短; 图片由系统自动展示, 你只需说明生成了什么。"""

def parse_result(out):
    for line in reversed(out.splitlines()):
        if line.startswith('RESULT_JSON: '):
            return json.loads(line[13:])
    return dict(ok=False, images=[], text=out[-500:])

@app.post('/api/chat')
async def chat(body: dict):
    from openai import OpenAI
    cfg = load_config()
    if not cfg['api_key']:
        return JSONResponse({'reply': '未配置 LLM API key。请编辑 webapp/config.json 填入 api_key '
                                     '(OpenAI 兼容端点均可, 默认智谱 GLM), 重启服务即可。',
                             'images': []})
    client = OpenAI(api_key=cfg['api_key'], base_url=cfg['base_url'])
    msgs = [{'role': 'system', 'content': SYSTEM}] + body.get('messages', [])
    images = []
    for _ in range(6):
        resp = client.chat.completions.create(model=cfg['model'], messages=msgs, tools=TOOLS)
        m = resp.choices[0].message
        if not m.tool_calls:
            return {'reply': m.content or '', 'images': images}
        msgs.append({'role': 'assistant', 'content': m.content or '', 'tool_calls': [
            {'id': t.id, 'type': 'function',
             'function': {'name': t.function.name, 'arguments': t.function.arguments}} for t in m.tool_calls]})
        for t in m.tool_calls:
            args = {}
            try:
                args = json.loads(t.function.arguments or '{}')
            except Exception:
                pass
            jid = QUEUE.submit(t.function.name, args, user=body.get('user', 'web'))
            pos = QUEUE.position(jid)
            j = QUEUE.wait(jid, timeout=int(CFG.get('queue', {}).get('chat_wait', 1700)))
            result = dict(j.result or {})
            if j.status == 'cancelled':
                result = dict(ok=False, images=[], text='job cancelled')
            elif j.status == 'failed':
                result = dict(ok=False, images=[], text=j.error or 'tool failed')
            if pos > 1:
                result['queued_before'] = pos - 1
            images.extend(result.get('images', []))
            msgs.append({'role': 'tool', 'tool_call_id': t.id,
                         'content': json.dumps(result, ensure_ascii=False)})
    return {'reply': '工具调用轮次过多, 请拆分请求。', 'images': images}

@app.get('/api/jobs')
async def jobs_list():
    return QUEUE.snapshot()

@app.get('/api/job/{jid}')
async def job_detail(jid: str):
    j = QUEUE.get(jid)
    if not j:
        return JSONResponse({'error': 'no such job'}, status_code=404)
    return dict(id=j.id, tool=j.tool, user=j.user, status=j.status,
                created=j.created, started=j.started, finished=j.finished,
                timeout=j.timeout, error=j.error,
                images=(j.result or {}).get('images', []),
                text=(j.result or {}).get('text', ''),
                queue_position=QUEUE.position(jid))

@app.post('/api/jobs/{jid}/cancel')
async def job_cancel(jid: str):
    return {'cancelled': QUEUE.cancel(jid)}

@app.post('/api/run')
async def run_direct(body: dict):
    """绕过 LLM 直投任务(程序化调用/测试用), 立即返回 job id."""
    jid = QUEUE.submit(body['tool'], body.get('args', {}),
                       user=body.get('user', 'api'),
                       timeout=int(body.get('timeout') or 900))
    return {'job_id': jid, 'queue_position': QUEUE.position(jid)}

app.mount('/figures', StaticFiles(directory=str(HERE / 'static' / 'figures')), name='figures')
app.mount('/', StaticFiles(directory=str(HERE / 'static'), html=True), name='static')
