"""Offline redraw: python reproduce.py (writes reproduced/)."""
import importlib.util
from pathlib import Path
root=Path(__file__).resolve().parent
path=root/"reproduction/5.host_classify/22_correct_and_redraw_network.py"
spec=importlib.util.spec_from_file_location("audited_network",path)
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.AUDIT=root/"audit"
module.OUT=root/"reproduced"
module.OUT.mkdir(exist_ok=True)
module.main()
