import base64
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from pypdf import PdfWriter
from bank_analysis import (
    BankError, BoundedBuffer, FIELDS, MAX_BYTES, MAX_PAGES, analyze, from_bytes,
    from_text, format_report, make_payload, parse_response, split_report
)


def pdf_bytes(pages=1, encrypted=False):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    if encrypted:
        writer.encrypt("test")
    memory = io.BytesIO()
    writer.write(memory)
    return memory.getvalue()


def result():
    return {
        "status": "ok",
        "fields": {name: {"status": "missing", "value": "", "evidence": "", "pages": []}
                   for name in FIELDS}
    }


def response_for(data):
    return {"status": "completed", "output": [{"type": "message", "content": [
        {"type": "output_text", "text": json.dumps(data)}
    ]}]}


class BankTests(unittest.TestCase):
    def test_pdf_roundtrip(self):
        pdf = pdf_bytes()
        source = from_bytes(pdf)
        self.assertEqual(source.page_count, 1)
        self.assertEqual(base64.b64decode(source.part["file_data"].split(",", 1)[1]), pdf)

    def test_uploaded_sample(self):
        sample = os.getenv("BANK_TEST_PDF")
        if not sample:
            self.skipTest("BANK_TEST_PDF not provided")
        source = from_bytes(Path(sample).read_bytes())
        self.assertEqual(source.page_count, 14)
        self.assertEqual(source.part["type"], "input_file")

    def test_too_many_pages(self):
        with self.assertRaisesRegex(BankError, "pages"):
            from_bytes(pdf_bytes(MAX_PAGES + 1))

    def test_encrypted(self):
        with self.assertRaisesRegex(BankError, "encrypted"):
            from_bytes(pdf_bytes(encrypted=True))

    def test_formats(self):
        for data, mime in [(b"\xff\xd8\xffsample", "image/jpeg"),
                           (b"\x89PNG\r\n\x1a\nsample", "image/png"),
                           (b"RIFF1234WEBPsample", "image/webp")]:
            self.assertTrue(from_bytes(data).part["image_url"].startswith("data:" + mime))
        with self.assertRaisesRegex(BankError, "format"):
            from_bytes(b"not a document")
        with self.assertRaisesRegex(BankError, "unreadable"):
            from_bytes(b"%PDF-broken")

    def test_size(self):
        with self.assertRaisesRegex(BankError, "size"):
            from_bytes(b"x" * (MAX_BYTES + 1))
        with BoundedBuffer() as buffer:
            buffer.write(b"x" * MAX_BYTES)
            with self.assertRaisesRegex(BankError, "size"):
                buffer.write(b"x")

    def test_plain_text(self):
        source = from_text("Yillik foiz 25%")
        self.assertEqual(source.part["text"], "Yillik foiz 25%")
        self.assertIsNone(source.page_count)

    def test_privacy_and_schema(self):
        payload = make_payload(from_text("test"), "uz", "test-model")
        self.assertFalse(payload["store"])
        self.assertEqual(payload["model"], "test-model")
        self.assertNotIn("tools", payload)
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertEqual(set(payload["text"]["format"]["schema"]["properties"]["fields"]["required"]), set(FIELDS))

    def test_numbering_and_evidence(self):
        data = result()
        data["fields"]["interest"] = {"status": "found", "value": "25%", "evidence": "25% yillik", "pages": [1]}
        data["fields"]["term"] = {"status": "found", "value": "99 months", "evidence": "bad page", "pages": [999]}
        data["fields"]["overpayment"] = {"status": "found", "value": "12345", "evidence": "", "pages": []}
        report = format_report(data, "uz", from_bytes(pdf_bytes()))
        self.assertIn("25%", report)
        self.assertIn("1 bet", report)
        self.assertNotIn("99 months", report)
        self.assertNotIn("12345", report)
        for n in range(1, 14):
            self.assertIn(f"\n{n}. ", report)
        self.assertIn("Hujjatda ko‘rsatilmagan", report)

    def test_locales(self):
        for lang in ("uz", "kaa", "ru"):
            self.assertIn("13. ", format_report(result(), lang, from_text("text")))

    def test_response_parse_and_errors(self):
        self.assertEqual(parse_response(response_for(result())), result())
        with self.assertRaises(BankError):
            parse_response({"status": "incomplete", "output": []})
        with self.assertRaises(BankError):
            parse_response({"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal"}]}]})

    def test_nonbank(self):
        data = result()
        data["status"] = "not_bank"
        self.assertIn("o‘xshamaydi", format_report(data, "uz", from_text("hello")))

    def test_split(self):
        report = "\n".join(f"{i}. " + "test " * 180 for i in range(20))
        parts = split_report(report)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 3400 for p in parts))


class FakeResponse:
    status = 200
    async def __aenter__(self):
        return self
    async def __aexit__(self, *args):
        pass
    async def json(self):
        return response_for(result())


class FakeSession:
    def __init__(self, *args, **kwargs):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, *args):
        pass
    def post(self, *args, **kwargs):
        assert not kwargs["allow_redirects"]
        assert kwargs["headers"]["Authorization"] == "Bearer fake"
        return FakeResponse()


class AsyncBankTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_key(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with self.assertRaisesRegex(BankError, "not_configured"):
                await analyze(from_text("test"), "uz")

    async def test_mock_api(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fake"}), patch("bank_analysis.aiohttp.ClientSession", FakeSession):
            answer = await analyze(from_bytes(pdf_bytes()), "uz")
        self.assertIn("13. AI xulosasi", answer)


if __name__ == "__main__":
    unittest.main()
