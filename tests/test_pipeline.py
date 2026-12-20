"""AI를 부르지 않는 자동 시험. 실행: python -m unittest discover tests"""
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import accept_inbox  # noqa: E402
import classify  # noqa: E402
import corrections  # noqa: E402
import report  # noqa: E402
from compare_week6 import evaluate  # noqa: E402
from sheet_columns import read_labels  # noqa: E402

squeeze = lambda s: re.sub(r"\s", "", str(s))  # noqa: E731


class Leak(unittest.TestCase):
    def setUp(self):
        self.sets = {k: {squeeze(r) for r in read_labels(p)["review"]} for k, p in classify.GOLD_FILES.items()}

    def test_no_review_in_two_sets(self):
        a, b, c = self.sets.values()
        self.assertFalse(a & b or a & c or b & c)

    def test_prompt_has_no_gold_text(self):
        for version in ("v2", "v21c", "v3"):
            prompt = squeeze(classify.build_prompt(version))
            for review in set().union(*self.sets.values()):
                for i in range(len(review) - 7):
                    self.assertNotIn(review[i:i + 8], prompt)


class FixOutput(unittest.TestCase):
    def fix(self, **kw):
        return classify.fix_output({"is_food": "Y", "category": "채소", "has_complaint": "Y", "main": "맛", "sub": "없음", **kw}, "v3")

    def test_rules(self):
        self.assertEqual(self.fix(is_food="N")["main"], "없음")
        self.assertEqual(self.fix(is_food="N")["category"], "판단불가")
        self.assertEqual(self.fix(has_complaint="N")["main"], "불만없음")
        self.assertEqual(self.fix(main="불만없음")["main"], "기타")
        self.assertEqual(self.fix(sub="맛")["sub"], "없음")
        self.assertEqual(self.fix()["auto_fixed"], "")


class NewBatch(unittest.TestCase):
    """새 리뷰 파일을 넣었을 때"""

    def run_load(self, is_food="Y", corr=None):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pd.DataFrame([{"id": "T001", "rating": 1, "review": "물러요", "category": "과일", "reason": "x"}]).to_csv(d / "b.csv", index=False)
            pd.DataFrame([{"id": "T001", "is_food": is_food, "category": "채소", "has_complaint": "Y", "main": "신선도",
                           "sub": "없음", "reason": "r"}]).to_csv(d / "pred_claude_sonnet_v3_b.csv", index=False)
            if corr:
                pd.DataFrame([corr]).to_csv(d / "corrections_b.csv", index=False)
            with mock.patch.object(report, "WEEKLY", d), mock.patch.object(corrections, "PRED_DIR", d):
                return report.load("b")

    def test_extra_columns_do_not_break(self):
        self.assertEqual(self.run_load()["category"].tolist(), ["채소"])

    def test_failed_classification_stops(self):
        with self.assertRaises(AssertionError):
            self.run_load(is_food=None)

    def test_correction_applied_or_stops(self):
        c = {"id": "T001", "field": "main", "before": "신선도", "after": "포장", "reason": "이유", "source": "검토"}
        self.assertEqual(self.run_load(corr=c)["main"].tolist(), ["포장"])
        with self.assertRaises(AssertionError):
            self.run_load(corr={**c, "before": "맛"})


