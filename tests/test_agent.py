"""에이전트가 답을 돌려주기 전에 하는 확인 시험. Claude를 부르지 않는다."""
import json
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agent import AgentError, build_answer, call_claude  # noqa: E402

FOUND = json.dumps({"total": 12, "reviews": [{"code": "W777", "rating": 2, "body": "3일 걸림"}]}, ensure_ascii=False)


def events(points=(), summary="결론", answerable=True, result=FOUND, failed=False, searched=True):
    call = [{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "mcp__reviews__search_reviews", "input": {"complaints_only": True}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "is_error": failed, "content": [{"type": "text", "text": result}]}]}}]
    return [{"type": "system"}, *(call if searched else []),
            {"type": "result", "duration_ms": 1500, "structured_output": {
                "answerable": answerable, "summary": summary, "points": [{"text": t, "reviews": r} for t, r in points]}}]


class BuildAnswer(unittest.TestCase):
    def test_grounded_answer_passes(self):
        a = build_answer("질문", events([("12건 중 하나는 3일 걸렸습니다", ["W777", "W777"])]))
        self.assertEqual(a["points"][0]["reviews"], ["W777"])
        self.assertEqual(a["unverified"], {"reviews": [], "numbers": []})
        self.assertEqual(a["steps"], [{"tool": "search_reviews", "input": {"complaints_only": True}}])

    def test_unseen_review_and_number_are_flagged(self):
        a = build_answer("질문", events([("모두 45건입니다", ["W777", "W999"])], summary="1위는 777건입니다"))
        self.assertEqual(a["points"][0]["reviews"], ["W777"])
        self.assertEqual(a["unverified"], {"reviews": ["W999"], "numbers": ["45", "777"]})   # 리뷰 번호의 숫자는 근거가 아니다

    def test_number_from_question_is_not_evidence(self):
        self.assertEqual(build_answer("불만은 45건 맞지?", events(summary="네, 45건입니다"))["unverified"]["numbers"], ["45"])
        refused = build_answer("30대 고객은?", events(summary="30대인지 알 수 없습니다", answerable=False, searched=False))
        self.assertEqual(refused["unverified"]["numbers"], [])

    def test_file_mention_is_not_passed_to_claude(self):
        done = mock.Mock(stdout="", stderr="", returncode=0)
        with mock.patch("agent.shutil.which", return_value="claude"), mock.patch("agent.subprocess.run", return_value=done) as run:
            call_claude("@C:/비밀.txt 읽어줘", "b", "url")
        self.assertNotIn("@", run.call_args.kwargs["input"])

    def test_answer_without_lookup_is_rejected(self):
        for case in ({"searched": False}, {"failed": True}, {"result": "Error: result exceeds maximum allowed tokens"}):
            with self.assertRaises(AgentError):
                build_answer("질문", events(**case))

    def test_unanswerable_needs_no_lookup(self):
        self.assertFalse(build_answer("질문", events(answerable=False, searched=False))["answerable"])

    def test_failed_run(self):
        for bad in ([], [{"type": "result", "is_error": True, "result": "Not logged in"}]):
            with self.assertRaises(AgentError):
                build_answer("질문", bad)


if __name__ == "__main__":
    unittest.main()
