"""Rebuild both figures from the bundled input snapshots."""
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
subprocess.run([
    sys.executable, str(root / "15_plot_two_level_genus_clusters.py"),
    "--input", str(root / "input_data" / "aggregated_data.json"),
    "--audit-dir", str(root / "audit_inputs"),
    "--output-dir", str(root),
], check=True)
