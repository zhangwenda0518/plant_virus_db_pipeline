"""
PAmiRDB — Complete pipeline launcher.

Usage:
  python run.py            # Start web server (default port 8000)
  python run.py --port 8080  # Start on custom port
  python run.py --pipeline   # Run prediction pipeline only
  python run.py --all        # Pipeline + server

Steps:
  1. Generate/download data files
  2. Run miRNA-virus target prediction
  3. Start web server
"""

import sys
import os
from pathlib import Path

BASE_DIR = Path(__file__).parent


def step(name: str):
    print(f"\n{'='*60}")
    print(f"  {name}")
    print(f"{'='*60}")


def main():
    args = sys.argv[1:]
    run_pipeline = '--pipeline' in args or '--all' in args
    run_server = not run_pipeline or '--all' in args
    
    port = 8000
    for i, a in enumerate(args):
        if a == '--port' and i + 1 < len(args):
            port = int(args[i + 1])
    
    # Step 1: Generate data
    step("Step 1: Generate Data Files")
    os.chdir(BASE_DIR)
    import scripts.download_data as dd
    dd.save_data()
    
    # Step 2: Run pipeline
    if run_pipeline:
        step("Step 2: Run Prediction Pipeline")
        import scripts.pipeline as pl
        mirnas = pl.load_mirnas()
        viruses_meta = pl.load_viruses()
        virus_seqs = pl.load_virus_sequences()
        results = pl.run_prediction_pipeline(mirnas, viruses_meta, virus_seqs)
        pl.print_summary(results)
        pl.save_results(results)
    else:
        step("Step 2: Check Existing Predictions")
        pred_file = BASE_DIR / "data" / "predictions.json"
        if pred_file.exists():
            import json
            with open(pred_file) as f:
                preds = json.load(f)
            print(f"  Found {len(preds)} existing predictions")
            print(f"  Use --pipeline to re-run prediction")
        else:
            print("  No predictions found. Run with --pipeline first.")
    
    # Step 3: Start server
    if run_server:
        step("Step 3: Start Web Server")
        os.chdir(BASE_DIR / "backend")
        import server
        server.main(port)


if __name__ == '__main__':
    main()
