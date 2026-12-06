import unittest

from tests.support import ClassroomTest, scenario


class OriginalAnswerFlow(ClassroomTest):
    def test_previous_answer_becomes_final(self):
        attempt_id = "review-v1"
        self.start(attempt_id)
        before = self.t("/history", attempt_id=attempt_id)["answer"]
        self.assertIsNone(before)
        self.t("/seal", expect=409, attempt_id=attempt_id, request_id="finish")

        first = self.t("/answer", attempt_id=attempt_id, answer_id="甲")
        refusal = self.t("/answer", expect=409, attempt_id=attempt_id, answer_id="乙")
        issued = self.t("/seal", attempt_id=attempt_id, request_id="finish")
        self.restart()
        recalled = self.t("/lookup", attempt_id=attempt_id, request_id="finish")
        history = self.t("/history", attempt_id=attempt_id)["answer"]
        self.assertEqual(self.t("/answer", attempt_id=attempt_id, answer_id="甲"), first)

        expected = {"answer_id": "甲", "correct": True, "later_error": "answer_already_fixed"}
        actual = {"answer_id": first["answer_id"], "correct": first["correct"],
                  "later_error": refusal["error"]}
        expected_closeout = {"status": "sealed", "answer_id": "甲", "same_receipt": True}
        actual_closeout = {"status": recalled["status"],
                           "answer_id": recalled["summary"]["answer"]["answer_id"],
                           "same_receipt": issued == recalled and
                           recalled["summary"]["answer"] == first == history}
        self.assertEqual(actual, expected)
        self.assertEqual(actual_closeout, expected_closeout)
        scenario("answer-review-v1", {"edition_id": "touch-v1", "submissions": ["甲", "乙"]},
                 expected, actual, expected_closeout, actual_closeout,
                 ["learners/answers.py", "learners/history.py", "closeout/seal.py"],
                 "普通题次首次提交甲即按 touch-v1 定卷，后交乙不改变答卷或收课件。")


if __name__ == "__main__":
    unittest.main()
