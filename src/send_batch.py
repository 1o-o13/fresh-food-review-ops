"""내 PC에서 분류를 끝낸 리뷰 묶음을 서버로 보내 DB에 넣는다.

실행: python src/send_batch.py --batch week_batch_300 --server fresh-review
      (--server는 ssh로 접속하는 이름. 설정 방법은 deploy/README.md)
"""
import argparse
import shlex
import subprocess

from load_db import ROOT, read_files


def send(batch: str, server: str) -> None:
    read_files(batch)   # 분류 실패나 맞지 않는 파일이 있으면 보내기 전에 멈춘다
    predictions = [f"data/predictions/{p.name}" for p in (ROOT / "data" / "predictions").glob(f"*_{batch}.csv")]
    for files, folder in [([f"data/weekly/{batch}.csv"], "weekly"), (predictions, "predictions")]:
        subprocess.run(["scp", *files, f"{server}:app/data/{folder}/"], cwd=ROOT, check=True)
    subprocess.run(["ssh", server, "cd app/deploy && docker compose exec -T web python src/load_db.py --batch "
                    + shlex.quote(batch)], check=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", required=True)
    ap.add_argument("--server", required=True)
    args = ap.parse_args()
    send(args.batch, args.server)
