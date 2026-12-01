import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "publish-pdf" / "publish_pdf.py"


def load_module():
    spec = importlib.util.spec_from_file_location("publish_pdf", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["publish_pdf"] = mod
    spec.loader.exec_module(mod)
    return mod


pp = load_module()


def git(cwd: pathlib.Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=str(cwd),
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=True,
    )
    return res.stdout.strip()


class TestPublishPdf(unittest.TestCase):
    def test_branch_guards(self):
        pp.enforce_branch_guards("main", "main", "page")
        pp.enforce_branch_guards("master", "master", "page")

        with self.assertRaises(SystemExit):
            pp.enforce_branch_guards("feat/demo", "master", "page")

        with self.assertRaises(SystemExit):
            pp.enforce_branch_guards("feat/demo", "", "page")

        with self.assertRaises(SystemExit):
            pp.enforce_branch_guards("feat/demo", "feat/demo", "page")

        with self.assertRaises(SystemExit):
            pp.enforce_branch_guards("main", "master", "page")

        with self.assertRaises(SystemExit):
            pp.enforce_branch_guards("master", "master", "master")

        with self.assertRaises(SystemExit):
            pp.enforce_branch_guards("master", "master", "main")

        with self.assertRaises(SystemExit):
            pp.enforce_branch_guards("master", "master", "")

    def test_sanitize_output_and_pages_url(self):
        redacted = pp.sanitize_output("fatal: https://x-access-token:ghs_secret123@github.com/org/repo.git", ["ghs_secret123"])
        self.assertNotIn("ghs_secret123", redacted)
        self.assertIn("***", redacted)

        self.assertEqual(
            pp.derive_github_pages_base("https://github.com", "DawanNguyen/aivn-qml-cl"),
            "https://DawanNguyen.github.io/aivn-qml-cl",
        )
        self.assertEqual(
            pp.derive_github_pages_base("https://github.com", "DawanNguyen/DawanNguyen.github.io"),
            "https://DawanNguyen.github.io",
        )
        self.assertEqual(
            pp.derive_github_pages_base("https://git.internal.local", "DawanNguyen/aivn-qml-cl"),
            "",
        )

    def test_publish_preserves_existing_site_files_and_merges_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            bare_remote = base / "remote.git"
            bare_remote.mkdir()
            git(bare_remote, "init", "--bare")

            # Seed existing `page` branch with HTML/CSS/JS + an older PDF.
            seed = base / "seed"
            seed.mkdir()
            git(seed, "init")
            git(seed, "config", "user.name", "Test User")
            git(seed, "config", "user.email", "test@example.com")
            git(seed, "checkout", "--orphan", "page")
            (seed / "index.html").write_text("<html><body>QML-CL Research</body></html>\n", encoding="utf-8")
            (seed / "assets").mkdir()
            (seed / "assets" / "style.css").write_text("body { margin: 0; }\n", encoding="utf-8")
            (seed / "assets" / "app.js").write_text("console.log('ready');\n", encoding="utf-8")
            existing_pdf = seed / "build" / "docs" / "notes" / "main.pdf"
            existing_pdf.parent.mkdir(parents=True)
            existing_pdf.write_bytes(b"%PDF-1.4 old-notes")
            git(seed, "add", "-A")
            git(seed, "commit", "-m", "chore: init GitHub Pages site")
            git(seed, "remote", "add", "origin", str(bare_remote))
            git(seed, "push", "origin", "HEAD:refs/heads/page")

            # Stage newly built paper PDF.
            staged_pdfs = base / "downloaded-pdfs"
            new_pdf = staged_pdfs / "build" / "docs" / "paper" / "main.pdf"
            new_pdf.parent.mkdir(parents=True)
            new_pdf.write_bytes(b"%PDF-1.4 new-paper")

            work_dir = base / "work"
            rc = pp.publish_pdfs(
                source_dir=staged_pdfs,
                work_dir=work_dir,
                target_branch="page",
                export_root="build",
                allowed_branch="master",
                current_branch="master",
                source_sha="1234567890abcdef",
                github_token="dummy-token",
                repository="DawanNguyen/aivn-qml-cl",
                generate_manifest=True,
                dry_run=False,
                remote_url_override=str(bare_remote),
            )
            self.assertEqual(rc, 0)

            # Inspect pushed `page` branch cleanly.
            inspect_dir = base / "inspect"
            git(base, "clone", "--branch", "page", str(bare_remote), str(inspect_dir))
            self.assertEqual((inspect_dir / "index.html").read_text(encoding="utf-8"), "<html><body>QML-CL Research</body></html>\n")
            self.assertEqual((inspect_dir / "assets" / "style.css").read_text(encoding="utf-8"), "body { margin: 0; }\n")
            self.assertEqual((inspect_dir / "assets" / "app.js").read_text(encoding="utf-8"), "console.log('ready');\n")
            self.assertEqual((inspect_dir / "build" / "docs" / "notes" / "main.pdf").read_bytes(), b"%PDF-1.4 old-notes")
            self.assertEqual((inspect_dir / "build" / "docs" / "paper" / "main.pdf").read_bytes(), b"%PDF-1.4 new-paper")

            manifest = json.loads((inspect_dir / "build" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["export_root"], "build")
            self.assertEqual(manifest["target_branch"], "page")
            self.assertEqual(manifest["source_branch"], "master")
            self.assertEqual(manifest["count"], 2)
            self.assertEqual(
                [item["path"] for item in manifest["files"]],
                ["build/docs/notes/main.pdf", "build/docs/paper/main.pdf"],
            )

            commit_count_after_first = int(git(inspect_dir, "rev-list", "--count", "HEAD"))
            self.assertEqual(commit_count_after_first, 2)

            # Re-publishing identical PDF bytes with a newer SHA should be an idempotent no-op.
            rc2 = pp.publish_pdfs(
                source_dir=staged_pdfs,
                work_dir=work_dir,
                target_branch="page",
                export_root="build",
                allowed_branch="master",
                current_branch="master",
                source_sha="fedcba0987654321",
                github_token="dummy-token",
                repository="DawanNguyen/aivn-qml-cl",
                generate_manifest=True,
                dry_run=False,
                remote_url_override=str(bare_remote),
            )
            self.assertEqual(rc2, 0)
            git(inspect_dir, "pull", "--ff-only", "origin", "page")
            commit_count_after_second = int(git(inspect_dir, "rev-list", "--count", "HEAD"))
            self.assertEqual(commit_count_after_second, 2)

    def test_publish_creates_orphan_target_branch_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            bare_remote = base / "empty.git"
            bare_remote.mkdir()
            git(bare_remote, "init", "--bare")

            staged_pdfs = base / "downloaded-pdfs"
            pdf = staged_pdfs / "build" / "docs" / "paper" / "main.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-1.4 orphan-init")

            rc = pp.publish_pdfs(
                source_dir=staged_pdfs,
                work_dir=base / "work",
                target_branch="page",
                export_root="build",
                allowed_branch="master",
                current_branch="master",
                source_sha="abcdef0123456789",
                github_token="dummy-token",
                repository="DawanNguyen/aivn-qml-cl",
                generate_manifest=True,
                dry_run=False,
                remote_url_override=str(bare_remote),
            )
            self.assertEqual(rc, 0)

            inspect_dir = base / "inspect"
            git(base, "clone", "--branch", "page", str(bare_remote), str(inspect_dir))
            self.assertEqual((inspect_dir / "build" / "docs" / "paper" / "main.pdf").read_bytes(), b"%PDF-1.4 orphan-init")
            manifest = json.loads((inspect_dir / "build" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["count"], 1)

    def test_publish_dry_run_stages_locally_without_push(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            staged_pdfs = base / "downloaded-pdfs"
            pdf = staged_pdfs / "build" / "docs" / "paper" / "main.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-1.4 dry-run")

            work_dir = base / "work"
            rc = pp.publish_pdfs(
                source_dir=staged_pdfs,
                work_dir=work_dir,
                target_branch="page",
                export_root="build",
                allowed_branch="master",
                current_branch="master",
                source_sha="1122334455667788",
                github_token="",
                repository="DawanNguyen/aivn-qml-cl",
                generate_manifest=True,
                dry_run=True,
            )
            self.assertEqual(rc, 0)
            self.assertTrue((work_dir / "build" / "docs" / "paper" / "main.pdf").is_file())
            manifest = json.loads((work_dir / "build" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["count"], 1)
            self.assertFalse((work_dir / ".git").exists())

    def test_publish_to_sha256_bare_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            bare_remote = base / "remote-sha256.git"
            bare_remote.mkdir()
            git(bare_remote, "init", "--bare", "--object-format=sha256")

            staged_pdfs = base / "downloaded-pdfs"
            pdf = staged_pdfs / "build" / "docs" / "QML-Basic" / "main.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-1.4 sha256-repo")

            sha256_commit = "a" * 64
            self.assertEqual(pp.detect_object_format(sha256_commit), "sha256")

            rc = pp.publish_pdfs(
                source_dir=staged_pdfs,
                work_dir=base / "work",
                target_branch="page",
                export_root="build",
                allowed_branch="master",
                current_branch="master",
                source_sha=sha256_commit,
                github_token="dummy-token",
                repository="DawanNguyen/aivn-qml-cl",
                generate_manifest=True,
                dry_run=False,
                remote_url_override=str(bare_remote),
            )
            self.assertEqual(rc, 0)

            inspect_dir = base / "inspect"
            git(base, "clone", "--branch", "page", str(bare_remote), str(inspect_dir))
            self.assertEqual(
                (inspect_dir / "build" / "docs" / "QML-Basic" / "main.pdf").read_bytes(),
                b"%PDF-1.4 sha256-repo",
            )
            manifest = json.loads((inspect_dir / "build" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["count"], 1)


if __name__ == "__main__":
    unittest.main()
