import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argparse
import shutil

from claim_process.claim_verification import agent, explanation, product_mapping
from files import load_json, new_run_dir


def main():
    parser = argparse.ArgumentParser(description="기존 JSON에서 시작해 끝까지 실행")
    parser.add_argument("--from", dest="start", choices=["claims", "claims_with_db"], required=True)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()

    run_dir = new_run_dir()
    if args.start == "claims":
        shutil.copyfile(args.input, run_dir / "01_claims.json")
        videos = product_mapping.run(load_json(args.input), run_dir, input_path=run_dir / "01_claims.json")
    else:
        shutil.copyfile(args.input, run_dir / "02_claims_with_db.json")
        videos = load_json(args.input)
    agent.run(videos, run_dir, input_path=run_dir / "02_claims_with_db.json")
    explanation.run(run_dir)
    print(run_dir)


if __name__ == "__main__":
    main()
