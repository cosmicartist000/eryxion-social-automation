import unittest

from telegram.apply_decision import apply_decision


class TelegramApprovalTests(unittest.TestCase):
    def make_queue(self, **overrides):
        post = {
            "post_id": "ERY2612111",
            "approval_status": "pending_review",
            "qa_status": "passed",
            "instagram_status": "pending",
            "facebook_status": "pending",
        }
        post.update(overrides)
        return {"posts": [post]}

    def decide(self, queue, decision="approve", user="12345", chat="67890"):
        return apply_decision(queue, "ERY2612111", decision, user, chat, "12345", "67890")

    def test_approve_pending_quality_passed_post(self):
        queue = self.make_queue()
        self.assertTrue(self.decide(queue))
        self.assertEqual(queue["posts"][0]["approval_status"], "approved")
        self.assertEqual(queue["posts"][0]["approval_channel"], "telegram")

    def test_reject_pending_post(self):
        queue = self.make_queue()
        self.assertTrue(self.decide(queue, decision="reject"))
        self.assertEqual(queue["posts"][0]["approval_status"], "rejected")

    def test_unauthorised_user_is_blocked(self):
        with self.assertRaises(PermissionError):
            self.decide(self.make_queue(), user="99999")

    def test_unauthorised_chat_is_blocked(self):
        with self.assertRaises(PermissionError):
            self.decide(self.make_queue(), chat="99999")

    def test_missing_allowlist_is_blocked(self):
        with self.assertRaises(PermissionError):
            apply_decision(self.make_queue(), "ERY2612111", "approve", "12345", "67890", "", "67890")

    def test_quality_gate_is_enforced(self):
        with self.assertRaisesRegex(ValueError, "QA"):
            self.decide(self.make_queue(qa_status="failed"))

    def test_published_post_cannot_be_changed(self):
        with self.assertRaisesRegex(ValueError, "already been published"):
            self.decide(self.make_queue(instagram_status="published"))

    def test_conflicting_second_decision_is_blocked(self):
        queue = self.make_queue()
        self.decide(queue, decision="approve")
        with self.assertRaisesRegex(ValueError, "current approval status"):
            self.decide(queue, decision="reject")

    def test_duplicate_same_decision_is_idempotent(self):
        queue = self.make_queue()
        self.assertTrue(self.decide(queue, decision="approve"))
        self.assertFalse(self.decide(queue, decision="approve"))

    def test_unknown_post_is_blocked(self):
        with self.assertRaisesRegex(ValueError, "not found"):
            apply_decision(self.make_queue(), "missing", "approve", "12345", "67890", "12345", "67890")

    def test_invalid_decision_is_blocked(self):
        with self.assertRaisesRegex(ValueError, "approve or reject"):
            self.decide(self.make_queue(), decision="publish")


if __name__ == "__main__":
    unittest.main()
