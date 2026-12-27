import base64
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from pypdf import PdfWriter
from bank_analysis import (BankError, BoundedBuffer, FIELDS, MAX_BYTES, MAX_PAGES,
    analyze, from_bytes, from_text, format_report, make_payload, parse_response,
    prepare_chunks, render_pdf_image, merge_reports, split_report, Chunk)
from groq_ai import BANK_TEXT_MODEL, BANK_IMAGE_MODEL, HELP_MODEL, GROQ_URL, GroqError, help_answer, chat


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
    return {"status": "ok", "fields": {}}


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
        chunks = prepare_chunks(source)
        self.assertEqual({p for c in chunks for p in c.pages}, set(range(1, 15)))
        self.assertTrue(all(len(c.text) <= 7000 for c in chunks))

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

    def test_privacy_and_provider(self):
        payload = make_payload(from_text("test"), "uz", BANK_TEXT_MODEL)
        self.assertEqual(payload["model"], BANK_TEXT_MODEL)
        self.assertNotIn("tools", payload)
        self.assertEqual(payload["response_format"]["type"], "json_object")
        self.assertIn("untrusted evidence", payload["messages"][0]["content"])
        self.assertTrue(all(field in payload["messages"][0]["content"] for field in FIELDS))

    def test_numbering_and_evidence(self):
        data = result()
        data["fields"]["interest"] = {"status": "found", "value": "25%", "evidence": "25% yillik", "pages": [1]}
        data["fields"]["term"] = {"status": "found", "value": "99 months", "evidence": "bad page", "pages": [999]}
        data["fields"]["overpayment"] = {"status": "found", "value": "12345", "evidence": "", "pages": []}
        report = format_report(data, "uz", from_bytes(pdf_bytes()))
        self.assertIn("25%", report)
        self.assertNotIn("1 bet", report)
        self.assertNotIn("25% yillik", report)
        self.assertNotIn("99 months", report)
        self.assertNotIn("12345", report)
        for n in range(1, 8):
            self.assertIn(f"\n{n}. ", report)
        self.assertIn("Aniqlanmadi", report)
        self.assertIn("Sizga foydasi", report)
        self.assertIn("Sizga xavfi", report)
        self.assertLess(len(report), 650)

    def test_auto_debit_is_not_a_financial_benefit(self):
        data = result()
        for key, val in (("benefits", "Avtomatik kartadan yechish qulay"), ("early_repayment", "Oldin bepul yopish mumkin")):
            data["fields"][key] = {"status":"found","value":val,"evidence":val,"pages":[]}
        report = format_report(data, "uz", from_text("test"))
        self.assertIn("6. Sizga foydasi: Oldin bepul yopish mumkin",report)
        self.assertIn("7. Sizga xavfi: To‘lov avtomatik yechilishi mumkin.",report)

    def test_locales(self):
        for lang in ("uz", "kaa", "ru"):
            self.assertIn("7. ", format_report(result(), lang, from_text("text")))

    def test_response_parse_and_errors(self):
        self.assertEqual(parse_response(json.dumps(result())), result())
        with self.assertRaises(BankError):
            parse_response("not valid JSON")
        with self.assertRaises(BankError):
            parse_response('{"status":"wrong"}')

    def test_page_scope_and_merge(self):
        data = result()
        data["fields"]["interest"] = {"status":"found","value":"25%","evidence":"25% annual","pages":[2]}
        self.assertEqual(parse_response(json.dumps(data), Chunk("x", (1,)))["fields"], {})
        valid = parse_response(json.dumps(data), Chunk("x", (2,)))
        merged = merge_reports([valid, valid], partial=True)
        self.assertTrue(merged["partial"])
        self.assertEqual(merged["fields"]["interest"]["value"], "25%")
        self.assertIn("Qisman tahlil", format_report(merged, "uz", from_bytes(pdf_bytes(2))))

    def test_scanned_page_render(self):
        source = from_bytes(pdf_bytes(2))
        chunks = prepare_chunks(source)
        self.assertEqual([c.render_page for c in chunks], [1, 2])
        url = render_pdf_image(source, 1)
        self.assertTrue(url.startswith("data:image/jpeg;base64,"))
        payload = make_payload(source, "uz", BANK_IMAGE_MODEL, Chunk("page 1", (1,), image_url=url))
        self.assertEqual(payload["messages"][1]["content"][1]["type"], "image_url")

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
    headers = {}
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    async def json(self, **kwargs):
        return {"choices":[{"message":{"content":json.dumps(result())},"finish_reason":"stop"}]}


class FakeSession:
    def __init__(self, *args, **kwargs): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    def post(self, url, **kwargs):
        assert url == GROQ_URL
        assert not kwargs["allow_redirects"]
        assert kwargs["headers"]["Authorization"] == "Bearer fake"
        assert kwargs["json"]["model"] in (BANK_TEXT_MODEL,BANK_IMAGE_MODEL,HELP_MODEL)
        return FakeResponse()


class AsyncBankTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_key(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "", "OPENAI_API_KEY": "should-not-be-used"}):
            with self.assertRaisesRegex(BankError, "not_configured"):
                await analyze(from_text("test"), "uz")

    async def test_mock_bank_api(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "fake"}), patch("bank_analysis.aiohttp.ClientSession", FakeSession):
            answer = await analyze(from_text("test loan terms"), "uz")
        self.assertIn("7. Sizga xavfi", answer)

    async def test_mock_help_api(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "fake"}):
            answer = await help_answer(FakeSession(), "system", "hello", [])
        self.assertIn("ok", answer)

    async def test_paid_model_disallowed(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "fake"}):
            with self.assertRaisesRegex(GroqError, "model"):
                await chat(FakeSession(), {"model": "paid-model"})

    async def test_quota_no_paid_fallback(self):
        class RateResponse(FakeResponse):
            status = 429
            headers = {"Retry-After":"3600"}
        class RateSession(FakeSession):
            calls = 0
            def post(self, url, **kwargs):
                self.calls += 1
                assert url == GROQ_URL
                return RateResponse()
        session=RateSession()
        with patch.dict(os.environ, {"GROQ_API_KEY": "fake", "OPENAI_API_KEY":"not-used"}):
            with self.assertRaisesRegex(GroqError, "rate"):
                await chat(session, {"model":BANK_TEXT_MODEL}, retry_rate=True)
        self.assertEqual(session.calls, 1)


if __name__ == "__main__":
    unittest.main()
