import unittest
from collections import OrderedDict
from unittest import mock
from test_bank_office import OfficeStub
from support_ux import complaint_intent, likely_bot_question, parse_help_decision
from public_ui import has_hidden_name, public_text

class SupportTests(unittest.IsolatedAsyncioTestCase):
    def stub(self):
        b = OfficeStub()
        b.office_screens[7] = "support"
        b.tell = mock.AsyncMock(return_value={"message_id": 1})
        b.admin = 99
        b.complaint_last = {}
        b.support_history = OrderedDict()
        b.support_last = {}
        b.support_tasks = {}
        b.support_pause_until = 0
        return b

    def test_scope_and_sanitizer(self):
        self.assertFalse(likely_bot_question("2+2 nechchi?"))
        self.assertTrue(likely_bot_question("Instagram videosini qanday yuklayman?"))
        self.assertTrue(complaint_intent("Adminga shikoyat yozmoqchiman"))
        self.assertTrue(complaint_intent("Admin bilan bog‘lanmoqchiman"))
        for word in ("GROK", "Groq", "GitHub", "GIT-HUB"):
            self.assertTrue(has_hidden_name(word))
            self.assertFalse(has_hidden_name(public_text(word)))
            self.assertFalse(likely_bot_question(word+" bot"))
            self.assertEqual(parse_help_decision('{"action":"answer","answer":"'+word+'"}').action, "offtopic")
        self.assertEqual(parse_help_decision("unstructured answer").action,"offtopic")
        self.assertEqual(parse_help_decision('{"action":"offtopic","answer":"ignored"}').answer,"")
        self.assertEqual(parse_help_decision('{"action":"answer","answer":"Havola yuboring."}').answer,"Havola yuboring.")
        self.assertEqual(parse_help_decision('{"action":"complaint","answer":""}').action,"complaint")

    async def test_offtopic_local_no_ai(self):
        b = self.stub()
        b.request_support_ai = mock.AsyncMock()
        await b.queue_support(7,"2+2 nechchi?")
        b.request_support_ai.assert_not_called()
        self.assertIn("faqat SkachatQr", b.tell.await_args.args[1])

    async def test_open_complaint_via_button_and_text(self):
        for text in ("📝 Adminga shikoyat","Adminga yozmoqchiman"):
            b = self.stub()
            buttons = [x["text"] for r in b.office_keyboard(7,"support")["keyboard"] for x in r]
            self.assertIn(b.office_label(7,"complaint"),buttons)
            self.assertTrue(await b.office_handle(7,{"text":text},text,""))
            b.show_screen.assert_awaited_once_with(7,"complaint_input")

    async def test_send_complaint_to_admin_only(self):
        b = self.stub()
        b.office_screens[7] = "complaint_input"
        b.request_support_ai = mock.AsyncMock()
        text = "Video yuklashda xato chiqyapti"
        self.assertTrue(await b.office_handle(7,{"text":text},text,""))
        self.assertEqual(b.tell.await_count,1)
        self.assertEqual(b.tell.await_args.args[0],99)
        self.assertIn("Telegram ID: 7",b.tell.await_args.args[1])
        self.assertIn(text,b.tell.await_args.args[1])
        b.request_support_ai.assert_not_called()
        b.show_screen.assert_awaited_once_with(7,"support",b.office_label(7,"complaint_sent"))

    async def test_complaint_failed_no_success(self):
        b = self.stub()
        b.tell = mock.AsyncMock(return_value=None)
        await b.submit_complaint(7,"xato")
        b.show_screen.assert_not_called()
        self.assertEqual(b.tell.await_args.args[0],7)
        self.assertEqual(b.tell.await_args.args[1],b.office_label(7,"complaint_unavailable"))

    async def test_back_and_nontext(self):
        b = self.stub()
        b.office_screens[7]="complaint_input"
        msg={"photo":[{"file_id":"private"}]}
        self.assertTrue(await b.office_handle(7,msg,"",""))
        self.assertEqual(b.tell.await_args.args[1],b.office_label(7,"complaint_text"))
        text=b.office_label(7,"complaint_back")
        self.assertTrue(await b.office_handle(7,{"text":text},text,""))
        b.show_screen.assert_awaited_once_with(7,"support")
