"""Bank screen routing tests; no live Telegram or AI requests."""
import asyncio
import tempfile
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, mock

from office import OfficeMixin


class OfficeStub(OfficeMixin):
    def __init__(self):
        self.languages = {"7": "uz"}
        self.office_screens = {7: "extra"}
        self._office_buttons = {"uz": ["audio", "note", "recognize", "retired", "cancel"]}
        self.office_settings = {"services": {"Demo": "audio"}}
        self.last = {}
        self.active_downloads = {}
        self.bank_tasks = {}
        self.open_bank = mock.AsyncMock()
        self.queue_bank = mock.AsyncMock()
        self.show_screen = mock.AsyncMock()
        self.defer_ui_press = mock.Mock()

    def language(self, user):
        return "uz"

    def t(self, user, key):
        return "Main"

    def is_admin(self, user):
        return False


class OfficeTests(IsolatedAsyncioTestCase):
    async def test_existing_extra_menu_and_bank(self):
        b = OfficeStub()
        rows = b.office_keyboard(7, "extra")["keyboard"]
        self.assertIn(b.bank_label(7, "bank"), [button["text"] for row in rows for button in row])
        self.assertIn("🎧 Demo", [button["text"] for row in rows for button in row])
        self.assertTrue(await b.office_handle(7, {"text": b.bank_label(7, "bank")}, b.bank_label(7, "bank"), "🏦"))
        b.open_bank.assert_awaited_once_with(7)

    async def test_pdf_intercepted_before_generic_media(self):
        b = OfficeStub()
        b.office_screens[7] = "bank"
        message = {"document": {"file_id": "test", "file_size": 100}}
        self.assertTrue(await b.office_handle(7, message, "", ""))
        b.queue_bank.assert_awaited_once_with(7, message)
        b.defer_ui_press.assert_not_called()

    async def test_photo_and_text_intercepted(self):
        b = OfficeStub()
        b.office_screens[7] = "bank"
        for msg in ({"photo": [{"file_id": "test"}]}, {"text": "Kredit foizi 25%"}):
            text = msg.get("text", "")
            self.assertTrue(await b.office_handle(7, msg, text, text.lower().split(" ")[0]))
        self.assertEqual(b.queue_bank.await_count, 2)

    async def test_back(self):
        b = OfficeStub()
        b.office_screens[7] = "bank"
        self.assertTrue(await b.office_handle(7, {"text": "Main"}, "Main", "main"))
        b.show_screen.assert_awaited_once_with(7, "main", greet=False)
        b.queue_bank.assert_not_awaited()

    async def test_not_bank_no_interception(self):
        b = OfficeStub()
        b.office_screens[7] = "main"
        self.assertFalse(await b.office_handle(7, {"document": {"file_id": "test"}}, "", ""))
        b.queue_bank.assert_not_awaited()

    async def test_rehydrate_mode_and_remove_on_exit(self):
        b = OfficeStub()
        with tempfile.TemporaryDirectory() as temp_dir:
            b.data = Path(temp_dir)
            save = mock.Mock()
            b.init_bank(lambda path: {"7": True}, save)
            self.assertEqual(b.office_screens[7], "bank")
            self.assertIn(7, b.bank_reconsent)
            b.bank_screen_changed(7, "main")
            self.assertNotIn("7", b.bank_state)
            save.assert_called_once()


if __name__ == "__main__":
    import unittest
    unittest.main()
