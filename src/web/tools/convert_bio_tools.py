# -*- coding: utf-8 -*-
"""把 wisp-science 自带的 bio-tools 库（仅 .pyc 字节码）转换为可直接 import 的包。

原理：PEP 3147 规定 __pycache__ 里的 .pyc 在没有对应 .py 时不会被加载；
把 pyc 从 __pycache__/ 拷到包根并去掉 cpython-312 中缀，Python 就会将其
作为 sourceless 模块正常导入。字节内容本身未做任何修改。

用法：
    python tools/convert_bio_tools.py          # 转换 + 导入自检

仅要求本机 Python 3.12（pyc 是 cpython-312 字节码，其他版本加载不了）。
依赖：requests（pubmed/string 等客户端运行时需要）。
"""
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(r"C:\Users\17711\AppData\Local\wisp-science\mcp-servers\bio-tools\lib")
DST = Path(__file__).resolve().parent / "bio_tools"

# 按项目用途分组挑选的 fleet 客户端包
PKGS = [
    # 文献（src/knowledge/literature_tracker / src/knowledge/rag）
    "pubmed_search", "pubmed_fetch", "europepmc_fulltext", "openalex_works", "arxiv_fetch",
    # 结构（src/tools/rvpsd_structures / src/tools/uniprot_structures / src/tools/fold_web）
    "pdb_structures", "alphafold_structures", "emdb_meta",
    # 互作（src/tools/pamirdb network.html）
    "string_network", "intact_interactions", "complexportal_fetch",
    # 注释（src/tools/antiviral_genes）
    "interpro_domains", "interpro_entry_search", "quickgo_annotations",
    # NCBI / ID（src/tools/virus_explorer / src/tools/onekp_virus）
    "ncbi_elink", "mygene_query",
    # RNA 病毒顺式元件
    "rfam_families",
    # 代谢通路（边缘用途，包很小）
    "kegg_link",
    # 公共限速/重试层（部分客户端依赖）
    "mcp_servers_common",
]

# 各包常见子模块名，导入自检时顺带探测
SUBMODS = (
    "client records search core fetch api summary tool canonical elink "
    "queries annotations terms mapper homology details flatten extract meta "
    "runner parser essie soft sections table introspect spec postfilter "
    "errors gate ratelimit tier1 ua __init__"
).split()


def convert() -> list:
    ok = []
    for pkg in PKGS:
        cache = SRC / pkg / "__pycache__"
        if not cache.is_dir():
            print("[跳过] {}: 源不存在 {}".format(pkg, cache))
            continue
        out = DST / pkg
        out.mkdir(parents=True, exist_ok=True)
        n = 0
        for pyc in cache.glob("*.cpython-312.pyc"):
            name = pyc.name[: -len(".cpython-312.pyc")]
            shutil.copyfile(pyc, out / (name + ".pyc"))
            n += 1
        if n:
            print("[转换] {}: {} 个模块".format(pkg, n))
            ok.append(pkg)
    return ok


def verify(pkgs) -> int:
    lines = [
        "import importlib, sys",
        "sys.path.insert(0, r'{}')".format(DST),
        "bad = []",
        "def _try(n):",
        "    try:",
        "        importlib.import_module(n)",
        "        return True",
        "    except Exception:",
        "        return False",
    ]
    for p in pkgs:
        lines += [
            "try:",
            "    importlib.import_module(%r)" % p,
            "    subs = [m for m in %s if _try(%r + '.' + m)]" % (repr(SUBMODS), p),
            "    print('[OK]', %r, subs)" % p,
            "except Exception as e:",
            "    bad.append(%r + ': ' + type(e).__name__ + ': ' + str(e))" % p,
            "    print('[FAIL]', %r, e)" % p,
        ]
    lines += [
        "print()",
        "print('BAD:', bad if bad else 'none')",
        "sys.exit(1 if bad else 0)",
    ]
    r = subprocess.run([sys.executable, "-c", "\n".join(lines)],
                       capture_output=True, text=True)
    print(r.stdout)
    if r.stderr:
        print(r.stderr, file=sys.stderr)
    return r.returncode


if __name__ == "__main__":
    converted = convert()
    print("\n共转换 {} 个包 -> {}".format(len(converted), DST))
    sys.exit(verify(converted))
