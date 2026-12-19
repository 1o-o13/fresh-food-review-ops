"""에이전트를 정해 둔 질문으로 채점한다. 정답은 DB 집계와 리뷰 원문을 보고 답을 만들기 전에 정했다.

실행: python src/evaluate_agent.py questions      (data/agent의 질문 파일 이름. Claude를 질문 수만큼 부른다)
채점: 건수 = 정답 숫자·낱말이 답에 있음 / 내용 = must 리뷰를 모두 인용하고 must·may 밖의 리뷰는 인용하지 않음
      없음 = 답하되 인용이 없음 / 답할 수 없음 = 답을 거절함.  모든 질문은 확인되지 않은 숫자·인용이 없어야 한다.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent import AgentError, ask, numbers
from load_db import DATABASE_URL

DATA = Path(__file__).resolve().parents[1] / "data" / "agent"
BATCH = "week_batch_300"


def check(q: dict, a: dict) -> list[str]:
    """틀린 점 목록. 비어 있으면 맞은 것."""
    if q["type"] == "답할 수 없음":
        return ["답할 수 없는 질문에 답함"] if a["answerable"] else []
    text = " ".join([a["summary"], *(p["text"] for p in a["points"])])
    cited = {c for p in a["points"] for c in p["reviews"]}
    wrong = [] if a["answerable"] else ["답할 수 있는 질문을 거절함"]
    wrong += [f"'{w}' 없음" for w in q.get("include", []) if w not in (numbers(text) if w.isdigit() else text)]
    wrong += [f"{c} 인용 빠짐" for c in q.get("must", []) if c not in cited]
    if q["type"] != "건수":
        wrong += [f"{c}는 관계없는 리뷰" for c in sorted(cited - {*q.get("must", []), *q.get("may", [])})]
    return wrong + [f"확인되지 않은 {k}: {v}" for k, v in a["unverified"].items() if v]


def run(q: dict) -> dict:
    try:
        a = ask(q["question"], BATCH, DATABASE_URL)
        return {**q, "wrong": check(q, a), "answer": a}
    except AgentError as e:
        return {**q, "wrong": [str(e)], "answer": None}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    questions = json.loads((DATA / f"{sys.argv[1]}.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(run, questions))
    (DATA / f"results_{sys.argv[1]}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in rows:
        print("맞음" if not r["wrong"] else "틀림", r["type"], r["question"], *r["wrong"], sep=" | ")
    times = sorted(r["answer"]["seconds"] for r in rows if r["answer"])
    print(f"\n{sum(not r['wrong'] for r in rows)}/{len(rows)}개 맞음, 걸린 시간 중앙값 {times[len(times) // 2]}초, 최대 {times[-1]}초")
