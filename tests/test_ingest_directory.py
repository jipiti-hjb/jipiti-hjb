import tempfile
import unittest
from pathlib import Path

import httpx

from scripts.ingest_directory import ingest_directory


class StartupIngestionTests(unittest.TestCase):
    def test_new_xml_is_ingested_and_existing_case_is_skipped(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "CASE-001.xml").write_text("<PatientDocuments />")
            (root / "CASE-002.xml").write_text("<PatientDocuments />")
            requests = []

            def handler(request):
                requests.append((request.method, request.url.path))
                if request.method == "GET":
                    return httpx.Response(
                        404 if "CASE-001" in request.url.path else 200, json={"case_id": "CASE-002"}
                    )
                if request.url.path.endswith("/assess"):
                    self.assertEqual(request.content, b"<PatientDocuments />")
                    self.assertEqual(request.headers["X-Case-ID"], "CASE-001")
                    return httpx.Response(200, json={"case_id": "CASE-001", "status": "preliminary"})
                raise AssertionError(request.url.path)

            with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api") as client:
                summary = ingest_directory(root, client=client)

            self.assertEqual(summary.failed, 0)
            self.assertEqual(summary.ingested, 1)
            self.assertEqual(summary.skipped, 1)
            self.assertEqual(sum(method == "POST" for method, _ in requests), 1)

    def test_malformed_record_fails_visibly_and_continues(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "BAD-001.xml").write_text("broken")
            (root / "GOOD-002.xml").write_text("<PatientDocuments />")

            def handler(request):
                if request.method == "GET":
                    return httpx.Response(404, json={})
                if request.content == b"broken":
                    return httpx.Response(422, json={"detail": "invalid XML"})
                return httpx.Response(200, json={"case_id": "GOOD-002", "status": "preliminary"})

            with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api") as client:
                summary = ingest_directory(root, client=client, retries=1)

            self.assertEqual(summary.failed, 1)
            self.assertEqual(summary.ingested, 1)
            self.assertEqual(len(summary.errors), 1)


if __name__ == "__main__":
    unittest.main()
