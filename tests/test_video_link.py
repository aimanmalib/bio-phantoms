"""The demo video link: the README header, README.ms.md and the submission text name the same
video URL, the length in the README header is the film length in video/filem.json, and the
upload row of docs/MEASURED.md for that URL names the sha256 of the video/demo.mp4 in the repo."""
import hashlib
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = r"https://youtu\.be/[A-Za-z0-9_-]{11}"
HEAD_LINK = re.compile(r'<a href="(' + URL + r')">▶ Video, ([\d.]+) s</a>')
SECTION = "## Demo video, 2-3min"
UPLOAD_ROW = re.compile(r"^\| [\d-]+ \| unlisted YouTube upload .*?\| (" + URL + r") is (.*)$", re.M)
SHA_PREFIX = re.compile(r"sha256 `([0-9a-f]{8})…`")


def upload_sha(measured: str, url: str):
    """sha256 prefix recorded for the upload of `url`, or None."""
    for m in UPLOAD_ROW.finditer(measured):
        if m.group(1) == url:
            sha = SHA_PREFIX.search(m.group(2))
            return sha.group(1) if sha else None
    return None


def head_link(path: str) -> tuple:
    head = "\n".join((ROOT / path).read_text(encoding="utf-8").splitlines()[:25])
    m = HEAD_LINK.search(head)
    return (m.group(1), float(m.group(2))) if m else (None, None)


def submission_url(md: str) -> str:
    body = md.split(SECTION + "\n", 1)[1].split("\n## ", 1)[0]
    return body.strip()


class VideoLink(unittest.TestCase):
    def test_readme_header_links_the_video_url(self):
        url, _ = head_link("README.md")
        self.assertIsNotNone(url, "README header has no '▶ Video, N s' link to a youtu.be URL")

    def test_same_url_in_readme_ms_and_submission(self):
        url, _ = head_link("README.md")
        self.assertEqual(head_link("README.ms.md")[0], url)
        md = (ROOT / "docs/submission/SUBMISSION.md").read_text(encoding="utf-8")
        self.assertEqual(submission_url(md), url)

    def test_length_is_the_film_length(self):
        film = json.loads((ROOT / "video/filem.json").read_text(encoding="utf-8"))
        for page in ("README.md", "README.ms.md"):
            self.assertEqual(head_link(page)[1], film["tempoh"], page)

    def test_linked_upload_is_the_video_in_the_repo(self):
        url, _ = head_link("README.md")
        measured = (ROOT / "docs/MEASURED.md").read_text(encoding="utf-8")
        recorded = upload_sha(measured, url)
        self.assertIsNotNone(recorded, f"docs/MEASURED.md has no upload row with a sha256 for {url}")
        actual = hashlib.sha256((ROOT / "video/demo.mp4").read_bytes()).hexdigest()
        self.assertEqual(recorded, actual[:8], f"{url} is not the video/demo.mp4 in the repo")

    def test_upload_sha_reads_the_row_of_that_url(self):
        rows = ("| 2026-12-11 | unlisted YouTube upload of a | https://youtu.be/aaaaaaaaaaa is the old cut (sha256 `11111111…`) |\n"
                "| 2026-12-13 | unlisted YouTube upload of b | https://youtu.be/bbbbbbbbbbb is the new cut (sha256 `22222222…`) |\n")
        self.assertEqual(upload_sha(rows, "https://youtu.be/aaaaaaaaaaa"), "11111111")
        self.assertEqual(upload_sha(rows, "https://youtu.be/bbbbbbbbbbb"), "22222222")
        self.assertIsNone(upload_sha(rows, "https://youtu.be/ccccccccccc"))

    def test_rejects_a_placeholder(self):
        md = f"# x\n\n{SECTION}\n\nThe unlisted YouTube link of the demo video.\n\n## Next\n\ny\n"
        self.assertNotRegex(submission_url(md), "^" + URL + "$")

    def test_one_video_link_in_the_readme_head(self):
        """The first 60 lines link the video once: no second link to the file in the repo."""
        for page in ("README.md", "README.ms.md"):
            head = "\n".join((ROOT / page).read_text(encoding="utf-8").splitlines()[:60])
            self.assertEqual(len(re.findall(r'href="https://youtu', head)), 1, page)
            self.assertNotIn('href="video/demo.mp4"', head, page)


if __name__ == "__main__":
    unittest.main()
