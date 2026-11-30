import importlib.util
import pathlib
import sys
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "delete-merged-branch" / "delete_merged_branch.py"


def load_module():
    spec = importlib.util.spec_from_file_location("delete_merged_branch", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["delete_merged_branch"] = mod
    spec.loader.exec_module(mod)
    return mod


del_mod = load_module()


class TestDeleteMergedBranch(unittest.TestCase):
    def test_guards_skip_unmerged_wrong_base_fork_protected_and_prefix(self):
        base_kwargs = dict(
            pr_merged=True,
            base_branch="main",
            target_base_branch="main",
            head_branch="feat/my-branch",
            repository="DawanNguyen/aivn-common-action-flows",
            head_repo="DawanNguyen/aivn-common-action-flows",
            protected_patterns=["main", "master", "develop", "release/*"],
            allowed_prefixes=[],
        )

        # Eligible happy path
        ok, _ = del_mod.evaluate_branch_deletion(**base_kwargs)
        self.assertTrue(ok)

        # Closed without merging
        ok, reason = del_mod.evaluate_branch_deletion(**{**base_kwargs, "pr_merged": False})
        self.assertFalse(ok)
        self.assertIn("without merging", reason)

        # Merged into non-main branch
        ok, reason = del_mod.evaluate_branch_deletion(**{**base_kwargs, "base_branch": "develop"})
        self.assertFalse(ok)
        self.assertIn("does not match target", reason)

        # Fork PR
        ok, reason = del_mod.evaluate_branch_deletion(**{**base_kwargs, "head_repo": "someone-else/forked-repo"})
        self.assertFalse(ok)
        self.assertIn("fork PR", reason)

        # Protected branches (exact + glob)
        for protected in ("main", "master", "develop", "release/v1.0"):
            ok, reason = del_mod.evaluate_branch_deletion(**{**base_kwargs, "head_branch": protected})
            self.assertFalse(ok)
            self.assertIn("protected", reason)

        # Allowed prefixes filter
        ok, reason = del_mod.evaluate_branch_deletion(
            **{**base_kwargs, "head_branch": "experiment/foo", "allowed_prefixes": ["feat/", "fix/"]}
        )
        self.assertFalse(ok)
        self.assertIn("allowed prefixes", reason)

        ok, _ = del_mod.evaluate_branch_deletion(
            **{**base_kwargs, "head_branch": "fix/typo", "allowed_prefixes": ["feat/", "fix/"]}
        )
        self.assertTrue(ok)

    def test_build_delete_ref_url_preserves_slashes_and_encodes_special_chars(self):
        url = del_mod.build_delete_ref_url(
            "https://api.github.com/",
            "DawanNguyen/aivn-common-action-flows",
            "feat/delete branch#1",
        )
        self.assertEqual(
            url,
            "https://api.github.com/repos/DawanNguyen/aivn-common-action-flows/git/refs/heads/feat/delete%20branch%231",
        )

    def test_delete_merged_branch_dry_run_success_already_deleted_and_error(self):
        calls = []

        def fake_delete_204(url, token):
            calls.append((url, token))
            return 204, ""

        common = dict(
            repository="DawanNguyen/aivn-common-action-flows",
            head_repo="DawanNguyen/aivn-common-action-flows",
            head_branch="feat/test-branch",
            base_branch="main",
            target_base_branch="main",
            pr_merged=True,
            pr_number="42",
            protected_patterns=["main", "master", "develop", "release/*"],
            allowed_prefixes=[],
            github_token="ghs_secret_token",
        )

        # Dry run never sends HTTP request
        rc, deleted, reason = del_mod.delete_merged_branch(**common, dry_run=True, http_delete=fake_delete_204)
        self.assertEqual(rc, 0)
        self.assertFalse(deleted)
        self.assertIn("dry_run=true", reason)
        self.assertEqual(calls, [])

        # Live delete (204 No Content)
        rc, deleted, _ = del_mod.delete_merged_branch(**common, dry_run=False, http_delete=fake_delete_204)
        self.assertEqual(rc, 0)
        self.assertTrue(deleted)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][0].endswith("/git/refs/heads/feat/test-branch"))

        # Already deleted (422 Reference does not exist) succeeds cleanly
        rc, deleted, reason = del_mod.delete_merged_branch(
            **common,
            dry_run=False,
            http_delete=lambda u, t: (422, '{"message": "Reference does not exist"}'),
        )
        self.assertEqual(rc, 0)
        self.assertFalse(deleted)
        self.assertIn("already deleted", reason)

        # Unexpected error (403) fails and redacts token
        with self.assertRaises(SystemExit) as ctx:
            del_mod.delete_merged_branch(
                **common,
                dry_run=False,
                http_delete=lambda u, t: (403, "Forbidden for ghs_secret_token"),
            )
        self.assertIn("HTTP 403", str(ctx.exception))
        self.assertNotIn("ghs_secret_token", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
