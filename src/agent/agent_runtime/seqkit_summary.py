"""Read-only file summaries. Never accept paths, URLs or command options."""
import csv
import hashlib
import html
import io
import math
import os
import re
import shutil
import subprocess

from .envelope import ToolError
from .registry import Tool


def check_structure(text):
    lines = text.splitlines()
    if not lines or lines[0][:1] not in ('>', '@'):
        raise ValueError('Expected a FASTA or FASTQ header')
    fastq = lines[0].startswith('@')
    i = count = 0
    while i < len(lines):
        if not lines[i].startswith('@' if fastq else '>') or not lines[i][1:].strip():
            raise ValueError('Missing record header at line %d' % (i + 1))
        i += 1
        length = 0
        while i < len(lines) and not lines[i].startswith('+' if fastq else '>'):
            if not re.fullmatch(r'[A-Za-z.*?-]+', lines[i]):
                raise ValueError('Invalid sequence line %d' % (i + 1))
            length += len(lines[i])
            i += 1
        if not length:
            raise ValueError('Empty record %d' % (count + 1))
        if fastq:
            if i == len(lines):
                raise ValueError('Missing FASTQ separator')
            i += 1
            quality = 0
            while i < len(lines) and quality < length:
                if not re.fullmatch(r'[!-~]+', lines[i]):
                    raise ValueError('Invalid quality line %d' % (i + 1))
                quality += len(lines[i])
                i += 1
            if quality != length:
                raise ValueError('FASTQ quality length mismatch in record %d' % (count + 1))
        count += 1
    return count


def _extra_metrics(row):
    # SeqKit emits zero quality placeholders even when FASTA has no qualities.
    extra = {'seq_type': row['type']}
    for key in ('Q1', 'Q2', 'Q3', 'sum_gap', 'N50', 'N50_num', 'sum_n'):
        extra[key] = int(row[key])
    fields = []
    if row['type'] in ('DNA', 'RNA'):
        fields.append('GC(%)')
    if row['format'] == 'FASTQ':
        fields.extend(('Q20(%)', 'Q30(%)', 'AvgQual'))
    for key in fields:
        value = float(row[key])
        if math.isfinite(value):
            extra[key] = value
    return extra


def summarize(text, mode, size=None, all_stats=False):
    if not isinstance(text, str) or not 0 < len(text) <= 120000:
        raise ToolError('invalid_arguments', 'Expected 1–120000 characters of complete file text')
    try:
        count = check_structure(text)
    except ValueError as exc:
        if mode == 'validate':
            return {'metrics': {'valid': False, 'issue': str(exc)}}
        raise ToolError('invalid_format', str(exc)) from exc
    raw = text.encode('utf-8')
    exe = os.environ.get('PVDB_SEQKIT_BIN') or shutil.which('seqkit') or '/opt/miniconda3/bin/seqkit'
    try:
        command = [exe, 'stats', '-T', '-j', '1']
        if all_stats:
            command.append('-a')
        result = subprocess.run(command, input=raw,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=10, check=True)
        row = next(csv.DictReader(io.StringIO(result.stdout.decode()), delimiter='\t'))
        if int(row['num_seqs']) != count:
            raise ValueError('count mismatch')
        metrics = {'format': row['format'], 'records': count}
        if mode in ('stats', 'report'):
            for key in ('sum_len', 'min_len', 'avg_len', 'max_len'):
                metrics[key] = float(row[key]) if key == 'avg_len' else int(row[key])
            if all_stats:
                metrics.update(_extra_metrics(row))
    except (OSError, subprocess.SubprocessError, StopIteration, KeyError, ValueError) as exc:
        raise ToolError('seqkit_failed', 'SeqKit could not verify the complete file') from exc
    if mode == 'validate':
        metrics['valid'] = True
    if mode in ('file_info', 'report'):
        if size is not None:
            metrics['upload_bytes'] = int(size)
        metrics.update(text_bytes=len(raw), text_sha256=hashlib.sha256(raw).hexdigest())
    out = {'metrics': metrics}
    if mode == 'report':
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(['metric', 'value'])
        writer.writerows(metrics.items())
        out['csv'] = buf.getvalue()
        out['html'] = ('<!doctype html><meta charset="utf-8"><title>SeqKit</title>'
                       '<h1>SeqKit</h1><table border="1">' + ''.join(
                           '<tr><th>%s</th><td>%s</td></tr>' % (k, html.escape(str(v)))
                           for k, v in metrics.items()) + '</table>')
    return out


def register_summaries(registry, uploads=None):
    # None = standalone MCP. Chat binds only current, owner-checked attachments.
    def run(mode, args):
        if uploads is None:
            return summarize(args['text'], mode, all_stats=args.get('all_stats', False))
        index = args.get('attachment', 1) - 1
        if not 0 <= index < len(uploads):
            raise ToolError('missing_attachment', 'Attach a complete FASTA or FASTQ file to this message')
        item = uploads[index]
        if item.get('truncated') or item.get('ext') in ('.docx', '.pdf'):
            raise ToolError('incomplete_file', 'Requires complete plain text, not a preview')
        out = summarize(item.get('text_content'), mode, item.get('size'), args.get('all_stats', False))
        out['attachment'] = index + 1
        return out

    for mode, purpose in [('stats', 'Aggregate record lengths and counts'),
                          ('validate', 'Validate file structure and quality lengths'),
                          ('file_info', 'File size, record count and SHA-256 of analyzed UTF-8 text'),
                          ('report', 'Generate aggregate CSV and HTML reports')]:
        props = ({'text': {'type': 'string', 'minLength': 1, 'maxLength': 120000}}
                 if uploads is None else {'attachment': {'type': 'integer', 'minimum': 1,
                                                          'description': '1-based current upload index; default 1'}})
        if mode in ('stats', 'report'):
            props['all_stats'] = {'type': 'boolean', 'default': False,
                                  'description': 'Use true for detailed statistics: quartiles, N50, gaps, GC and FASTQ quality metrics.'}
        registry.register(Tool(name='seqkit_' + mode, title='SeqKit: ' + purpose,
                               description=purpose + ' for FASTA/FASTQ. No paths or URLs.',
                               input_schema={'type': 'object', 'properties': props,
                                             'required': ['text'] if uploads is None else [],
                                             'additionalProperties': False},
                               handler=lambda args, ctx, m=mode: run(m, args)))
