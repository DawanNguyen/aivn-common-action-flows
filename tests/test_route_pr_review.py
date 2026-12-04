import importlib.util
import pathlib
import sys
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "route-pr-review" / "route_pr_review.py"


def load_module():
    spec = importlib.util.spec_from_file_location("route_pr_review", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["route_pr_review"] = mod
    spec.loader.exec_module(mod)
    return mod


route_mod = load_module()

REPO = "DawanNguyen/aivn-common-action-flows"


class TestRoutePrReview(unittest.TestCase):
    def test_case1_pr_created_or_synchronized_always_routes_to_flash_lite(self):
        payload = {
            "before": "1111111111111111111111111111111111111111",
            "after": "2222222222222222222222222222222222222222",
            "pull_request": {
                "number": 42,
                "state": "open",
                "draft": False,
                "title": "Even if title says @hydrogen or @CanhSatChinhTa, PR events stay Flash-Lite",
                "user": {"login": "alice", "type": "User"},
                "head": {"sha": "2222222222222222222222222222222222222222", "repo": {"full_name": REPO}},
                "labels": [],
            },
        }
        for action in ("opened", "synchronize", "ready_for_review", "reopened"):
            decision = route_mod.evaluate_routing(
                event_name="pull_request",
                event_action=action,
                payload=payload,
                repository=REPO,
            )
            self.assertTrue(decision.should_run)
            self.assertEqual(decision.trigger_mode, "pr-created")
            self.assertEqual(decision.event_action, action)
            self.assertEqual(decision.before_sha, "1111111111111111111111111111111111111111")
            self.assertEqual(decision.after_sha, "2222222222222222222222222222222222222222")
            self.assertEqual(decision.model, "gemini-3.5-flash-lite")
            self.assertEqual(decision.model_tier, "flash-lite")
            self.assertEqual(decision.hydrogen_mode, "")
            self.assertEqual(decision.thinking_level, "")
            self.assertEqual(decision.pr_number, "42")

        # Raw push before PR creation must never trigger AI review
        decision_push = route_mod.evaluate_routing(
            event_name="push",
            event_action="",
            payload={"ref": "refs/heads/feat/wip"},
            repository=REPO,
        )
        self.assertFalse(decision_push.should_run)
        self.assertIn("push", decision_push.reason)

        # labeled / edited should NOT trigger Case 1
        decision_labeled = route_mod.evaluate_routing(
            event_name="pull_request",
            event_action="labeled",
            payload=payload,
            repository=REPO,
        )
        self.assertFalse(decision_labeled.should_run)

    def test_case1_skips_draft_fork_bot_and_opt_out_label(self):
        base_pr = {
            "number": 10,
            "state": "open",
            "draft": False,
            "user": {"login": "alice", "type": "User"},
            "head": {"repo": {"full_name": REPO}},
            "labels": [],
        }

        draft = route_mod.evaluate_routing(
            event_name="pull_request",
            event_action="opened",
            payload={"pull_request": {**base_pr, "draft": True}},
            repository=REPO,
        )
        self.assertFalse(draft.should_run)
        self.assertIn("draft", draft.reason)

        fork = route_mod.evaluate_routing(
            event_name="pull_request",
            event_action="opened",
            payload={"pull_request": {**base_pr, "head": {"repo": {"full_name": "external/fork"}}}},
            repository=REPO,
        )
        self.assertFalse(fork.should_run)
        self.assertIn("fork", fork.reason)

        bot = route_mod.evaluate_routing(
            event_name="pull_request",
            event_action="opened",
            payload={"pull_request": {**base_pr, "user": {"login": "dependabot[bot]", "type": "Bot"}}},
            repository=REPO,
        )
        self.assertFalse(bot.should_run)
        self.assertIn("bot", bot.reason)

        labeled = route_mod.evaluate_routing(
            event_name="pull_request",
            event_action="opened",
            payload={"pull_request": {**base_pr, "labels": [{"name": "skip-ai-review"}]}},
            repository=REPO,
        )
        self.assertFalse(labeled.should_run)
        self.assertIn("opt-out label", labeled.reason)

    def test_case2_hydrogen_commands_canh_sat_chinh_ta_and_guards(self):
        def make_comment(body: str, *, assoc: str = "MEMBER", user_type: str = "User", is_pr: bool = True):
            issue = {"number": 77, "state": "open"}
            if is_pr:
                issue["pull_request"] = {"url": "https://api.github.com/repos/x/y/pulls/77"}
            return {
                "issue": issue,
                "comment": {
                    "id": 9001,
                    "body": body,
                    "author_association": assoc,
                    "user": {"login": "reviewer1", "type": user_type},
                },
            }

        # Generic @hydrogen / @gemini-hydrogen / /review / /ai-review and @neon are removed -> ignored
        for ignored_cmd in ("@hydrogen please check", "@gemini-hydrogen check", "/review", "/ai-review", "@neon run deep review"):
            d_ignored = route_mod.evaluate_routing(
                event_name="issue_comment",
                event_action="created",
                payload=make_comment(ignored_cmd),
                repository=REPO,
            )
            self.assertFalse(d_ignored.should_run, f"Unexpected trigger for {ignored_cmd}")

        # Specialized Hydrogen command: @CanhSatChinhTa and /canh-sat-chinh-ta
        d_cs = route_mod.evaluate_routing(
            event_name="issue_comment",
            event_action="created",
            payload=make_comment("@CanhSatChinhTa check docs/README.md"),
            repository=REPO,
        )
        self.assertTrue(d_cs.should_run)
        self.assertEqual(d_cs.trigger_mode, "reviewer-mention")
        self.assertEqual(d_cs.model, "gemini-4-hydrogen")
        self.assertEqual(d_cs.model_tier, "hydrogen")
        self.assertEqual(d_cs.hydrogen_mode, "canh-sat-chinh-ta")
        self.assertEqual(d_cs.reviewer_prompt, "check docs/README.md")
        self.assertEqual(d_cs.comment_kind, "issue_comment")

        d_slash = route_mod.evaluate_routing(
            event_name="issue_comment",
            event_action="created",
            payload=make_comment("/canh-sat-chinh-ta check Vietnamese spelling"),
            repository=REPO,
        )
        self.assertTrue(d_slash.should_run)
        self.assertEqual(d_slash.model, "gemini-4-hydrogen")
        self.assertEqual(d_slash.hydrogen_mode, "canh-sat-chinh-ta")

        # Separate flow isolation via allowed_modes
        d_summary_only_comment = route_mod.evaluate_routing(
            event_name="issue_comment",
            event_action="created",
            payload=make_comment("@CanhSatChinhTa check docs"),
            repository=REPO,
            allowed_modes=["summary"],
        )
        self.assertFalse(d_summary_only_comment.should_run)

        d_cs_only_pr = route_mod.evaluate_routing(
            event_name="pull_request",
            event_action="opened",
            payload={
                "pull_request": {
                    "number": 42,
                    "state": "open",
                    "draft": False,
                    "user": {"login": "alice", "type": "User"},
                    "head": {"sha": "2222", "repo": {"full_name": REPO}},
                }
            },
            repository=REPO,
            allowed_modes=["canh-sat-chinh-ta"],
        )
        self.assertFalse(d_cs_only_pr.should_run)

        # Plain discussion -> ignored
        d_plain = route_mod.evaluate_routing(
            event_name="issue_comment",
            event_action="created",
            payload=make_comment("LGTM, merging after CI passes!"),
            repository=REPO,
        )
        self.assertFalse(d_plain.should_run)

        # Inline code mention -> ignored
        d_code = route_mod.evaluate_routing(
            event_name="issue_comment",
            event_action="created",
            payload=make_comment("Remember you can type `@CanhSatChinhTa` if needed."),
            repository=REPO,
        )
        self.assertFalse(d_code.should_run)

        # Unauthorized commenter -> blocked
        d_unauth = route_mod.evaluate_routing(
            event_name="issue_comment",
            event_action="created",
            payload=make_comment("@CanhSatChinhTa run check", assoc="NONE"),
            repository=REPO,
        )
        self.assertFalse(d_unauth.should_run)
        self.assertIn("association", d_unauth.reason)

        # Non-PR issue -> skipped
        d_issue = route_mod.evaluate_routing(
            event_name="issue_comment",
            event_action="created",
            payload=make_comment("@CanhSatChinhTa hello", is_pr=False),
            repository=REPO,
        )
        self.assertFalse(d_issue.should_run)

        # Manual dispatch accepts flash-lite and canh-sat-chinh-ta, rejects removed hydrogen/review
        d_manual_bad = route_mod.evaluate_routing(
            event_name="workflow_dispatch",
            event_action="",
            payload={},
            repository=REPO,
            manual_pr_number="42",
            manual_model="hydrogen",
        )
        self.assertFalse(d_manual_bad.should_run)

        d_manual_cs = route_mod.evaluate_routing(
            event_name="workflow_dispatch",
            event_action="",
            payload={},
            repository=REPO,
            allowed_modes=["canh-sat-chinh-ta"],
            manual_pr_number="42",
            manual_model="canh-sat-chinh-ta",
        )
        self.assertTrue(d_manual_cs.should_run)
        self.assertEqual(d_manual_cs.model, "gemini-4-hydrogen")
        self.assertEqual(d_manual_cs.hydrogen_mode, "canh-sat-chinh-ta")

        # Self-marker loop guard -> skipped
        d_loop = route_mod.evaluate_routing(
            event_name="issue_comment",
            event_action="created",
            payload=make_comment("<!-- aivn-ai-review:auto-summary -->\n@CanhSatChinhTa"),
            repository=REPO,
        )
        self.assertFalse(d_loop.should_run)
        self.assertIn("loop guard", d_loop.reason)

    def test_inline_review_comment_captures_file_and_line_context(self):
        payload = {
            "pull_request": {
                "number": 88,
                "state": "open",
                "head": {"repo": {"full_name": REPO}},
            },
            "comment": {
                "id": 555,
                "body": "@CanhSatChinhTa check this docstring",
                "path": "src/cache.py",
                "line": 42,
                "diff_hunk": "@@ -40,3 +40,4 @@\n+def get():\n+    '''Helps you easily get value.'''",
                "author_association": "OWNER",
                "user": {"login": "lead", "type": "User"},
            },
        }
        decision = route_mod.evaluate_routing(
            event_name="pull_request_review_comment",
            event_action="created",
            payload=payload,
            repository=REPO,
        )
        self.assertTrue(decision.should_run)
        self.assertEqual(decision.model, "gemini-4-hydrogen")
        self.assertEqual(decision.hydrogen_mode, "canh-sat-chinh-ta")
        self.assertEqual(decision.comment_kind, "review_comment")
        self.assertIn("src/cache.py:42", decision.comment_context)
        self.assertIn("Helps you easily", decision.comment_context)


if __name__ == "__main__":
    unittest.main()
