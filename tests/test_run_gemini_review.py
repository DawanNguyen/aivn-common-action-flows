import importlib.util
import json
import pathlib
import sys
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "run-gemini-review" / "run_gemini_review.py"


def load_module():
    spec = importlib.util.spec_from_file_location("run_gemini_review", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_gemini_review"] = mod
    spec.loader.exec_module(mod)
    return mod


rev_mod = load_module()

SAMPLE_SUMMARY_JSON = {
    "pr_type": "feat",
    "risk_level": "medium",
    "risk_reason": "Touches cache TTL handling in one module.",
    "tldr": "Adds a TTL cache helper and unit tests for expiry.",
    "key_changes": [
        {"area": "Cache", "summary": "Adds TTL lookup in cache.py.", "files": ["src/cache.py"]},
    ],
    "file_walkthrough": [
        {"path": "src/cache.py", "change_type": "added", "summary": "Implements TTL cache lookup."},
    ],
    "review_focus": [
        {"severity": "attention", "file": "src/cache.py", "line_hint": "get", "point": "Verify clock monotonicity."},
    ],
    "checks_and_gaps": {
        "tests_included": True,
        "docs_updated": False,
        "breaking_change": False,
        "missing_items": [],
    },
    "commit_changes": [
        {"sha": "abcdef1", "summary": "Adds TTL lookup in src/cache.py."},
    ],
}


class TestRunGeminiReview(unittest.TestCase):
    def test_build_diff_bundle_filters_include_exclude_and_counts_reviewable_lines(self):
        files = [
            {"filename": "package-lock.json", "status": "modified", "additions": 500, "deletions": 200, "patch": "+lock"},
            {"filename": "assets/diagram.png", "status": "added", "additions": 0, "deletions": 0, "patch": None},
            {"filename": "docs/notes.md", "status": "modified", "additions": 40, "deletions": 10, "patch": "+doc"},
            {"filename": "src/app.py", "status": "modified", "additions": 3, "deletions": 1, "patch": "+print('ok')"},
            {"filename": "src/big.py", "status": "modified", "additions": 100, "deletions": 0, "patch": "+" + ("x" * 2000)},
        ]
        diff_text, included, skipped, adds, dels = rev_mod.build_diff_bundle(
            files,
            include_globs=["src/**"],
            exclude_globs=rev_mod.parse_csv(rev_mod.DEFAULT_EXCLUDE_GLOBS),
            max_files=10,
            max_diff_chars=900,
        )
        self.assertIn("src/app.py", included)
        self.assertEqual(adds, 103)
        self.assertEqual(dels, 1)
        self.assertEqual(len(skipped), 3)
        self.assertIn("package-lock.json", skipped[0])
        self.assertIn("assets/diagram.png", skipped[1])
        self.assertIn("docs/notes.md", skipped[2])
        self.assertIn("diff truncated", diff_text)

    def test_pr_created_uses_flash_lite_and_renders_summary_without_neon_or_icons(self):
        calls = []

        def fake_http(method: str, url: str, headers: dict[str, str], body: bytes | None):
            calls.append((method, url, headers, body))
            if method == "GET" and url.endswith("/pulls/15"):
                return 200, json.dumps(
                    {
                        "number": 15,
                        "state": "open",
                        "title": "Add caching layer",
                        "body": "Implements TTL cache",
                        "user": {"login": "alice"},
                        "base": {"ref": "main"},
                        "head": {"ref": "feat/cache", "sha": "abcdef1234567890", "repo": {"full_name": "org/repo"}},
                    }
                )
            if method == "GET" and "/pulls/15/files" in url:
                return 200, json.dumps(
                    [
                        {
                            "filename": "package-lock.json",
                            "status": "modified",
                            "additions": 400,
                            "deletions": 100,
                            "patch": "+lockfile",
                        },
                        {
                            "filename": "src/cache.py",
                            "status": "added",
                            "additions": 20,
                            "deletions": 0,
                            "patch": "@@ -0,0 +1,2 @@\n+def get():\n+    return 1",
                        },
                    ]
                )
            if method == "GET" and "/pulls/15/commits" in url:
                return 200, json.dumps(
                    [
                        {
                            "sha": "abcdef1234567890",
                            "html_url": "https://github.com/org/repo/commit/abcdef1234567890",
                            "commit": {
                                "message": "feat: add cache\n\ndetails",
                                "committer": {"date": "2026-12-05T03:19:48Z"},
                            },
                        }
                    ]
                )
            if method == "POST" and "models/gemini-3.5-flash-lite:generateContent" in url:
                self.assertEqual(headers.get("x-goog-api-key"), "secret-gemini-key")
                req_json = json.loads(body.decode("utf-8"))
                gen_cfg = req_json["generationConfig"]
                self.assertNotIn("thinkingConfig", gen_cfg)
                self.assertEqual(gen_cfg["responseMimeType"], "application/json")
                self.assertIn("responseJsonSchema", gen_cfg)
                self.assertNotIn("recommend_neon_review", gen_cfg["responseJsonSchema"]["properties"])
                return 200, json.dumps(
                    {"candidates": [{"content": {"parts": [{"text": json.dumps(SAMPLE_SUMMARY_JSON)}]}}]}
                )
            if method == "GET" and "/issues/15/comments" in url:
                return 200, json.dumps(
                    [{"id": 321, "body": f"{rev_mod.AUTO_SUMMARY_MARKER}\nold summary"}]
                )
            if method == "PATCH" and url.endswith("/issues/comments/321"):
                return 200, json.dumps({"html_url": "https://github.com/org/repo/pull/15#issuecomment-321"})
            raise AssertionError(f"Unexpected HTTP call: {method} {url}")

        rc, reviewed, url, model_used, changed_lines = rev_mod.run_gemini_review(
            repository="org/repo",
            pr_number="15",
            trigger_mode="pr-created",
            model="gemini-3.5-flash-lite",
            model_tier="flash-lite",
            thinking_level="",
            reviewer_login="alice",
            reviewer_prompt="",
            comment_id="",
            comment_kind="none",
            comment_context="",
            allow_fork_prs=False,
            max_diff_chars=120000,
            max_files=60,
            include_globs=["*"],
            exclude_globs=rev_mod.parse_csv(rev_mod.DEFAULT_EXCLUDE_GLOBS),
            repo_rules_file="",
            custom_instructions="",
            review_language="English",
            github_token="gh-secret",
            gemini_api_key="secret-gemini-key",
            http_call=fake_http,
        )
        self.assertEqual(rc, 0)
        self.assertTrue(reviewed)
        self.assertEqual(model_used, "gemini-3.5-flash-lite")
        self.assertEqual(changed_lines, 20)
        self.assertIn("#issuecomment-321", url)
        patch_calls = [c for c in calls if c[0] == "PATCH"]
        self.assertEqual(len(patch_calls), 1)
        posted_body = json.loads(patch_calls[0][3].decode("utf-8"))["body"]
        self.assertIn(rev_mod.AUTO_SUMMARY_MARKER, posted_body)
        self.assertIn("## Pull Request Summary", posted_body)
        self.assertNotIn("## AI Pull Request Summary", posted_body)
        self.assertIn("### Summary", posted_body)
        self.assertIn("### Changes", posted_body)
        self.assertIn("### Review Focus", posted_body)
        self.assertIn("### Verification & Gaps", posted_body)
        self.assertIn("### Change Log", posted_body)
        self.assertIn("| Commit | Commit Date | Title | Summary |", posted_body)
        self.assertNotIn("| Event |", posted_body)
        self.assertIn("[`abcdef1`](https://github.com/org/repo/commit/abcdef1234567890)", posted_body)
        self.assertIn("`2026/12/05 10:19`", posted_body)
        self.assertIn("Adds TTL lookup in src/cache.py.", posted_body)
        self.assertIn("1 file(s) reviewed (+20 / -0)", posted_body)
        self.assertNotIn("**Model**", posted_body)
        self.assertNotIn("**Commit**", posted_body)
        self.assertNotIn("AI Commands", posted_body)
        self.assertNotIn("Neon", posted_body)
        self.assertIn("<details>", posted_body)
        for icon in ("📋", "🟢", "🟡", "🔴", "🔵", "✅", "⚠️", "➖", "🧠", "⚡"):
            self.assertNotIn(icon, posted_body)

    def test_canh_sat_chinh_ta_calls_hydrogen_with_bilingual_slop_rules(self):
        calls = []

        def fake_http(method: str, url: str, headers: dict[str, str], body: bytes | None):
            calls.append((method, url, headers, body))
            if method == "GET" and url.endswith("/pulls/51"):
                return 200, json.dumps(
                    {
                        "number": 51,
                        "state": "open",
                        "title": "docs: add Vietnamese guide",
                        "body": "Giúp bạn dễ dàng sử lý dữ liệu.",
                        "user": {"login": "alice"},
                        "base": {"ref": "main"},
                        "head": {"ref": "docs/vi-guide", "sha": "9988776655443322", "repo": {"full_name": "org/repo"}},
                    }
                )
            if method == "POST" and "/reactions" in url:
                return 201, "{}"
            if method == "GET" and "/pulls/51/files" in url:
                return 200, json.dumps(
                    [
                        {
                            "filename": "docs/guide.md",
                            "status": "modified",
                            "additions": 2,
                            "deletions": 0,
                            "patch": "@@ -1,1 +1,3 @@\n+Giải pháp toàn diện giúp bạn dễ dàng sử lý lỗi.",
                        }
                    ]
                )
            if method == "POST" and "models/gemini-4-hydrogen:generateContent" in url:
                req_json = json.loads(body.decode("utf-8"))
                sys_text = req_json["systemInstruction"]["parts"][0]["text"]
                self.assertIn("CanhSatChinhTa", sys_text)
                self.assertIn("V1", sys_text)
                self.assertIn("P1", sys_text)
                self.assertEqual(req_json["generationConfig"]["thinkingConfig"]["thinkingLevel"], "HIGH")
                return 200, json.dumps(
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": "| Location | Category | Original | Suggested Fix |\n| :--- | :--- | :--- | :--- |\n| `docs/guide.md` | Grammar (VI) + AI Slop (V1, V4) | `Giải pháp toàn diện giúp bạn dễ dàng sử lý lỗi.` | `Sửa lỗi chính tả `sử lý` -> `xử lý` và bỏ cụm `toàn diện giúp bạn dễ dàng`.` |"
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                )
            if method == "POST" and url.endswith("/issues/51/comments"):
                return 201, json.dumps({"html_url": "https://github.com/org/repo/pull/51#issuecomment-555"})
            raise AssertionError(f"Unexpected HTTP call: {method} {url}")

        rc, reviewed, url, model_used, changed_lines = rev_mod.run_gemini_review(
            repository="org/repo",
            pr_number="51",
            trigger_mode="reviewer-mention",
            model="gemini-4-hydrogen",
            model_tier="hydrogen",
            hydrogen_mode="canh-sat-chinh-ta",
            thinking_level="HIGH",
            reviewer_login="reviewer1",
            reviewer_prompt="check docs/guide.md",
            comment_id="888",
            comment_kind="issue_comment",
            comment_context="",
            allow_fork_prs=False,
            max_diff_chars=120000,
            max_files=60,
            include_globs=["*"],
            exclude_globs=[],
            repo_rules_file="",
            custom_instructions="",
            review_language="English",
            github_token="gh-secret",
            gemini_api_key="secret-gemini-key",
            http_call=fake_http,
        )
        self.assertEqual(rc, 0)
        self.assertTrue(reviewed)
        self.assertEqual(model_used, "gemini-4-hydrogen")
        self.assertEqual(changed_lines, 2)
        self.assertIn("#issuecomment-555", url)
        comment_posts = [c for c in calls if c[0] == "POST" and c[1].endswith("/issues/51/comments")]
        self.assertEqual(len(comment_posts), 1)
        posted = json.loads(comment_posts[0][3].decode("utf-8"))["body"]
        self.assertIn("## CanhSatChinhTa (Grammar & AI Slop Check)", posted)
        gemini_bodies = [c[3].decode("utf-8") for c in calls if "generateContent" in c[1]]
        self.assertIn("Vietnamese stays Vietnamese", gemini_bodies[0])
        self.assertIn("<!-- aivn-ai-review:mention-canh-sat-chinh-ta -->", posted)

    def test_synchronize_push_updates_whole_pr_summary_and_appends_incremental_changelog(self):
        prior_changelog = [
            {
                "sha": "1111111",
                "url": "https://github.com/org/repo/commit/1111111111111111",
                "committed_at": "2026-12-04T20:30:00Z",
                "commit_date": "2026/12/05 03:30",
                "title": "feat: initial cache",
                "summary": "Adds initial cache module.",
            }
        ]
        prior_comment = (
            f"{rev_mod.AUTO_SUMMARY_MARKER}\n"
            "## Pull Request Summary\n\n"
            "### Change Log\n"
            f"{rev_mod.encode_changelog_marker(prior_changelog)}\n"
        )
        calls = []

        def fake_http(method: str, url: str, headers: dict[str, str], body: bytes | None):
            calls.append((method, url, headers, body))
            if method == "GET" and url.endswith("/pulls/30"):
                return 200, json.dumps(
                    {
                        "number": 30,
                        "state": "open",
                        "title": "Add caching",
                        "body": "",
                        "user": {"login": "alice"},
                        "base": {"ref": "main"},
                        "head": {"ref": "feat/cache", "sha": "2222222222222222", "repo": {"full_name": "org/repo"}},
                    }
                )
            if method == "GET" and "/pulls/30/files" in url:
                return 200, json.dumps(
                    [
                        {
                            "filename": "src/cache.py",
                            "status": "added",
                            "additions": 20,
                            "deletions": 0,
                            "patch": "@@ -0,0 +1,2 @@\n+def get():\n+    return 1",
                        },
                        {
                            "filename": "src/retry.py",
                            "status": "added",
                            "additions": 12,
                            "deletions": 0,
                            "patch": "@@ -0,0 +1,2 @@\n+def retry():\n+    return True",
                        },
                    ]
                )
            if method == "GET" and "/compare/1111111111111111...2222222222222222" in url:
                return 200, json.dumps(
                    {
                        "files": [
                            {
                                "filename": "src/retry.py",
                                "status": "added",
                                "additions": 12,
                                "deletions": 0,
                                "patch": "@@ -0,0 +1,2 @@\n+def retry():\n+    return True",
                            }
                        ],
                        "commits": [
                            {
                                "sha": "2222222222222222",
                                "html_url": "https://github.com/org/repo/commit/2222222222222222",
                                "commit": {
                                    "message": "fix: add retry helper",
                                    "committer": {"date": "2026-12-05T04:45:12Z"},
                                },
                            },
                        ],
                    }
                )
            if method == "GET" and "/issues/30/comments" in url:
                return 200, json.dumps([{"id": 777, "body": prior_comment}])
            if method == "POST" and "models/gemini-3.5-flash-lite:generateContent" in url:
                req_json = json.loads(body.decode("utf-8"))
                user_text = req_json["contents"][0]["parts"][0]["text"]
                self.assertIn("### Changed Files Diff", user_text)
                self.assertIn("src/cache.py", user_text)
                self.assertIn("src/retry.py", user_text)
                self.assertIn("### New Commits Diff (For Change Log Only)", user_text)
                self.assertIn("`2222222` fix: add retry helper", user_text)
                whole_summary = {
                    **SAMPLE_SUMMARY_JSON,
                    "tldr": "Adds TTL cache and retry helper across src/cache.py and src/retry.py.",
                    "commit_changes": [
                        {"sha": "2222222", "summary": "Adds retry helper for transient errors."},
                    ],
                }
                return 200, json.dumps(
                    {"candidates": [{"content": {"parts": [{"text": json.dumps(whole_summary)}]}}]}
                )
            if method == "PATCH" and url.endswith("/issues/comments/777"):
                return 200, json.dumps({"html_url": "https://github.com/org/repo/pull/30#issuecomment-777"})
            raise AssertionError(f"Unexpected HTTP call: {method} {url}")

        rc, reviewed, url, model_used, changed_lines = rev_mod.run_gemini_review(
            repository="org/repo",
            pr_number="30",
            trigger_mode="pr-created",
            event_action="synchronize",
            before_sha="1111111111111111",
            after_sha="2222222222222222",
            model="gemini-3.5-flash-lite",
            model_tier="flash-lite",
            thinking_level="",
            reviewer_login="alice",
            reviewer_prompt="",
            comment_id="",
            comment_kind="none",
            comment_context="",
            allow_fork_prs=False,
            max_diff_chars=120000,
            max_files=60,
            include_globs=["*"],
            exclude_globs=[],
            repo_rules_file="",
            custom_instructions="",
            review_language="English",
            github_token="gh-secret",
            gemini_api_key="secret-gemini-key",
            http_call=fake_http,
        )
        self.assertEqual(rc, 0)
        self.assertTrue(reviewed)
        self.assertEqual(model_used, "gemini-3.5-flash-lite")
        self.assertEqual(changed_lines, 32)
        self.assertTrue(any("/pulls/30/files" in c[1] for c in calls))
        patch_calls = [c for c in calls if c[0] == "PATCH"]
        self.assertEqual(len(patch_calls), 1)
        posted = json.loads(patch_calls[0][3].decode("utf-8"))["body"]
        self.assertIn("### Summary", posted)
        self.assertNotIn("Latest", posted)
        self.assertIn("2 file(s) reviewed (+32 / -0)", posted)
        self.assertIn("| Commit | Commit Date | Title | Summary |", posted)
        self.assertNotIn("| Event |", posted)
        row_new = "[`2222222`](https://github.com/org/repo/commit/2222222222222222) | `2026/12/05 11:45`"
        row_old = "[`1111111`](https://github.com/org/repo/commit/1111111111111111) | `2026/12/05 03:30`"
        self.assertIn(row_new, posted)
        self.assertIn(row_old, posted)
        self.assertLess(posted.index(row_new), posted.index(row_old))
        self.assertIn("Adds initial cache module.", posted)
        self.assertIn("Adds retry helper for transient errors.", posted)

    def test_changelog_sorts_latest_first_including_subminute_and_custom_timezone(self):
        commits = [
            {
                "sha": "aaaaaaa111111111",
                "message": "chore: first",
                "committed_at": "2026-12-05T01:00:10Z",
                "html_url": "",
            },
            {
                "sha": "bbbbbbb222222222",
                "message": "feat: same minute later",
                "committed_at": "2026-12-05T01:00:50Z",
                "html_url": "",
            },
            {
                "sha": "ccccccc333333333",
                "message": "fix: newest",
                "committed_at": "2026-12-05T02:15:00Z",
                "html_url": "https://ghes.example.com/org/repo/commit/ccccccc333333333",
            },
        ]
        rendered = rev_mod.render_pr_summary_markdown(
            raw_output=json.dumps(
                {
                    **SAMPLE_SUMMARY_JSON,
                    "commit_changes": [
                        {"sha": "aaaaaaa", "summary": "First commit."},
                        {"sha": "bbbbbbb", "summary": "Second commit same minute."},
                        {"sha": "ccccccc", "summary": "Third newest commit."},
                    ],
                }
            ),
            included_count=1,
            skipped_count=0,
            total_additions=10,
            total_deletions=2,
            commits_for_run=commits,
            repo_web_url="https://github.com/org/repo",
            timezone_name="Asia/Ho_Chi_Minh",
        )
        pos_c = rendered.index("[`ccccccc`](https://ghes.example.com/org/repo/commit/ccccccc333333333)")
        pos_b = rendered.index("[`bbbbbbb`](https://github.com/org/repo/commit/bbbbbbb222222222)")
        pos_a = rendered.index("[`aaaaaaa`](https://github.com/org/repo/commit/aaaaaaa111111111)")
        self.assertLess(pos_c, pos_b)
        self.assertLess(pos_b, pos_a)
        self.assertIn("`2026/12/05 09:15`", rendered)
        self.assertIn("`2026/12/05 08:00`", rendered)

        rendered_utc = rev_mod.render_pr_summary_markdown(
            raw_output="Plain fallback summary text",
            included_count=1,
            skipped_count=0,
            total_additions=1,
            total_deletions=0,
            commits_for_run=commits,
            repo_web_url="https://github.com/org/repo",
            timezone_name="UTC",
        )
        self.assertIn("| Commit | Commit Date | Title | Summary |", rendered_utc)
        self.assertIn("`2026/12/05 02:15`", rendered_utc)
        self.assertIn("`2026/12/05 01:00`", rendered_utc)
        self.assertLess(rendered_utc.index("ccccccc"), rendered_utc.index("bbbbbbb"))
        self.assertLess(rendered_utc.index("bbbbbbb"), rendered_utc.index("aaaaaaa"))

        rendered_offset = rev_mod.render_pr_summary_markdown(
            raw_output=json.dumps(SAMPLE_SUMMARY_JSON),
            included_count=1,
            skipped_count=0,
            total_additions=1,
            total_deletions=0,
            commits_for_run=[commits[2]],
            repo_web_url="https://github.com/org/repo",
            timezone_name="+09:00",
        )
        self.assertIn("`2026/12/05 11:15`", rendered_offset)

    def test_legacy_event_changelog_migrates_cleanly_and_sorts_after_dated_commits(self):
        legacy_comment = (
            f"{rev_mod.AUTO_SUMMARY_MARKER}\n"
            f"{rev_mod.encode_changelog_marker([{'sha': '1111111', 'event': 'opened', 'title': 'old', 'summary': 'Old summary.'}])}\n"
        )
        extracted = rev_mod.extract_existing_changelog(legacy_comment)
        merged = rev_mod.merge_changelog(
            existing_entries=extracted,
            commits_for_run=[
                {
                    "sha": "2222222222222222",
                    "message": "new",
                    "committed_at": "2026-12-05T03:00:00Z",
                    "html_url": "",
                }
            ],
            model_commit_changes=[{"sha": "2222222", "summary": "New summary."}],
            repo_web_url="https://github.com/org/repo",
            timezone_name="Asia/Ho_Chi_Minh",
        )
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["sha"], "2222222")
        self.assertEqual(merged[0]["commit_date"], "2026/12/05 10:00")
        self.assertEqual(merged[0]["url"], "https://github.com/org/repo/commit/2222222222222222")
        self.assertEqual(merged[1]["sha"], "1111111")
        self.assertEqual(merged[1]["commit_date"], "")
        self.assertEqual(merged[1]["url"], "https://github.com/org/repo/commit/1111111")
        section = "\n".join(rev_mod.render_changelog_section(merged))
        self.assertIn("| [`1111111`](https://github.com/org/repo/commit/1111111) | - | `old` | Old summary. |", section)

    def test_rejects_missing_pr_number_before_pr_exists(self):
        with self.assertRaises(SystemExit) as ctx:
            rev_mod.run_gemini_review(
                repository="org/repo",
                pr_number="",
                trigger_mode="pr-created",
                model="gemini-3.5-flash-lite",
                model_tier="flash-lite",
                thinking_level="",
                reviewer_login="",
                reviewer_prompt="",
                comment_id="",
                comment_kind="none",
                comment_context="",
                allow_fork_prs=False,
                max_diff_chars=120000,
                max_files=60,
                exclude_globs=[],
                repo_rules_file="",
                custom_instructions="",
                review_language="English",
                github_token="gh-secret",
                gemini_api_key="secret-gemini-key",
            )
        self.assertIn("valid open pull request number", str(ctx.exception))

    def test_run_gemini_review_hydrogen_mention_blocks_fork_pr(self):
        def fork_http(method: str, url: str, headers: dict[str, str], body: bytes | None):
            if method == "GET" and url.endswith("/pulls/22"):
                return 200, json.dumps(
                    {
                        "number": 22,
                        "state": "open",
                        "head": {"repo": {"full_name": "stranger/fork"}},
                    }
                )
            raise AssertionError(f"Should not make further HTTP calls for fork PR: {method} {url}")

        rc, reviewed, _, _, _ = rev_mod.run_gemini_review(
            repository="org/repo",
            pr_number="22",
            trigger_mode="reviewer-mention",
            model="gemini-4-hydrogen",
            model_tier="hydrogen",
            hydrogen_mode="canh-sat-chinh-ta",
            thinking_level="HIGH",
            reviewer_login="reviewer1",
            reviewer_prompt="check grammar",
            comment_id="99",
            comment_kind="issue_comment",
            comment_context="",
            allow_fork_prs=False,
            max_diff_chars=120000,
            max_files=60,
            exclude_globs=[],
            repo_rules_file="",
            custom_instructions="",
            review_language="English",
            github_token="gh-secret",
            gemini_api_key="secret-gemini-key",
            http_call=fork_http,
        )
        self.assertEqual(rc, 0)
        self.assertFalse(reviewed)

    def test_builtin_summary_and_bilingual_slop_rules_load_and_stay_in_sync(self):
        rules = rev_mod.load_summary_rules(".github/does-not-exist.md")
        self.assertIn("PR Summary JSON Schema", rules)
        self.assertIn("Anti-Slop", rules)

        docs_slop = (REPO_ROOT / "docs" / "ai-slop-rules.md").read_text(encoding="utf-8")
        builtin_slop = (REPO_ROOT / "actions" / "run-gemini-review" / "ai-slop-rules.md").read_text(encoding="utf-8")
        self.assertEqual(docs_slop, builtin_slop)
        self.assertIn("English AI-Slop & Grammar Rules", docs_slop)
        self.assertIn("Vietnamese AI-Slop & Grammar Rules", docs_slop)

    def test_builtin_slop_rules_load_untruncated_with_current_patterns(self):
        path = REPO_ROOT / "actions" / "run-gemini-review" / "ai-slop-rules.md"
        full = path.read_text(encoding="utf-8").strip()
        # load_slop_rules cuts the file at its max_chars, which would drop the last rules silently.
        self.assertEqual(rev_mod.load_text_file(str(path), max_chars=16000), full)
        for expected in (
            "`P0` Leftover Chat Text and Placeholders",
            "inflated significance",
            "avoiding `is` and `has`",
            "unnamed authority",
            "trailing `-ing` comment",
            "Challenges-then-hope",
            "negative contrasts",
            "correct technical uses",
            "`Warning (punctuation)`",
            "Never propose a changed quotation or title",
            "does not verify that references or DOIs exist",
            "stays in Vietnamese",
            "tương lai đầy hứa hẹn",
        ):
            self.assertIn(expected, full)

    def test_sanitize_redacts_secrets_on_gemini_error(self):
        def failing_http(method: str, url: str, headers: dict[str, str], body: bytes | None):
            return 401, "Invalid key secret-gemini-key and gh-secret"

        with self.assertRaises(SystemExit) as ctx:
            rev_mod.call_gemini_api(
                api_base_url="https://generativelanguage.googleapis.com/v1beta",
                model="gemini-4-hydrogen",
                api_key="secret-gemini-key",
                system_instruction="sys",
                user_prompt="usr",
                thinking_level="HIGH",
                response_schema=None,
                http_call=failing_http,
                secrets_to_redact=["secret-gemini-key", "gh-secret"],
                max_attempts=1,
            )
        self.assertNotIn("secret-gemini-key", str(ctx.exception))
        self.assertNotIn("gh-secret", str(ctx.exception))
        self.assertIn("***", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
