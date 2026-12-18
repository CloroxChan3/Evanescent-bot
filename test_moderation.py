import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from main import EvanescentBot
from moderation import ModerationCases

GUILD = 123456789012345671


class CaseStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "cases.sqlite3"
        self.db = sqlite3.connect(self.path)
        self.log = ModerationCases(self.db)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def create(self, action="ban", guild=GUILD, reason="Repeated harassment"):
        return self.log.begin(guild=guild, subject=7, actor=9, action=action, reason=reason)

    def test_cases_are_guild_scoped_and_survive_restart(self):
        first = self.create()
        self.log.finish(GUILD, first, "applied")
        self.assertEqual(self.create("kick"), 2)
        self.assertEqual(self.create("warn", GUILD + 1), 1)
        self.assertIsNone(self.log.get(GUILD + 1, 2))
        self.db.close()
        self.db = sqlite3.connect(self.path)
        self.log = ModerationCases(self.db)
        self.assertEqual(self.log.get(GUILD, first)["status"], "applied")
        self.assertEqual(self.log.get(GUILD + 1, first)["action"], "warn")
        self.assertEqual([r["number"] for r in self.log.list(GUILD, 7, before=2)], [1])
        self.assertFalse(self.log.list(GUILD, 8))

    def test_edits_keep_the_original_and_do_not_cross_guilds(self):
        number = self.create("warn")
        with self.assertRaises(LookupError):
            self.log.revise(guild=GUILD + 1, number=number, editor=9, reason="Wrong server")
        with self.assertRaises(PermissionError):
            self.log.revise(guild=GUILD, number=number, editor=8, reason="Unauthorized edit")
        self.assertTrue(self.log.revise(guild=GUILD, number=number, editor=9, reason="Updated reason"))
        self.assertTrue(self.log.revise(guild=GUILD, number=number, editor=8, reason="Correction",
                                        supervisor=True))
        self.assertFalse(self.log.revise(guild=GUILD, number=number, editor=9, reason="Correction"))
        edits = self.log.edits(GUILD, number)
        self.assertEqual([(r["editor"], r["previous"]) for r in edits],
                         [("8", "Updated reason"), ("9", "Repeated harassment")])
        self.assertEqual(self.log.get(GUILD, number)["reason"], "Correction")

    def test_reason_required_and_terminal_outcome_cannot_be_rewritten(self):
        with self.assertRaises(ValueError):
            self.create(reason="  ")
        with self.assertRaises(ValueError):
            self.create(reason="x" * 401)
        number = self.create()
        self.log.finish(GUILD, number, "failed")
        self.log.finish(GUILD, number, "applied")
        self.assertEqual(self.log.get(GUILD, number)["status"], "failed")


class CaseCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.bot = EvanescentBot(SimpleNamespace(), GUILD, self.temp.name + "/state.sqlite3")
        self.module = self.bot.modules
        self.module.log = AsyncMock()
        self.module.send = AsyncMock()
        self.ctx = SimpleNamespace(guild_id=GUILD, user=SimpleNamespace(id=9),
                                   response=SimpleNamespace(is_done=lambda: False, defer=AsyncMock()))
        self.member = SimpleNamespace(id=7, ban=AsyncMock(), kick=AsyncMock())

    async def asyncTearDown(self):
        await self.bot.close()
        self.temp.cleanup()

    async def test_ban_and_kick_keep_the_reasons_without_disclosing_them_in_logs(self):
        self.module.check = AsyncMock(return_value=True)
        guild = self.bot.guild
        for action in ("warn", "ban", "kick"):
            command = self.bot.tree.get_command(action, guild=guild)
            await command.callback(self.ctx, self.member, "Sensitive moderator notes")
        self.member.ban.assert_awaited_once_with(reason="Case #2: Sensitive moderator notes",
                                                 delete_message_seconds=0)
        self.member.kick.assert_awaited_once_with(reason="Case #3: Sensitive moderator notes")
        rows = self.module.cases.list(GUILD, 7)
        self.assertEqual([(r["action"], r["status"]) for r in rows],
                         [("kick", "applied"), ("ban", "applied"), ("warn", "applied")])
        self.assertTrue(all(r["reason"] == "Sensitive moderator notes" for r in rows))
        self.assertNotIn("Sensitive", str(self.module.log.await_args_list))

    async def test_wrong_guild_cannot_create_case(self):
        command = self.bot.tree.get_command("ban", guild=self.bot.guild)
        await command.callback(SimpleNamespace(guild_id=GUILD + 1), self.member, "Reason")
        self.member.ban.assert_not_called()
        self.assertFalse(self.module.cases.list(GUILD + 1))

    async def test_timeout_is_not_claimed_as_a_successful_kick(self):
        operation = AsyncMock(side_effect=TimeoutError)
        await self.module.apply_case(self.ctx, self.member, "kick", "Reason", operation)
        self.assertEqual(self.module.cases.get(GUILD, 1)["status"], "unverified")
        self.module.log.assert_not_called()
