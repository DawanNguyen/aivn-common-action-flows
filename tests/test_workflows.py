import pathlib
import re
import unittest

import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
KEBAB_CASE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class TestWorkflowAndActionYaml(unittest.TestCase):
    def test_all_yaml_files_parse_and_avoid_node20_actions(self):
        yaml_files = [
            *sorted((REPO_ROOT / ".github" / "workflows").glob("*.yml")),
            *sorted((REPO_ROOT / "actions").rglob("action.yml")),
            *sorted((REPO_ROOT / "templates").glob("*.yml")),
        ]
        self.assertGreaterEqual(len(yaml_files), 9)
        for path in yaml_files:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("actions/checkout@v4", text, f"Deprecated Node 20 checkout in {path}")
            self.assertNotIn("actions/upload-artifact@v4", text, f"Deprecated Node 20 upload-artifact in {path}")
            self.assertNotIn("actions/download-artifact@v4", text, f"Deprecated Node 20 download-artifact in {path}")
            data = yaml.safe_load(text)
            self.assertIsInstance(data, dict, f"Invalid YAML object in {path}")
            if isinstance(data.get("jobs"), dict):
                for job_id, job in data["jobs"].items():
                    self.assertRegex(job_id, KEBAB_CASE_RE, f"Job ID '{job_id}' must be kebab-case in {path}")
                    self.assertEqual(
                        job.get("name"),
                        job_id,
                        f"Job '{job_id}' in {path} must have name matching kebab-case action-name format",
                    )
            if path.name == "action.yml":
                for section in ("inputs", "outputs"):
                    for field_name, field_cfg in (data.get(section) or {}).items():
                        desc = str((field_cfg or {}).get("description", ""))
                        self.assertNotIn(
                            "${{",
                            desc,
                            f"Action metadata description for {section}.{field_name} in {path} must not contain expressions",
                        )

    def test_reusable_validate_latex_dag(self):
        wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "validate-latex.yml").read_text(encoding="utf-8"))
        self.assertIn("workflow_call", wf[True])
        self.assertNotIn("target_tex_files", wf[True]["workflow_call"]["inputs"])
        self.assertEqual(wf["permissions"], {"contents": "read"})
        jobs = wf["jobs"]
        self.assertEqual(list(jobs.keys()), ["scan-files", "build-folder", "check-references"])
        self.assertEqual(
            [j["name"] for j in jobs.values()],
            ["scan-files", "build-folder", "check-references"],
        )
        dag = {k: v.get("needs", []) for k, v in jobs.items()}
        self.assertEqual(
            dag,
            {
                "scan-files": [],
                "build-folder": ["scan-files"],
                "check-references": ["build-folder"],
            },
        )
        self.assertIn("GIT_DEFAULT_HASH", jobs["build-folder"].get("env", {}))
        self.assertIn("GIT_DEFAULT_HASH", jobs["check-references"].get("env", {}))
        for job in jobs.values():
            for step in job.get("steps", []):
                if str(step.get("uses", "")).startswith("actions/checkout@"):
                    self.assertNotIn("ref", step.get("with", {}))
        self.assertFalse(
            any(
                step.get("with", {}).get("mode") == "step2"
                for job in jobs.values()
                for step in job.get("steps", [])
            )
        )

        caller = yaml.safe_load((REPO_ROOT / "templates" / "caller-validate-latex.yml").read_text(encoding="utf-8"))
        self.assertNotIn("push", caller[True])
        self.assertEqual(caller[True]["pull_request"]["types"], ["opened", "synchronize", "reopened"])
        self.assertIn("project_name", caller[True]["workflow_dispatch"]["inputs"])
        self.assertNotIn("target_tex_files", caller[True]["workflow_dispatch"]["inputs"])
        self.assertNotIn("target_tex_files", caller["jobs"]["validate-latex"]["with"])
        self.assertIn("workflow_dispatch", caller["jobs"]["validate-latex"]["with"]["build_folder"])
        self.assertIn("validate-latex.yml@v1", caller["jobs"]["validate-latex"]["uses"])

        ci_wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
        self.assertEqual(ci_wf[True]["pull_request"]["types"], ["opened", "synchronize", "reopened"])
        self.assertEqual(ci_wf[True]["push"]["branches"], ["main"])
        self.assertIn("workflow_call", ci_wf[True])
        expected_ci_jobs = [
            "run-unit-tests",
            "scan-files",
            "build-folder",
            "check-references",
        ]
        self.assertEqual(list(ci_wf["jobs"].keys()), expected_ci_jobs)
        self.assertEqual([j["name"] for j in ci_wf["jobs"].values()], expected_ci_jobs)
        self.assertFalse(
            any(
                step.get("with", {}).get("mode") == "step2"
                for job in ci_wf["jobs"].values()
                for step in job.get("steps", [])
            )
        )

        test_samples = yaml.safe_load(
            (REPO_ROOT / ".github" / "workflows" / "test-samples.yml").read_text(encoding="utf-8")
        )
        self.assertEqual(list(test_samples["jobs"].keys()), ["scan-files", "build-folder", "check-references"])
        self.assertFalse(
            any(
                step.get("with", {}).get("mode") == "step2"
                for job in test_samples["jobs"].values()
                for step in job.get("steps", [])
            )
        )

        test_sync = yaml.safe_load(
            (REPO_ROOT / ".github" / "workflows" / "test-sync-overleaf.yml").read_text(encoding="utf-8")
        )
        self.assertEqual(list(test_sync["jobs"].keys()), ["run-ci-jobs", "sync-to-project"])
        self.assertEqual([j["name"] for j in test_sync["jobs"].values()], ["run-ci-jobs", "sync-to-project"])
        self.assertIn("steps", test_sync["jobs"]["run-ci-jobs"])
        self.assertFalse(
            any(step.get("with", {}).get("mode") == "step2" for step in test_sync["jobs"]["run-ci-jobs"]["steps"])
        )
        self.assertEqual(test_sync["jobs"]["sync-to-project"]["needs"], ["run-ci-jobs"])

    def test_reusable_sync_overleaf_dag_and_template(self):
        wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "sync-overleaf.yml").read_text(encoding="utf-8"))
        self.assertIn("workflow_call", wf[True])
        jobs = wf["jobs"]
        self.assertEqual(list(jobs.keys()), ["validate-latex", "sync-to-overleaf"])
        self.assertEqual([j["name"] for j in jobs.values()], ["validate-latex", "sync-to-overleaf"])
        self.assertIn("refs/heads/main", jobs["validate-latex"]["if"])
        self.assertIn("refs/heads/master", jobs["validate-latex"]["if"])
        self.assertIn("steps", jobs["validate-latex"])
        self.assertFalse(
            any(step.get("with", {}).get("mode") == "step2" for step in jobs["validate-latex"]["steps"])
        )
        self.assertEqual(jobs["sync-to-overleaf"]["needs"], ["validate-latex"])
        self.assertIn("refs/heads/main", jobs["sync-to-overleaf"]["if"])
        self.assertIn("refs/heads/master", jobs["sync-to-overleaf"]["if"])

        caller = yaml.safe_load((REPO_ROOT / "templates" / "caller-sync-overleaf.yml").read_text(encoding="utf-8"))
        self.assertEqual(caller["jobs"]["sync-overleaf"]["if"], "github.ref == 'refs/heads/main'")

    def test_reusable_cleanup_merged_branch_and_template(self):
        wf = yaml.safe_load(
            (REPO_ROOT / ".github" / "workflows" / "cleanup-merged-branch.yml").read_text(encoding="utf-8")
        )
        self.assertIn("workflow_call", wf[True])
        self.assertEqual(wf["permissions"], {"contents": "write"})
        jobs = wf["jobs"]
        self.assertEqual(list(jobs.keys()), ["cleanup-merged-branch"])
        self.assertEqual(jobs["cleanup-merged-branch"]["name"], "cleanup-merged-branch")
        self.assertIn("github.event.pull_request.merged == true", jobs["cleanup-merged-branch"]["if"])

        cleanup = yaml.safe_load(
            (REPO_ROOT / ".github" / "workflows" / "auto-cleanup-merged-branch.yml").read_text(encoding="utf-8")
        )
        self.assertEqual(cleanup[True]["pull_request"]["types"], ["closed"])
        self.assertEqual(cleanup[True]["pull_request"]["branches"], ["main"])
        self.assertEqual(cleanup["permissions"], {"contents": "write"})
        self.assertEqual(list(cleanup["jobs"].keys()), ["cleanup-merged-branch"])

        caller = yaml.safe_load(
            (REPO_ROOT / "templates" / "caller-cleanup-merged-branch.yml").read_text(encoding="utf-8")
        )
        self.assertEqual(caller[True]["pull_request"]["types"], ["closed"])
        self.assertEqual(caller[True]["pull_request"]["branches"], ["main"])
        self.assertEqual(caller["permissions"], {"contents": "write"})
        self.assertIn("cleanup-merged-branch.yml@v1", caller["jobs"]["cleanup-merged-branch"]["uses"])

    def test_reusable_publish_pdf_dag_and_template(self):
        wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "publish-pdf.yml").read_text(encoding="utf-8"))
        self.assertIn("workflow_call", wf[True])
        wc_inputs = wf[True]["workflow_call"]["inputs"]
        self.assertEqual(wc_inputs["target_branch"]["default"], "page")
        self.assertEqual(wc_inputs["export_root"]["default"], "build")
        self.assertEqual(wc_inputs["export_layout"]["default"], "mirror")
        self.assertIs(wc_inputs["generate_manifest"]["default"], True)
        self.assertIn("PUBLISH_PDF_TOKEN", wf[True]["workflow_call"]["secrets"])
        self.assertEqual(wf["permissions"], {"contents": "read"})

        jobs = wf["jobs"]
        expected_jobs = ["validate-latex", "publish-pdf"]
        self.assertEqual(list(jobs.keys()), expected_jobs)
        self.assertEqual([j["name"] for j in jobs.values()], expected_jobs)
        dag = {k: v.get("needs", []) for k, v in jobs.items()}
        self.assertEqual(
            dag,
            {
                "validate-latex": [],
                "publish-pdf": ["validate-latex"],
            },
        )
        validate_uses = [str(step.get("uses", "")) for step in jobs["validate-latex"].get("steps", [])]
        self.assertTrue(any("actions/detect-latex-changes@" in u for u in validate_uses))
        self.assertTrue(any("actions/build-latex@" in u for u in validate_uses))
        self.assertTrue(any("actions/check-references@" in u for u in validate_uses))
        self.assertTrue(any(u.startswith("actions/upload-artifact@") for u in validate_uses))
        publish_uses = [str(step.get("uses", "")) for step in jobs["publish-pdf"].get("steps", [])]
        self.assertTrue(any(u.startswith("actions/download-artifact@") for u in publish_uses))
        self.assertTrue(any("actions/publish-pdf@" in u for u in publish_uses))
        self.assertEqual(jobs["publish-pdf"]["permissions"], {"contents": "write"})
        for job in jobs.values():
            for step in job.get("steps", []):
                if str(step.get("uses", "")).startswith("actions/checkout@"):
                    self.assertNotIn("ref", step.get("with", {}))
        self.assertIn("GIT_DEFAULT_HASH", jobs["publish-pdf"].get("env", {}))
        self.assertIn("refs/heads/main", jobs["validate-latex"]["if"])
        self.assertIn("refs/heads/master", jobs["validate-latex"]["if"])
        self.assertIn("refs/heads/main", jobs["publish-pdf"]["if"])
        self.assertIn("refs/heads/master", jobs["publish-pdf"]["if"])
        self.assertFalse(
            any(
                step.get("with", {}).get("mode") == "step2"
                for job in jobs.values()
                for step in job.get("steps", [])
            )
        )

        caller = yaml.safe_load((REPO_ROOT / "templates" / "caller-publish-pdf.yml").read_text(encoding="utf-8"))
        self.assertEqual(caller[True]["push"]["branches"], ["master"])
        self.assertIn("project_name", caller[True]["workflow_dispatch"]["inputs"])
        self.assertIn("dry_run", caller[True]["workflow_dispatch"]["inputs"])
        self.assertEqual(caller["permissions"], {"contents": "write"})
        caller_job = caller["jobs"]["publish-pdf"]
        self.assertIn("publish-pdf.yml@v1", caller_job["uses"])
        self.assertEqual(caller_job["with"]["target_branch"], "page")
        self.assertEqual(caller_job["with"]["export_layout"], "mirror")
        self.assertEqual(caller_job["secrets"], "inherit")

    def test_reusable_publish_epub_dag_and_template(self):
        wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "publish-epub.yml").read_text(encoding="utf-8"))
        self.assertIn("workflow_call", wf[True])
        wc_inputs = wf[True]["workflow_call"]["inputs"]
        self.assertEqual(wc_inputs["target_branch"]["default"], "page")
        self.assertEqual(wc_inputs["export_root"]["default"], "build")
        self.assertEqual(wc_inputs["export_layout"]["default"], "mirror")
        self.assertEqual(wc_inputs["manifest_filename"]["default"], "epub-manifest.json")
        self.assertEqual(wc_inputs["math_mode"]["default"], "mathml")
        self.assertIs(wc_inputs["generate_manifest"]["default"], True)
        self.assertIs(wc_inputs["validate_latex"]["default"], True)
        self.assertIn("PUBLISH_EPUB_TOKEN", wf[True]["workflow_call"]["secrets"])
        self.assertEqual(wf["permissions"], {"contents": "read"})

        jobs = wf["jobs"]
        expected_jobs = ["validate-latex", "publish-epub"]
        self.assertEqual(list(jobs.keys()), expected_jobs)
        self.assertEqual([j["name"] for j in jobs.values()], expected_jobs)
        dag = {k: v.get("needs", []) for k, v in jobs.items()}
        self.assertEqual(
            dag,
            {
                "validate-latex": [],
                "publish-epub": ["validate-latex"],
            },
        )
        validate_uses = [str(step.get("uses", "")) for step in jobs["validate-latex"].get("steps", [])]
        self.assertTrue(any("actions/detect-latex-changes@" in u for u in validate_uses))
        self.assertTrue(any("actions/build-latex@" in u for u in validate_uses))
        self.assertTrue(any("actions/check-references@" in u for u in validate_uses))
        publish_uses = [str(step.get("uses", "")) for step in jobs["publish-epub"].get("steps", [])]
        self.assertTrue(any("actions/build-epub@" in u for u in publish_uses))
        self.assertTrue(any("actions/publish-epub@" in u for u in publish_uses))
        self.assertEqual(jobs["publish-epub"]["permissions"], {"contents": "write"})
        self.assertIn("GIT_DEFAULT_HASH", jobs["publish-epub"].get("env", {}))
        for job in jobs.values():
            for step in job.get("steps", []):
                if str(step.get("uses", "")).startswith("actions/checkout@"):
                    self.assertNotIn("ref", step.get("with", {}))
        self.assertIn("refs/heads/main", jobs["validate-latex"]["if"])
        self.assertIn("refs/heads/master", jobs["validate-latex"]["if"])
        self.assertIn("refs/heads/main", jobs["publish-epub"]["if"])
        self.assertIn("refs/heads/master", jobs["publish-epub"]["if"])
        self.assertFalse(
            any(
                step.get("with", {}).get("mode") == "step2"
                for job in jobs.values()
                for step in job.get("steps", [])
            )
        )

        caller = yaml.safe_load((REPO_ROOT / "templates" / "caller-publish-epub.yml").read_text(encoding="utf-8"))
        self.assertEqual(caller[True]["push"]["branches"], ["master"])
        self.assertIn("project_name", caller[True]["workflow_dispatch"]["inputs"])
        self.assertIn("dry_run", caller[True]["workflow_dispatch"]["inputs"])
        self.assertEqual(caller["permissions"], {"contents": "write"})
        caller_job = caller["jobs"]["publish-epub"]
        self.assertIn("publish-epub.yml@v1", caller_job["uses"])
        self.assertEqual(caller_job["with"]["target_branch"], "page")
        self.assertEqual(caller_job["with"]["export_layout"], "mirror")
        self.assertEqual(caller_job["with"]["manifest_filename"], "epub-manifest.json")
        self.assertEqual(caller_job["secrets"], "inherit")

    def test_reusable_pr_summary_dag_and_template(self):
        wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "pr-summary.yml").read_text(encoding="utf-8"))
        self.assertIn("workflow_call", wf[True])
        wc_inputs = wf[True]["workflow_call"]["inputs"]
        self.assertEqual(wc_inputs["summary_model"]["default"], "gemini-3.5-flash-lite")
        self.assertNotIn("neon_model", wc_inputs)
        self.assertNotIn("hydrogen_model", wc_inputs)
        self.assertNotIn("hydrogen_triggers", wc_inputs)
        self.assertNotIn("canh_sat_triggers", wc_inputs)
        self.assertEqual(wc_inputs["include_globs"]["default"], "*")
        self.assertEqual(wc_inputs["timezone"]["default"], "Asia/Ho_Chi_Minh")
        self.assertIs(wc_inputs["skip_drafts"]["default"], True)
        self.assertIs(wc_inputs["allow_fork_prs"]["default"], False)
        self.assertIn("GEMINI_API_KEY", wf[True]["workflow_call"]["secrets"])
        self.assertEqual(wf["permissions"], {"contents": "read"})

        jobs = wf["jobs"]
        expected_jobs = ["route-review", "ai-review"]
        self.assertEqual(list(jobs.keys()), expected_jobs)
        self.assertEqual([j["name"] for j in jobs.values()], expected_jobs)
        self.assertEqual(jobs["ai-review"]["needs"], ["route-review"])
        self.assertEqual(jobs["ai-review"]["if"], "needs.route-review.outputs.should_run == 'true'")
        self.assertEqual(
            jobs["ai-review"]["permissions"],
            {"contents": "read", "pull-requests": "write", "issues": "write"},
        )
        route_step = jobs["route-review"]["steps"][0]
        self.assertIn("actions/route-pr-review@", str(route_step.get("uses", "")))
        self.assertEqual(route_step["with"]["allowed-modes"], "summary")
        review_uses = [str(step.get("uses", "")) for step in jobs["ai-review"].get("steps", [])]
        self.assertTrue(any("actions/run-gemini-review@" in u for u in review_uses))
        ai_steps = jobs["ai-review"]["steps"]
        checkout_idx = next(i for i, s in enumerate(ai_steps) if str(s.get("uses", "")).startswith("actions/checkout@"))
        self.assertGreater(checkout_idx, 0)
        self.assertIn("GIT_DEFAULT_HASH", str(ai_steps[checkout_idx - 1].get("run", "")))

        dogfood = yaml.safe_load(
            (REPO_ROOT / ".github" / "workflows" / "auto-pr-summary.yml").read_text(encoding="utf-8")
        )
        self.assertNotIn("push", dogfood[True])
        self.assertNotIn("issue_comment", dogfood[True])
        self.assertEqual(dogfood[True]["pull_request"]["types"], ["opened", "synchronize", "ready_for_review", "reopened"])
        self.assertEqual(list(dogfood["jobs"].keys()), ["route-review", "ai-review"])
        for job_name in ("route-review", "ai-review"):
            j_steps = dogfood["jobs"][job_name]["steps"]
            c_idx = next(i for i, s in enumerate(j_steps) if str(s.get("uses", "")).startswith("actions/checkout@"))
            self.assertGreater(c_idx, 0)
            self.assertIn("GIT_DEFAULT_HASH", str(j_steps[c_idx - 1].get("run", "")))

        caller = yaml.safe_load((REPO_ROOT / "templates" / "caller-pr-summary.yml").read_text(encoding="utf-8"))
        self.assertNotIn("push", caller[True])
        self.assertNotIn("issue_comment", caller[True])
        self.assertNotIn("pull_request_review_comment", caller[True])
        self.assertNotIn("pull_request_review", caller[True])
        self.assertEqual(caller[True]["pull_request"]["types"], ["opened", "synchronize", "ready_for_review", "reopened"])
        self.assertEqual(
            caller["permissions"],
            {"contents": "read", "pull-requests": "write", "issues": "write"},
        )
        caller_job = caller["jobs"]["pr-summary"]
        self.assertIn("pr-summary.yml@v1", caller_job["uses"])
        self.assertEqual(caller_job["with"]["summary_model"], "gemini-3.5-flash-lite")
        self.assertEqual(caller_job["with"]["timezone"], "Asia/Ho_Chi_Minh")
        self.assertNotIn("hydrogen_model", caller_job["with"])
        self.assertNotIn("neon_model", caller_job["with"])
        self.assertEqual(caller_job["secrets"], "inherit")

    def test_reusable_canh_sat_chinh_ta_dag_and_template(self):
        wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "canh-sat-chinh-ta.yml").read_text(encoding="utf-8"))
        self.assertIn("workflow_call", wf[True])
        wc_inputs = wf[True]["workflow_call"]["inputs"]
        self.assertEqual(wc_inputs["hydrogen_model"]["default"], "gemini-4-hydrogen")
        self.assertIn("@CanhSatChinhTa", wc_inputs["canh_sat_triggers"]["default"])
        self.assertEqual(wc_inputs["slop_rules_file"]["default"], ".github/ai-slop-rules.md")
        self.assertNotIn("hydrogen_triggers", wc_inputs)
        self.assertNotIn("neon_model", wc_inputs)
        self.assertIn("GEMINI_API_KEY", wf[True]["workflow_call"]["secrets"])
        self.assertEqual(wf["permissions"], {"contents": "read"})

        jobs = wf["jobs"]
        expected_jobs = ["route-review", "ai-review"]
        self.assertEqual(list(jobs.keys()), expected_jobs)
        self.assertEqual([j["name"] for j in jobs.values()], expected_jobs)
        self.assertEqual(jobs["ai-review"]["needs"], ["route-review"])
        self.assertEqual(jobs["ai-review"]["if"], "needs.route-review.outputs.should_run == 'true'")
        self.assertEqual(
            jobs["ai-review"]["permissions"],
            {"contents": "read", "pull-requests": "write", "issues": "write"},
        )
        route_step = jobs["route-review"]["steps"][0]
        self.assertIn("actions/route-pr-review@", str(route_step.get("uses", "")))
        self.assertEqual(route_step["with"]["allowed-modes"], "canh-sat-chinh-ta")
        ai_steps = jobs["ai-review"]["steps"]
        checkout_idx = next(i for i, s in enumerate(ai_steps) if str(s.get("uses", "")).startswith("actions/checkout@"))
        self.assertGreater(checkout_idx, 0)
        self.assertIn("GIT_DEFAULT_HASH", str(ai_steps[checkout_idx - 1].get("run", "")))

        dogfood = yaml.safe_load(
            (REPO_ROOT / ".github" / "workflows" / "auto-canh-sat-chinh-ta.yml").read_text(encoding="utf-8")
        )
        self.assertNotIn("push", dogfood[True])
        self.assertNotIn("pull_request", dogfood[True])
        self.assertEqual(dogfood[True]["issue_comment"]["types"], ["created"])
        self.assertEqual(dogfood[True]["pull_request_review_comment"]["types"], ["created"])
        self.assertEqual(dogfood[True]["pull_request_review"]["types"], ["submitted"])
        self.assertEqual(list(dogfood["jobs"].keys()), ["route-review", "ai-review"])
        for job_name in ("route-review", "ai-review"):
            j_steps = dogfood["jobs"][job_name]["steps"]
            c_idx = next(i for i, s in enumerate(j_steps) if str(s.get("uses", "")).startswith("actions/checkout@"))
            self.assertGreater(c_idx, 0)
            self.assertIn("GIT_DEFAULT_HASH", str(j_steps[c_idx - 1].get("run", "")))

        caller = yaml.safe_load((REPO_ROOT / "templates" / "caller-canh-sat-chinh-ta.yml").read_text(encoding="utf-8"))
        self.assertNotIn("push", caller[True])
        self.assertNotIn("pull_request", caller[True])
        self.assertEqual(caller[True]["issue_comment"]["types"], ["created"])
        self.assertEqual(caller[True]["pull_request_review_comment"]["types"], ["created"])
        self.assertEqual(caller[True]["pull_request_review"]["types"], ["submitted"])
        caller_job = caller["jobs"]["canh-sat-chinh-ta"]
        self.assertIn("canh-sat-chinh-ta.yml@v1", caller_job["uses"])
        self.assertEqual(caller_job["with"]["hydrogen_model"], "gemini-4-hydrogen")
        self.assertIn("@CanhSatChinhTa", caller_job["with"]["canh_sat_triggers"])
        self.assertEqual(caller_job["secrets"], "inherit")


if __name__ == "__main__":
    unittest.main()
