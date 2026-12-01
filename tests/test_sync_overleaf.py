import importlib.util
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "sync-overleaf" / "sync_overleaf.py"


def load_module():
    spec = importlib.util.spec_from_file_location("sync_overleaf", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["sync_overleaf"] = mod
    spec.loader.exec_module(mod)
    return mod


sync_mod = load_module()


class TestSyncOverleaf(unittest.TestCase):
    def test_enforce_allowed_branch(self):
        sync_mod.enforce_allowed_branch("main", "main")
        sync_mod.enforce_allowed_branch("master", "master")
        with self.assertRaises(SystemExit) as ctx:
            sync_mod.enforce_allowed_branch("feat/dev-branch", "main")
        self.assertIn("only allowed from branch 'main'", str(ctx.exception))
        with self.assertRaises(SystemExit):
            sync_mod.enforce_allowed_branch("feat/dev-branch", "feat/dev-branch")
        with self.assertRaises(SystemExit):
            sync_mod.enforce_allowed_branch("main", "")
        with self.assertRaises(SystemExit):
            sync_mod.enforce_allowed_branch("main", "master")

    def test_stage_overleaf_bundle_and_exclusions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "topics" / "cl" / "latex"
            (src / "Figures").mkdir(parents=True)
            (src / ".agents").mkdir(parents=True)
            (src / "main.tex").write_text("\\documentclass{aivn_2026}\n\\begin{document}Hi\\end{document}\n", encoding="utf-8")
            (src / "references.bib").write_text("@article{a,title={A}}\n", encoding="utf-8")
            (src / "Figures" / "fig1.pdf").write_bytes(b"%PDF")
            (src / ".latexmkrc").write_text("die 'repo-only';\n", encoding="utf-8")
            (src / "main.aux").write_text("aux", encoding="utf-8")
            (src / "_ci_standalone_wrapper.tex").write_text("tmp", encoding="utf-8")
            (src / ".agents" / "secret.md").write_text("local", encoding="utf-8")

            shared = root / "shared" / "latex" / "logos"
            shared.mkdir(parents=True)
            (root / "shared" / "latex" / "aivn_2026.cls").write_text("% cls\n", encoding="utf-8")
            (shared / "logo.pdf").write_bytes(b"%PDF")

            dest = root / "staged"
            dest.mkdir()
            copied = sync_mod.stage_overleaf_bundle(root, "topics/cl/latex", "shared/latex", dest)

            self.assertIn("main.tex", copied)
            self.assertIn("references.bib", copied)
            self.assertIn("Figures/fig1.pdf", copied)
            self.assertIn("shared/latex/aivn_2026.cls", copied)
            self.assertIn("shared/latex/logos/logo.pdf", copied)
            self.assertIn("latexmkrc", copied)
            self.assertNotIn(".latexmkrc", copied)
            self.assertNotIn("main.aux", copied)
            self.assertNotIn("_ci_standalone_wrapper.tex", copied)
            self.assertFalse(any(".agents" in p for p in copied))

    def test_sanitize_output_redacts_secrets(self):
        msg = "fatal: repository 'https://git:tok_secret_123@git.overleaf.com/proj_id_999' not found"
        clean = sync_mod.sanitize_output(msg, ["tok_secret_123", "proj_id_999"])
        self.assertNotIn("tok_secret_123", clean)
        self.assertNotIn("proj_id_999", clean)
        self.assertIn("https://git:***@git.overleaf.com/***", clean)

    def test_sync_to_overleaf_end_to_end_with_local_bare_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bare = root / "overleaf-remote.git"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)

            src = root / "topics" / "cl" / "latex"
            src.mkdir(parents=True)
            (src / "main.tex").write_text("\\documentclass{article}\n\\begin{document}V1\\end{document}\n", encoding="utf-8")
            (src / "old.tex").write_text("old", encoding="utf-8")

            rc_dry = sync_mod.sync_to_overleaf(
                repo_root=root,
                project_name="continual-learning",
                source_folder="topics/cl/latex",
                shared_latex_dir="",
                allowed_branch="main",
                current_branch="main",
                source_sha="11111111aaaa",
                overleaf_git_token="",
                overleaf_project_id="",
                work_dir=root / "work-dry",
                dry_run=True,
            )
            self.assertEqual(rc_dry, 0)

            rc1 = sync_mod.sync_to_overleaf(
                repo_root=root,
                project_name="continual-learning",
                source_folder="topics/cl/latex",
                shared_latex_dir="",
                allowed_branch="main",
                current_branch="main",
                source_sha="11111111aaaa",
                overleaf_git_token="tok",
                overleaf_project_id="pid",
                work_dir=root / "work1",
                remote_url_override=str(bare),
            )
            self.assertEqual(rc1, 0)

            rc2 = sync_mod.sync_to_overleaf(
                repo_root=root,
                project_name="continual-learning",
                source_folder="topics/cl/latex",
                shared_latex_dir="",
                allowed_branch="main",
                current_branch="main",
                source_sha="11111111aaaa",
                overleaf_git_token="tok",
                overleaf_project_id="pid",
                work_dir=root / "work2",
                remote_url_override=str(bare),
            )
            self.assertEqual(rc2, 0)

            (src / "old.tex").unlink()
            (src / "main.tex").write_text("\\documentclass{article}\n\\begin{document}V2\\end{document}\n", encoding="utf-8")
            rc3 = sync_mod.sync_to_overleaf(
                repo_root=root,
                project_name="continual-learning",
                source_folder="topics/cl/latex",
                shared_latex_dir="",
                allowed_branch="main",
                current_branch="main",
                source_sha="22222222bbbb",
                overleaf_git_token="tok",
                overleaf_project_id="pid",
                work_dir=root / "work3",
                remote_url_override=str(bare),
            )
            self.assertEqual(rc3, 0)

            ls = subprocess.run(
                ["git", "--git-dir", str(bare), "ls-tree", "-r", "--name-only", "master"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.splitlines()
            self.assertEqual(ls, ["main.tex"])


if __name__ == "__main__":
    unittest.main()
