import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

from appeals import AppealBridgeError, AppealWorker, safe_review_url
from moderation import ModerationCases

GUILD = 123456789012345671
OWNER = 123456789012345672
KEY, RECEIPT = "c" * 43, "d" * 43
LINK = "https://img.evanescent.cool/admin/appeals/test_opaque/"


class AppealTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(":memory:")
        self.cases = ModerationCases(self.db)
        self.owner = SimpleNamespace(id=OWNER, send=AsyncMock())
        bridge = SimpleNamespace(keys={"member": "a" * 43, "publisher": "b" * 43})
        self.bot = SimpleNamespace(bridge=bridge, guild_id=GUILD, fetch_user=AsyncMock(return_value=self.owner))
        self.worker = AppealWorker(self.bot, self.cases, str(OWNER), KEY)

    async def asyncTearDown(self):
        self.db.close()

    def apply(self, action, guild=GUILD, success=True):
        number = self.cases.begin(guild=guild, subject=123456789012345673, actor=123456789012345674,
                                  action=action, reason="Private case evidence")
        self.cases.finish(guild, number, "applied" if success else "failed")
        return number

    async def test_only_confirmed_local_bans_are_exported_without_reason(self):
        self.apply("warn")
        self.apply("ban", success=False)
        self.apply("ban", GUILD + 1)
        number = self.apply("ban")
        self.worker.call = AsyncMock(side_effect=[{"created": True}, {"notification": None}])
        await self.worker.run()
        expected = self.worker.call.await_args_list
        self.assertEqual(expected[-1], call("claim"))
        self.assertEqual(expected[0].args, ("case",))
        self.assertEqual(expected[0].kwargs["case_number"], number)
        self.assertNotIn("reason", expected[0].kwargs)
        self.assertEqual(self.cases.ban_exports(GUILD), [])

    async def test_case_can_retry_if_sync_does_not_confirm(self):
        self.apply("ban")
        self.worker.call = AsyncMock(side_effect=AppealBridgeError)
        with self.assertRaises(AppealBridgeError):
            await self.worker.run()
        self.assertEqual(len(self.cases.ban_exports(GUILD)), 1)

    async def test_appeal_notice_goes_only_to_configured_owner(self):
        self.worker.call = AsyncMock(side_effect=[
            {"notification": {"id": "n1", "receipt": RECEIPT, "url": LINK, "case_number": None}},
            {"recorded": True},
        ])
        await self.worker.run()
        self.bot.fetch_user.assert_awaited_once_with(OWNER)
        self.assertIn(LINK, self.owner.send.await_args.kwargs["embed"].description)
        self.worker.call.assert_awaited_with("ack", id="n1", receipt=RECEIPT, outcome="sent")

    async def test_ambiguous_dm_send_is_acknowledged_as_uncertain_and_not_repeated(self):
        self.worker.call = AsyncMock(side_effect=[
            {"notification": {"id": "n1", "receipt": RECEIPT, "url": LINK, "case_number": 1}},
            {"recorded": True},
        ])
        self.owner.send.side_effect = TimeoutError
        await self.worker.run()
        self.owner.send.assert_awaited_once()
        self.worker.call.assert_awaited_with("ack", id="n1", receipt=RECEIPT, outcome="uncertain")

    def test_only_expected_owner_review_urls_are_allowed(self):
        self.assertTrue(safe_review_url(LINK))
        self.assertFalse(safe_review_url(LINK + "?redirect=extra"))
        self.assertFalse(safe_review_url(LINK.replace("img.evanescent.cool", "img.evanescent.cool.invalid")))
        self.assertFalse(safe_review_url(LINK.replace("/admin/appeals/", "/appeal/")))
        with self.assertRaises(ValueError):
            AppealWorker(self.bot, self.cases, str(OWNER), "a" * 43)
