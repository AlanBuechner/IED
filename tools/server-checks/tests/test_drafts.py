"""Drafts (docs/10 "Drafts", docs/15 "Never lose input"): what is typed in a box and not used yet, kept by key - a
workspace's in drafts.json in its local state (a folder's in the app data, a solution's in .ied/local/), the master's
for boxes shown with no workspace in its data folder - each told to the topic's other viewers, kept across a restart,
an empty text forgetting it; keys and texts past their limits refused."""

import json
import os
import shutil
import tempfile

from frames import FrameChecker
from iedclient import RpcFailure
from routed import RoutedClient
from server import IedServer, ServerTestCase, local_state


class DraftTests(ServerTestCase):
	def setUp(self):
		self.root = tempfile.mkdtemp(prefix="ied-drafts-")
		self.folder = os.path.join(self.root, "Notes")
		os.makedirs(self.folder)
		self.data = os.path.join(self.root, "data")
		os.makedirs(self.data)
		self.server = None

	def tearDown(self):
		if self.server:
			self.server.stop()
		shutil.rmtree(self.root, ignore_errors=True)

	def start(self, workspace=None):
		if self.server:
			self.server.stop(remove_data=False)
		self.server = IedServer(data=self.data, extra=("--workspace", workspace) if workspace else ())
		self.assertTrue(self.server.started, self.server.error)
		self.cookie = self.server.sign_in()

	async def connect(self):
		client = await RoutedClient.connect(self.server.ws_url, FrameChecker(), headers={"Cookie": self.cookie})
		self.addCleanup(client.abort)
		return client

	async def kept(self, client, topic):
		await client.sub([topic])
		return (await client.wait_for(topic, lambda f: f["t"] == "snap"))[-1]["data"]["drafts"]

	async def test_a_workspace_keeps_what_is_typed_and_tells_its_viewers(self):
		self.start(self.folder)
		typing = await self.connect()
		watching = await self.connect()
		self.assertEqual({}, await self.kept(typing, "drafts:w1"), "none yet")
		await self.kept(watching, "drafts:w1")
		text = "Send it back:\n- the \"second\" option\n- \u00e9t\u00e9"
		self.assertEqual({}, await typing.request("draft.set", {"wsId": "w1", "key": "taskboard.changes:T-3", "text": text}))
		changed = (await watching.wait_for("drafts:w1", lambda f: f["t"] == "evt" and f["kind"] == "draft.changed"))[-1]["data"]
		self.assertEqual({"key": "taskboard.changes:T-3", "text": text, "by": typing.client_id}, changed)
		await typing.request("draft.set", {"wsId": "w1", "key": "git.commit", "text": "Fix the build"})
		with open(os.path.join(local_state(self.data, self.folder), "drafts.json"), encoding="utf-8") as f:
			stored = json.load(f)
		self.assertEqual(["git.commit", "taskboard.changes:T-3"], [d["key"] for d in stored["drafts"]], "the newest first")
		self.assertEqual(text, stored["drafts"][1]["text"])
		self.assertEqual([".ied"], os.listdir(self.folder), "a folder's drafts are not written into it")
		self.start(self.folder)
		again = await self.connect()
		self.assertEqual({"git.commit": "Fix the build", "taskboard.changes:T-3": text}, await self.kept(again, "drafts:w1"), "kept across a restart")
		await again.request("draft.set", {"wsId": "w1", "key": "git.commit", "text": ""})
		await again.request("draft.set", {"wsId": "w1", "key": "taskboard.changes:T-3", "text": ""})
		self.start(self.folder)
		last = await self.connect()
		self.assertEqual({}, await self.kept(last, "drafts:w1"), "an empty text forgets it")
		self.assertFalse(os.path.exists(os.path.join(local_state(self.data, self.folder), "drafts.json")), "none left: no file")

	async def test_a_solution_keeps_them_in_its_local_folder(self):
		solution = os.path.join(self.folder, "Notes.iedsln")
		with open(solution, "w", encoding="utf-8") as f:
			json.dump({"version": 1, "name": "Notes", "projects": []}, f)
		self.start(solution)
		client = await self.connect()
		await client.request("draft.set", {"wsId": "w1", "key": "chats.filter", "text": "board"})
		with open(os.path.join(self.folder, ".ied", "local", "drafts.json"), encoding="utf-8") as f:
			self.assertEqual("board", json.load(f)["drafts"][0]["text"])

	async def test_with_no_workspace_shown_the_master_keeps_them(self):
		self.start()
		client = await self.connect()
		self.assertEqual({}, await self.kept(client, "drafts"))
		# No wsId: the master's, as the web client sends it with no workspace shown.
		await client.master.request("draft.set", {"key": "newProject.location", "text": "C:/Work"})
		self.start()
		again = await self.connect()
		self.assertEqual({"newProject.location": "C:/Work"}, await self.kept(again, "drafts"), "kept in the data folder across a restart")
		self.assertTrue(os.path.isfile(os.path.join(self.data, "drafts.json")))

	async def test_limits(self):
		self.start(self.folder)
		client = await self.connect()
		for params, why in (
			({"wsId": "w1", "key": "", "text": "x"}, "an empty key"),
			({"wsId": "w1", "key": "k" * 257, "text": "x"}, "a key past 256 bytes"),
			({"wsId": "w1", "key": "big", "text": "x" * (256 * 1024 + 1)}, "a text past 256 KiB"),
			({"wsId": "w1", "key": "k"}, "no text"),
		):
			with self.assertRaises(RpcFailure, msg=why) as refused:
				await client.request("draft.set", params)
			self.assertEqual("bad_request", refused.exception.code, why)
		self.assertEqual({}, await client.request("draft.set", {"wsId": "w1", "key": "big", "text": "x" * (256 * 1024)}), "256 KiB is kept")
		with self.assertRaises(RpcFailure) as master:
			await client.request("draft.set", {"key": "k", "text": "x"})
		self.assertEqual("bad_request", master.exception.code, "a workspace server keeps only its workspace's")
