"""data/inbox의 새 리뷰 파일 하나를 확인하고 data/weekly로 옮긴다. 마지막 줄에 묶음 이름을 출력한다.

잘못된 파일은 data/inbox/rejected로 옮기고 이유를 적은 뒤 오류로 끝낸다. 새 파일이 없으면 99로 끝난다.
"""
import re
import shutil
import sys
from pathlib import Path

import pandas as pd

from corrections import PRED_DIR

ROOT = Path(__file__).resolve().parents[1]
INBOX = ROOT / "data" / "inbox"
WEEKLY = ROOT / "data" / "weekly"


def find_problem(path: Path) -> str | None:
    if not re.fullmatch(r"[A-Za-z0-9가-힣_-]+", path.stem):
        return "파일 이름에는 한글, 영문, 숫자, _, - 만 쓸 수 있어요"
    if (WEEKLY / f"{path.stem}.csv").exists() or any(PRED_DIR.glob(f"*_{path.stem}.csv")):
        return "이미 받은 묶음과 이름이 같아요. 다른 이름으로 넣어 주세요"
    try:
        df = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    except (ValueError, pd.errors.ParserError) as e:   # 빈 파일, 다른 인코딩, 깨진 CSV
        return f"CSV로 읽지 못했어요. UTF-8 CSV인지 확인해 주세요 ({e})"
    if missing := {"id", "rating", "review"} - set(df.columns):
        return f"필요한 열이 없어요: {', '.join(sorted(missing))}"
    if df.empty:
        return "리뷰가 없어요"
    for bad, msg in [(~df["id"].str.fullmatch(r"[A-Z]\d{3,}", na=False), "id는 W001처럼 영문 대문자 하나와 숫자 3자리 이상이어야 해요"),
                     (df["id"].duplicated(), "id가 겹쳐요"),
                     (~df["rating"].isin(list("12345")), "rating은 1~5 정수여야 해요"),
                     (df["review"].fillna("").str.strip() == "", "review가 비어 있어요"),
                     (df["review"].str.contains("\0", regex=False, na=False), "review에 DB에 저장할 수 없는 문자(NUL)가 있어요")]:
        if bad.any():
            return f"{msg} ({', '.join(str(i + 2) for i in df.index[bad][:5])}번째 줄)"
    return None


def main() -> int:
    files = sorted((p for p in INBOX.iterdir() if p.suffix.lower() == ".csv"), key=lambda p: (p.stat().st_mtime, p.name))
    if not files:
        print("새 파일이 없어요")
        return 99
    path = files[0]
    if problem := find_problem(path):
        rejected = INBOX / "rejected"
        rejected.mkdir(exist_ok=True)
        (rejected / f"{path.name}.txt").write_text(problem, encoding="utf-8")
        shutil.move(path, rejected / path.name)
        print(f"{path.name}: {problem}")
        return 1
    shutil.move(path, WEEKLY / f"{path.stem}.csv")
    print(path.stem)
    return 0


if __name__ == "__main__":
    sys.exit(main())
