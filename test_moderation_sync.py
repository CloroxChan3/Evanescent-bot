import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from moderation import ModerationCases
from moderation_sync import ModerationWorker

GUILD = 123456789012345671
SUBJECT = 123456789012345672
ACTOR = 123456789012345673
SECRET = "g" * 43


class ModerationSyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(":memory:")
        self.cases = ModerationCases(self.db)
        self.number = self.cases.begin(guild=GUILD, subject=SUBJECT, actor=ACTOR,
                                       action="ban", reason="Original reason")
        self.cases.finish(GUILD, self.number, "applied")
        entry = SimpleNamespace(user=SimpleNamespace(id=SUBJECT), reason="Case #1: Original reason")
        self.guild = SimpleNamespace(id=GUILD, fetch_ban=AsyncMock(return_value=entry), unban=AsyncMock())
        bridge = SimpleNamespace(keys={"member": "a" * 43, "publisher": "b" * 43})
        self.bot = SimpleNamespace(guild_id=GUILD, bridge=bridge,
                                   fetch_guild=AsyncMock(return_value=self.guild))
        self.worker = ModerationWorker(self.bot, self.cases, SECRET)

    async def asyncTearDown(self):
        self.db.close()

    async def test_original_match_survives_reason_edit_and_unbans_only_in_home_guild(self):
        self.cases.revise(guild=GUILD, number=self.number, editor=ACTOR, reason="Edited reason")
        self.assertEqual(await self.worker.unban(self.number, str(SUBJECT)), "sent")
        self.bot.fetch_guild.assert_awaited_once_with(GUILD, with_counts=False)
        self.assertEqual(self.guild.unban.await_args.args[0].id, SUBJECT)

    async def test_newer_or_unrelated_ban_is_never_removed(self):
        self.guild.fetch_ban.return_value.reason = "Case #3: Separate ban"
        self.assertEqual(await self.worker.unban(self.number, str(SUBJECT)), "stale")
        self.guild.unban.assert_not_awaited()

    async def test_request_for_a_different_user_does_not_reach_discord(self):
        self.assertEqual(await self.worker.unban(self.number, str(SUBJECT+1)), "stale")
        self.bot.fetch_guild.assert_not_awaited()

    async def test_uncertain_unban_is_not_retried_by_worker(self):
        self.guild.unban.side_effect = TimeoutError
        self.assertEqual(await self.worker.unban(self.number, str(SUBJECT)), "uncertain")
        self.guild.unban.assert_awaited_once()

    async def test_edited_case_revision_is_not_lost_after_an_older_ack(self):
        snapshot, = self.cases.pending_snapshots(GUILD)
        self.cases.revise(guild=GUILD, number=self.number, editor=ACTOR, reason="Corrected")
        self.cases.mark_snapshot(GUILD, self.number, snapshot["revision"])
        current, = self.cases.pending_snapshots(GUILD)
        self.assertGreater(current["revision"], snapshot["revision"])
        self.assertEqual(current["reason"], "Corrected")

    async def test_dispatch_mirrors_case_and_acknowledges_confirmed_job_once(self):
        self.worker.call = AsyncMock(side_effect=[
            {"recorded": True},
            {"job": {"id": 1, "receipt": SECRET, "number": self.number, "subject_id": str(SUBJECT)}},
            {"recorded": True},
        ])
        await self.worker.run()
        self.assertEqual(self.worker.call.await_args_list[0].kwargs["reason"], "Original reason")
        self.worker.call.assert_awaited_with("ack", id=1, receipt=SECRET, outcome="sent")
        self.guild.unban.assert_awaited_once()
