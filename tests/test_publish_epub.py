import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "actions" / "publish-epub" / "publish_epub.py"


def load_module():
    spec = importlib.util.spec_from_file_location("publish_epub", str(SCRIPT_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["publish_epub"] = mod
    spec.loader.exec_module(mod)
    return mod


pe = load_module()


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


def write_sample_epub(path: pathlib.Path, title: str, author: str, lang: str = "vi") -> None:
    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="EPUB/content.opf" media-type="application/oebps-package+xml"/></rootfiles>'
        "</container>"
    )
    content_opf = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{title}</dc:title>"
        f"<dc:creator>{author}</dc:creator>"
        f"<dc:language>{lang}</dc:language>"
        "</metadata>"
        '<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest>'
        '<spine><itemref idref="c1"/></spine>'
        "</package>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("EPUB/content.opf", content_opf)
        zf.writestr("EPUB/c1.xhtml", "<html xmlns='http://www.w3.org/1999/xhtml'><body><h1>Hi</h1></body></html>")


class TestPublishEpub(unittest.TestCase):
    def test_branch_guards_and_manifest_filename_validation(self):
        pe.enforce_branch_guards("main", "main", "page")
        pe.enforce_branch_guards("master", "master", "page")

        with self.assertRaises(SystemExit):
            pe.enforce_branch_guards("feat/demo", "master", "page")
        with self.assertRaises(SystemExit):
            pe.enforce_branch_guards("master", "master", "master")
        with self.assertRaises(SystemExit):
            pe.enforce_branch_guards("master", "master", "main")

        self.assertEqual(pe.sanitize_manifest_filename("epub-manifest.json"), "epub-manifest.json")
        with self.assertRaises(ValueError):
            pe.sanitize_manifest_filename("../bad.json")
        with self.assertRaises(ValueError):
            pe.sanitize_manifest_filename("manifest.txt")

    def test_publish_preserves_site_pdfs_and_pdf_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            bare_remote = base / "remote.git"
            bare_remote.mkdir()
            git(bare_remote, "init", "--bare")

            # Seed existing `page` branch with HTML/CSS/JS + existing PDF + PDF manifest.json.
            seed = base / "seed"
            seed.mkdir()
            git(seed, "init")
            git(seed, "config", "user.name", "Test User")
            git(seed, "config", "user.email", "test@example.com")
            git(seed, "checkout", "--orphan", "page")
            (seed / "index.html").write_text("<html><body>QML-CL Library</body></html>\n", encoding="utf-8")
            pdf_file = seed / "build" / "docs" / "QML-Basic" / "main.pdf"
            pdf_file.parent.mkdir(parents=True)
            pdf_file.write_bytes(b"%PDF-1.4 existing-pdf")
            pdf_manifest = {"count": 1, "files": [{"path": "build/docs/QML-Basic/main.pdf"}]}
            (seed / "build" / "manifest.json").write_text(json.dumps(pdf_manifest), encoding="utf-8")
            git(seed, "add", "-A")
            git(seed, "commit", "-m", "chore: seed page branch")
            git(seed, "remote", "add", "origin", str(bare_remote))
            git(seed, "push", "origin", "HEAD:refs/heads/page")

            staged_epubs = base / "downloaded-epubs"
            write_sample_epub(
                staged_epubs / "build" / "docs" / "QML-Basic" / "main.epub",
                title="Introduction to QML",
                author="Phat-Dat To",
                lang="vi",
            )

            work_dir = base / "work"
            rc = pe.publish_epubs(
                source_dir=staged_epubs,
                work_dir=work_dir,
                target_branch="page",
                export_root="build",
                allowed_branch="master",
                current_branch="master",
                source_sha="1234567890abcdef",
                github_token="dummy-token",
                repository="DawanNguyen/aivn-qml-cl",
                generate_manifest=True,
                manifest_filename="epub-manifest.json",
                dry_run=False,
                remote_url_override=str(bare_remote),
            )
            self.assertEqual(rc, 0)

            inspect_dir = base / "inspect"
            git(base, "clone", "--branch", "page", str(bare_remote), str(inspect_dir))
            # Existing site files, PDF, and PDF manifest must remain untouched.
            self.assertEqual((inspect_dir / "index.html").read_text(encoding="utf-8"), "<html><body>QML-CL Library</body></html>\n")
            self.assertEqual((inspect_dir / "build" / "docs" / "QML-Basic" / "main.pdf").read_bytes(), b"%PDF-1.4 existing-pdf")
            self.assertEqual(json.loads((inspect_dir / "build" / "manifest.json").read_text(encoding="utf-8")), pdf_manifest)

            # New EPUB + epub-manifest.json with extracted OPF metadata must exist.
            self.assertTrue((inspect_dir / "build" / "docs" / "QML-Basic" / "main.epub").is_file())
            epub_manifest = json.loads((inspect_dir / "build" / "epub-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(epub_manifest["format"], "epub")
            self.assertEqual(epub_manifest["count"], 1)
            entry = epub_manifest["files"][0]
            self.assertEqual(entry["path"], "build/docs/QML-Basic/main.epub")
            self.assertEqual(entry["title"], "Introduction to QML")
            self.assertEqual(entry["authors"], "Phat-Dat To")
            self.assertEqual(entry["lang"], "vi")
            self.assertEqual(entry["chapter_count"], 1)

            # Idempotent re-publish with identical EPUB bytes should not add a new commit.
            commits_before = int(git(inspect_dir, "rev-list", "--count", "HEAD"))
            rc2 = pe.publish_epubs(
                source_dir=staged_epubs,
                work_dir=work_dir,
                target_branch="page",
                export_root="build",
                allowed_branch="master",
                current_branch="master",
                source_sha="fedcba0987654321",
                github_token="dummy-token",
                repository="DawanNguyen/aivn-qml-cl",
                generate_manifest=True,
                manifest_filename="epub-manifest.json",
                dry_run=False,
                remote_url_override=str(bare_remote),
            )
            self.assertEqual(rc2, 0)
            git(inspect_dir, "pull", "--ff-only", "origin", "page")
            self.assertEqual(int(git(inspect_dir, "rev-list", "--count", "HEAD")), commits_before)

    def test_publish_dry_run_and_sha256_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            staged = base / "epubs"
            write_sample_epub(staged / "build" / "docs" / "QML-Medical" / "main.epub", "QML Medical", "Hải Đăng", "vi")

            # Dry run
            dry_work = base / "dry-work"
            rc_dry = pe.publish_epubs(
                source_dir=staged,
                work_dir=dry_work,
                target_branch="page",
                export_root="build",
                allowed_branch="master",
                current_branch="master",
                source_sha="1122334455667788",
                github_token="",
                repository="DawanNguyen/aivn-qml-cl",
                dry_run=True,
            )
            self.assertEqual(rc_dry, 0)
            self.assertTrue((dry_work / "build" / "epub-manifest.json").is_file())
            self.assertFalse((dry_work / ".git").exists())

            # SHA-256 remote
            bare_sha256 = base / "remote-sha256.git"
            bare_sha256.mkdir()
            git(bare_sha256, "init", "--bare", "--object-format=sha256")
            rc_256 = pe.publish_epubs(
                source_dir=staged,
                work_dir=base / "sha256-work",
                target_branch="page",
                export_root="build",
                allowed_branch="master",
                current_branch="master",
                source_sha="b" * 64,
                github_token="dummy-token",
                repository="DawanNguyen/aivn-qml-cl",
                dry_run=False,
                remote_url_override=str(bare_sha256),
            )
            self.assertEqual(rc_256, 0)
            inspect = base / "inspect-256"
            git(base, "clone", "--branch", "page", str(bare_sha256), str(inspect))
            self.assertTrue((inspect / "build" / "docs" / "QML-Medical" / "main.epub").is_file())
            manifest = json.loads((inspect / "build" / "epub-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["count"], 1)


if __name__ == "__main__":
    unittest.main()
