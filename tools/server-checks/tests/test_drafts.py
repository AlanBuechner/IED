"""Drafts (docs/10 "Drafts", docs/15 "Never lose input"): what is typed in a box and not used yet, kept by key - a
workspace's in drafts.json in its local state (a folder's in the app data, a solution's in .ied/local/), the master's
for boxes shown with no workspace in its data folder - each told to the topic's other viewers, kept across a restart,
an empty text forgetting it; keys and texts past their limits refused. A draft keeps files too (draft.file, part by part
or copied from the workspace), served at /w/<wsId>/drafts/<id>, given back as blobs (draft.blob), dropped, forgotten
with the draft."""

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
		self.assertEqual({"key": "taskboard.changes:T-3", "text": text, "files": [], "by": typing.client_id}, changed)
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

	def upload(self, body, content_type):
		reply = self.server.request("PUT", "/w/w1/api/upload", body=body, headers={"Cookie": self.cookie, "Content-Type": content_type})
		self.assertEqual(201, reply.status, reply.text())
		return json.loads(reply.body)["blobId"]

	def get(self, path, extra=None):
		return self.server.request("GET", path, headers=self.server.with_cookie(self.cookie, extra))

	async def test_a_draft_keeps_files(self):
		self.start(self.folder)
		client = await self.connect()
		watching = await self.connect()
		await self.kept(client, "drafts:w1")
		await self.kept(watching, "drafts:w1")
		key = "taskboard.changes:T-3"
		picture = bytes(range(256)) * 40
		# Two parts, as a large file is sent.
		first = await client.request("draft.file", {"wsId": "w1", "key": key, "blobId": self.upload(picture[:4000], "image/png"), "name": "Shot 1.PNG", "mime": "image/png", "offset": 0, "done": False})
		self.assertNotIn("file", first, "not the draft's until it is whole")
		with self.assertRaises(RpcFailure) as misplaced:
			await client.request("draft.file", {"wsId": "w1", "key": key, "blobId": self.upload(picture[4000:], "image/png"), "upload": first["upload"], "offset": 10, "done": True})
		self.assertEqual("conflict", misplaced.exception.code, "a part not where the upload is")
		whole = await client.request("draft.file", {"wsId": "w1", "key": key, "blobId": self.upload(picture[4000:], "image/png"), "upload": first["upload"], "offset": 4000, "done": True})
		kept = whole["file"]
		self.assertEqual({"name": "Shot 1.PNG", "mime": "image/png", "bytes": len(picture)}, {k: kept[k] for k in ("name", "mime", "bytes")})
		self.assertTrue(kept["id"].endswith(".png"), kept["id"])
		changed = (await watching.wait_for("drafts:w1", lambda f: f["t"] == "evt" and f["kind"] == "draft.changed"))[-1]["data"]
		self.assertEqual([kept], changed["files"], "the other viewers are told")
		# Served as the workspace's files are: its type, a range.
		reply = self.get("/w/w1/drafts/" + kept["id"])
		self.assertEqual((200, "image/png", picture), (reply.status, reply.header("Content-Type"), reply.body))
		ranged = self.get("/w/w1/drafts/" + kept["id"], {"Range": "bytes=10-19"})
		self.assertEqual((206, picture[10:20]), (ranged.status, ranged.body))
		self.assertEqual(404, self.get("/w/w1/drafts/f0123456789abcdef.png").status, "no draft has it")
		self.assertEqual(404, self.get("/w/w1/drafts/..%2Fdrafts.json").status, "only a draft file's id")
		self.assertEqual(401, self.server.request("GET", "/w/w1/drafts/" + kept["id"]).status, "only for a signed-in device")
		# Given back as a blob, a part of it too.
		blob = await client.request("draft.blob", {"wsId": "w1", "key": key, "id": kept["id"], "offset": 100, "bytes": 50})
		self.assertEqual((50, len(picture)), (blob["size"], blob["bytes"]))
		self.assertEqual(picture[100:150], self.get("/w/w1/api/blob/" + blob["blobId"]).body)
		with self.assertRaises(RpcFailure) as other:
			await client.request("draft.blob", {"wsId": "w1", "key": "another", "id": kept["id"]})
		self.assertEqual("not_found", other.exception.code, "only the draft that keeps it")
		# A workspace file copied in; the text beside them; read back after a restart.
		with open(os.path.join(self.folder, "notes.txt"), "w", encoding="utf-8") as f:
			f.write("remember")
		copied = (await client.request("draft.file", {"wsId": "w1", "key": key, "path": "notes.txt", "mime": "text/plain"}))["file"]
		self.assertEqual(("notes.txt", 8), (copied["name"], copied["bytes"]))
		with self.assertRaises(RpcFailure) as escape:
			await client.request("draft.file", {"wsId": "w1", "key": key, "path": "../data/drafts.json"})
		self.assertEqual("bad_request", escape.exception.code, "a path out of the workspace")
		await client.request("draft.set", {"wsId": "w1", "key": key, "text": "Make it blue"})
		self.start(self.folder)
		again = await self.connect()
		await again.sub(["drafts:w1"])
		snap = (await again.wait_for("drafts:w1", lambda f: f["t"] == "snap"))[-1]["data"]
		self.assertEqual({key: "Make it blue"}, snap["drafts"])
		self.assertEqual([kept["id"], copied["id"]], [f["id"] for f in snap["files"][key]], "kept across a restart")
		folder = os.path.join(local_state(self.data, self.folder), "draft-files")
		self.assertEqual(sorted([kept["id"], copied["id"]]), sorted(os.listdir(folder)))
		# Dropped; the text alone forgotten keeps the files; forgotten whole.
		await again.request("draft.set", {"wsId": "w1", "key": key, "drop": [kept["id"]]})
		self.assertEqual([copied["id"]], os.listdir(folder), "a dropped file's bytes go")
		await again.request("draft.set", {"wsId": "w1", "key": key, "text": ""})
		self.assertEqual(200, self.get("/w/w1/drafts/" + copied["id"]).status, "an empty text keeps the files")
		await again.request("draft.set", {"wsId": "w1", "key": key, "forget": True})
		self.assertEqual([], os.listdir(folder), "forgotten: its files go")
		self.assertFalse(os.path.exists(os.path.join(local_state(self.data, self.folder), "drafts.json")))
