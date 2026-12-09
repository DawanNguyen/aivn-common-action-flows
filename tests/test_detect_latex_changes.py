import importlib.util
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "detect-latex-changes" / "detect_latex_changes.py"


def load_module():
    spec = importlib.util.spec_from_file_location("detect_latex_changes", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["detect_latex_changes"] = mod
    spec.loader.exec_module(mod)
    return mod


detect = load_module()


class TestDetectLatexChanges(unittest.TestCase):
    def test_run_git_trusts_resolved_worktree_and_preserves_cwd(self):
        cwd = pathlib.Path("checkout path") / ".." / "caller checkout"

        with patch.object(detect.subprocess, "run") as run:
            result = detect.run_git(["rev-parse", "HEAD"], cwd=cwd, check=False)

        run.assert_called_once_with(
            ["git", "-c", f"safe.directory={cwd.resolve()}", "-c", "core.quotepath=false", "rev-parse", "HEAD"],
            cwd=str(cwd),
            text=True,
            encoding="utf-8",
            errors="strict",
            capture_output=True,
            check=False,
        )
        self.assertIs(result, run.return_value)

    def test_forbidden_ai_paths(self):
        files = [
            ".agents/skills/foo/SKILL.md",
            ".claude/settings.json",
            "topics/demo/.cursor/rules.md",
            ".gemini/config.json",
            ".aider.chat.history.md",
            "AGENTS.md",
            ".github/workflows/build-latex.yml",
            ".vscode/settings.json",
        ]
        self.assertEqual(
            detect.find_forbidden_ai_paths(files),
            [
                ".agents/skills/foo/SKILL.md",
                ".aider.chat.history.md",
                ".claude/settings.json",
                ".gemini/config.json",
                "topics/demo/.cursor/rules.md",
            ],
        )

    def test_evaluate_changes_strict_immediate_folder_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "topics" / "cl" / "latex"
            fig_dir = latex_dir / "Figures"
            nb_dir = root / "topics" / "cl" / "notebooks"
            fig_dir.mkdir(parents=True)
            nb_dir.mkdir(parents=True)

            (latex_dir / "main.tex").write_text("\\documentclass{article}\n\\begin{document}Hi\\end{document}\n", encoding="utf-8")
            (latex_dir / "[P1-01] Dẫn nhập.tex").write_text("\\section{Intro}\n", encoding="utf-8")
            (latex_dir / "references.bib").write_text("@article{a,title={A}}\n", encoding="utf-8")
            (fig_dir / "plot.png").write_bytes(b"png")
            (nb_dir / "demo.ipynb").write_text("{}", encoding="utf-8")

            # Notebook or subfolder without direct .tex -> no build
            tex, folders, _ = detect.evaluate_changes(
                root, ["topics/cl/notebooks/demo.ipynb", "topics/cl/latex/Figures/plot.png"]
            )
            self.assertEqual(tex, [])
            self.assertEqual(folders, [])

            # Non-.tex directly inside .tex folder -> Step 3 only
            tex, folders, _ = detect.evaluate_changes(root, ["topics/cl/latex/references.bib"])
            self.assertEqual(tex, [])
            self.assertEqual(folders, ["topics/cl/latex"])

            # Direct Vietnamese .tex file -> Step 2 + Step 3
            ch = "topics/cl/latex/[P1-01] Dẫn nhập.tex"
            tex, folders, _ = detect.evaluate_changes(root, [ch])
            self.assertEqual(tex, [ch])
            self.assertEqual(folders, ["topics/cl/latex"])

    def test_manual_folder_requires_main_tex(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            good = root / "topics" / "cl" / "latex"
            no_main = root / "topics" / "cl" / "figures"
            good.mkdir(parents=True)
            no_main.mkdir(parents=True)

            (good / "main-part2.tex").write_text("\\documentclass{article}\n\\begin{document}x\\end{document}\n", encoding="utf-8")
            (no_main / "fig.tex").write_text("\\documentclass{standalone}\n\\begin{document}x\\end{document}\n", encoding="utf-8")

            tex, folders, reasons = detect.parse_manual_inputs(root, "topics/cl/latex", "")
            self.assertEqual(tex, [])
            self.assertEqual(folders, ["topics/cl/latex"])
            self.assertTrue(any("main-part2.tex" in r for r in reasons))

            with self.assertRaises(SystemExit):
                detect.parse_manual_inputs(root, "topics/cl/figures", "")

    def test_is_zero_sha_supports_sha1_and_sha256(self):
        self.assertTrue(detect.is_zero_sha("0" * 40))
        self.assertTrue(detect.is_zero_sha("0" * 64))
        self.assertFalse(detect.is_zero_sha("a" * 40))
        self.assertFalse(detect.is_zero_sha("a" * 64))
        self.assertFalse(detect.is_zero_sha(""))


if __name__ == "__main__":
    unittest.main()