class AutoRun(unittest.TestCase):
    """Airflow가 사람 없이 돌릴 때"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for d in ("inbox", "weekly", "pred"):
            (self.dir / d).mkdir()
        for target, name, d in [(accept_inbox, "INBOX", "inbox"), (accept_inbox, "WEEKLY", "weekly"),
                                (accept_inbox, "PRED_DIR", "pred"), (classify, "OUT_DIR", "pred")]:
            patch = mock.patch.object(target, name, self.dir / d)
            patch.start()
            self.addCleanup(patch.stop)

    def accept(self, text, name="새묶음.csv", encoding="utf-8"):
        (self.dir / "inbox" / name).write_text(text, encoding=encoding)
        return accept_inbox.main()

    def test_accept(self):
        self.assertEqual(accept_inbox.main(), 99)   # 새 파일 없음
        self.assertEqual(self.accept("id,rating,review\nT001,5,좋아요\n"), 0)
        self.assertTrue((self.dir / "weekly" / "새묶음.csv").exists())
        self.assertEqual(self.accept("id,rating,review\nT001,5,좋아요\n"), 1)   # 같은 이름

    def test_uppercase_extension(self):
        self.assertEqual(self.accept("id,rating,review\nT001,5,좋아요\n", "둘째.CSV"), 0)
        self.assertEqual([p.name for p in (self.dir / "weekly").iterdir()], ["둘째.csv"])

    def test_reject(self):
        head = "id,rating,review\n"
        for i, (text, enc) in enumerate([("", "utf-8"), (head, "utf-8"), ("id,rating\nT001,5\n", "utf-8"),
                                         (head + "T001,6,좋아요\n", "utf-8"), (head + "T001,5, \n", "utf-8"), (head + "T001,5,가\0나\n", "utf-8"),
                                         (head + "1,5,좋아요\n", "utf-8"), (head + "T001,5,가\nT001,5,나\n", "utf-8"),
                                         (head + "T001,5,좋아요\n", "cp949")]):
            with self.subTest(text=text, enc=enc):
                self.assertEqual(self.accept(text, f"b{i}.csv", enc), 1)
                self.assertTrue((self.dir / "inbox" / "rejected" / f"b{i}.csv.txt").read_text(encoding="utf-8"))
        self.assertEqual(self.accept(head + "T001,5,좋아요\n", "a;b.csv"), 1)
        self.assertEqual(list((self.dir / "weekly").iterdir()), [])

    def run_classify(self, broken):
        called = []

        def run(review, rating):
            called.append(review)
            if review in broken:
                raise RuntimeError("한도 초과")
            return {"is_food": "Y", "category": "채소", "has_complaint": "N", "main": "불만없음", "sub": "없음", "reason": "r"}

        path = self.dir / "weekly" / "b.csv"
        pd.DataFrame([{"id": f"T{i:03}", "rating": 5, "review": f"리뷰{i}"} for i in range(30)]).to_csv(path, index=False)
        argv = ["classify.py", "--backend", "claude", "--model", "sonnet", "--prompt", "v3", "--resume", "--workers", "1", "--input", str(path)]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(classify.time, "sleep"), \
                mock.patch.object(classify, "make_claude_runner", lambda *_: run):
            try:
                classify.main()
                return called, True
            except SystemExit:
                return called, False

    def test_resume_stops_then_continues(self):
        called, ok = self.run_classify({f"리뷰{i}" for i in range(10, 30)})
        self.assertFalse(ok)
        self.assertEqual(len(called), 10 + 5 * 3)   # 10건 성공, 5건이 3번씩 실패한 뒤 멈춤
        called, ok = self.run_classify(set())
        self.assertTrue(ok)
        self.assertEqual(len(called), 20)           # 성공한 10건은 다시 부르지 않음
        saved = pd.read_csv(self.dir / "pred" / "pred_claude_sonnet_v3_b.csv")
        self.assertEqual((saved["id"].nunique(), len(saved), saved["is_food"].notna().all()), (30, 30, True))


class PublishedScores(unittest.TestCase):
    """문서에 적은 점수가 저장된 결과에서 그대로 나오는가"""

    def test_scores(self):
        for name, gold, expected in [("claude_sonnet_v2_holdout", "holdout", 90.4),
                                     ("ollama_exaone3.5-7.8b_v2_holdout", "holdout", 65.4),
                                     ("ml_tfidf-lr_holdout", "holdout", 28.8),
                                     ("claude_sonnet_v21c_holdout2", "holdout2", 91.8),
                                     ("claude_sonnet_v3_holdout2", "holdout2", 95.9)]:
            self.assertEqual(round(evaluate(name, gold, write=False)["exact"] * 100, 1), expected, name)


if __name__ == "__main__":
    unittest.main()
