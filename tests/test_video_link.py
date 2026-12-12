"""The demo video link: the README header, README.ms.md and the submission text name the same
video URL, and the length in the README header is the film length in video/filem.json."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = r"https://youtu\.be/[A-Za-z0-9_-]{11}"
HEAD_LINK = re.compile(r'<a href="(' + URL + r')">▶ Video, ([\d.]+) s</a>')
SECTION = "## Demo video, 2-3min"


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

    def test_rejects_a_placeholder(self):
        md = f"# x\n\n{SECTION}\n\nThe unlisted YouTube link of the demo video.\n\n## Next\n\ny\n"
        self.assertNotRegex(submission_url(md), "^" + URL + "$")


if __name__ == "__main__":
    unittest.main()
