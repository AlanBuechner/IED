"""The task board (docs/36): tasks made, changed and moved through ied.taskboard/*, kept as files under .ied/tasks one
field to a line and read again when they change on disk, files added in parts, the AI's ticket_* tools - and the queue:
tasks marked ready run one after another in the order of the board, each in a chat of its own on its own model, the
finished ones wait in Review with the AI's summary, changes asked for go to the same chat, a task that needs the owner
holds the queue, one that comes after another waits, and what runs goes on after a restart of the server."""

import asyncio
import json
import os
import shutil
import time

from server import workspace_file
from test_chat import REPO, TURN_SECONDS, ChatCase, FakeModel, call_step, text_step

WAIT = 20
TOPIC = "ied.taskboard/ws:w1"


def finish(summary, call_id="f1"):
	return call_step("finish", {"summary": summary, "verification": "none"}, call_id)


def stalled(script, seconds):
	"""`script` with a stall of `seconds` (at the checks' time scale of 0.02) before its first chunk."""
	steps = script["responses"][0]["steps"]
	return dict(script, responses=[{"steps": [{"stall": seconds / 0.02}] + steps}])


class TaskBoardCase(ChatCase):
	def setUp(self):
		super().setUp()
		self.other_model = FakeModel()
		self.addCleanup(self.other_model.stop)

	def start_server(self):
		plugin = os.path.join(self.home, "plugins", "taskboard")
		if not os.path.exists(plugin):
			shutil.copytree(os.path.join(REPO, "plugins", "taskboard"), plugin, ignore=shutil.ignore_patterns("code"))
		return super().start_server()

	async def asyncSetUp(self):
		await super().asyncSetUp()
		await self.use_models()
		await self.follow()

	async def use_models(self):
		patient = {"prefillBaseS": 60, "idleS": 30, "prefillRate": 1000000}
		models = {"fake": {"endpoint": self.model.url + "/v1", "watchdog": patient}, "other": {"endpoint": self.other_model.url + "/v1", "watchdog": patient}}
		await self.client.request("settings.set", {"tier": "app", "key": "ai.models", "value": models})

	async def follow(self):
		await self.client.sub([TOPIC])
		self.board = (await self.client.wait_for(TOPIC, lambda f: f["t"] == "snap", timeout=WAIT))[-1]["data"]

	async def call(self, method, **params):
		return await self.client.request("ied.taskboard/" + method, dict({"wsId": "w1"}, **params), timeout=WAIT)

	async def task(self, title, column="todo", **fields):
		return (await self.call("create", set=dict({"title": title}, **fields), column=column))["id"]

	async def read(self, task_id):
		return await self.call("read", id=task_id)

	async def column(self, task_id):
		return (await self.read(task_id))["column"]

	async def until(self, what, check, seconds=TURN_SECONDS):
		"""Asks until `check()` gives something true."""
		end = time.monotonic() + seconds
		while time.monotonic() < end:
			found = await check()
			if found:
				return found
			await asyncio.sleep(0.1)
		self.fail("not within %d s: %s" % (seconds, what))

	async def in_column(self, task_id, column):
		async def check():
			return await self.column(task_id) == column
		await self.until("%s in %s" % (task_id, column), check)
		return (await self.read(task_id))["task"]

	async def run_state(self, task_id, state):
		async def check():
			queue = (await self.snapshot())["queue"]
			return [r for r in queue["running"] if r["id"] == task_id and r["state"] == state]
		return (await self.until("%s %s" % (task_id, state), check))[0]

	async def snapshot(self):
		await self.client.unsub([TOPIC])
		await self.follow()
		return self.board

	def file(self, path):
		return os.path.join(self.repo, *path.split("/"))

	async def query(self, tool, args, chat_id=""):
		return await self.client.request("plugins.call", {"name": "taskboard.query", "wsId": "w1", "args": {"wsId": "w1", "tool": tool, "args": args, "chatId": chat_id}}, timeout=WAIT)

	def upload(self, data, mime):
		reply = self.server.request("PUT", "/w/w1/api/upload", body=data, headers={"Cookie": self.cookie, "Content-Type": mime})
		return json.loads(reply.body)["blobId"]


class TaskBoardTests(TaskBoardCase):
	async def test_tasks_are_files_one_field_to_a_line(self):
		self.assertEqual(["backlog", "todo", "ready", "active", "review", "done"], [c["id"] for c in self.board["columns"]])
		task = await self.task("Pause menu", priority="high", labels=["ui"], description="Escape opens it", checklist=["Resume", "Quit"])
		self.assertEqual("T-1", task)
		event = (await self.client.wait_for(TOPIC, lambda f: f.get("kind") == "task", timeout=WAIT))[-1]["data"]
		self.assertEqual(("Pause menu", 0, 2, True), (event["title"], event["checked"], event["checks"], event["described"]))
		await self.call("check", id=task, item="k2", done=True)
		comment = (await self.call("comment", id=task, text="Look at the old one first"))["commentId"]
		self.assertEqual("c1", comment)
		with open(self.file(".ied/tasks/T-1.json"), encoding="utf-8") as file:
			lines = file.read().split("\n")
		self.assertIn('"priority": "high",', lines)
		self.assertIn('{"id":"k2","text":"Quit","done":true}', lines)
		second = await self.task("Second")
		third = await self.task("Third")
		await self.call("move", id=third, column="todo", before=task)
		tasks = {t["id"]: t for t in (await self.snapshot())["tasks"]}
		self.assertLess(tasks[third]["rank"], tasks[task]["rank"])
		self.assertLess(tasks[task]["rank"], tasks[second]["rank"])
		refused = await self.client.request_frame("ied.taskboard/update", {"wsId": "w1", "id": task, "set": {"title": "X", "priority": "soon"}})
		self.assertEqual("bad_request", refused["error"]["code"])
		self.assertEqual("Pause menu", (await self.read(task))["task"]["title"])

	async def test_a_task_changed_on_disk_is_read_again_and_a_deleted_one_comes_back(self):
		task = await self.task("Pause menu")
		path = self.file(".ied/tasks/T-1.json")
		with open(path, encoding="utf-8") as file:
			text = file.read()
		with open(path, "w", encoding="utf-8", newline="\n") as file:
			file.write(text.replace("Pause menu", "Pause screen").replace('"todo"', '"review"'))
		await self.client.wait_for(TOPIC, lambda f: f.get("kind") == "task" and f["data"]["title"] == "Pause screen", timeout=WAIT)
		self.assertEqual("review", await self.column(task))
		with open(self.file(".ied/tasks/T-40.json"), "w", encoding="utf-8", newline="\n") as file:
			file.write(text.replace("T-1", "T-40"))
		await self.client.wait_for(TOPIC, lambda f: f.get("kind") == "task" and f["data"]["id"] == "T-40", timeout=WAIT)
		self.assertEqual("T-41", await self.task("Next"), "an id from another machine is never used again")
		trash = (await self.call("delete", id=task))["trash"]
		await self.client.wait_for(TOPIC, lambda f: f.get("kind") == "task.gone" and f["data"]["id"] == task, timeout=WAIT)
		self.assertFalse(os.path.exists(path))
		await self.client.request("trash.restore", {"wsId": "w1", "id": trash[0]})
		await self.client.wait_for(TOPIC, lambda f: f.get("kind") == "task" and f["data"]["id"] == task, timeout=WAIT)

	async def test_columns_are_the_owners(self):
		columns = [dict(c) for c in self.board["columns"]]
		columns[0]["title"] = "Ideas"
		columns.insert(1, {"id": "design", "title": "Design", "kind": "open"})
		await self.call("columns", columns=columns)
		task = await self.task("Sketch it", column="design")
		self.assertEqual("design", await self.column(task))
		await self.call("columns", columns=[c for c in columns if c["id"] != "design"])
		self.assertEqual("backlog", await self.column(task), "a deleted column's tasks are in the first one")
		refused = await self.client.request_frame("ied.taskboard/columns", {"wsId": "w1", "columns": [c for c in columns if c["id"] != "ready"]})
		self.assertIn("one Ready", refused["error"]["message"])

	async def test_files_come_in_parts_and_large_ones_stay_local(self):
		task = await self.task("Fix the flicker")
		image = await self.call("attach", id=task, upload="up-image-1", name="shot?.png", mime="image/png", blobId=self.upload(b"\x89PNG....", "image/png"), offset=0, done=True)
		self.assertEqual(".ied/tasks/files/T-1/shot_.png", image["path"])
		self.assertEqual((await self.snapshot())["tasks"][0]["cover"], image["path"])
		await self.client.request("settings.set", {"tier": "app", "key": "taskboard.attachments.committedMaxMB", "value": 1})
		first = b"a" * 900000
		second = b"b" * 900000
		part = await self.call("attach", id=task, upload="up-video-1", name="clip.mp4", mime="video/mp4", blobId=self.upload(first, "video/mp4"), offset=0, done=False)
		self.assertEqual(900000, part["bytes"])
		whole = await self.call("attach", id=task, upload="up-video-1", name="clip.mp4", mime="video/mp4", blobId=self.upload(second, "video/mp4"), offset=900000, done=True)
		self.assertTrue(whole["local"])
		self.assertEqual(".ied/local/taskboard/files/T-1/clip.mp4", whole["path"])
		with open(workspace_file(self.data, self.repo, whole["path"]), "rb") as file:
			self.assertEqual(first + second, file.read())
		await self.call("attach", id=task, upload="up-frame-1", name="clip-1.jpg", mime="image/jpeg", blobId=self.upload(b"jpeg", "image/jpeg"), offset=0, done=True, frameOf=whole["fileId"])
		files = (await self.read(task))["task"]["files"]
		self.assertEqual([".ied/tasks/files/T-1/clip-1.jpg"], files[1]["frames"])
		broken = await self.client.request_frame("ied.taskboard/attach", {"wsId": "w1", "id": task, "upload": "up-video-2", "name": "x.mp4", "mime": "video/mp4", "blobId": self.upload(b"z", "video/mp4"), "offset": 5, "done": True})
		self.assertEqual("conflict", broken["error"]["code"])
		await self.call("detach", id=task, fileId=whole["fileId"])
		self.assertEqual(["shot_.png"], [f["name"] for f in (await self.read(task))["task"]["files"]])
		self.assertFalse(os.path.exists(workspace_file(self.data, self.repo, whole["path"])))

	async def test_scratch_pages_are_files(self):
		made = await self.call("page", name="Scratch Pad")
		self.assertEqual({"path": ".ied/tasks/scratch/Scratch Pad.md", "made": True}, made)
		self.assertEqual(["Scratch Pad"], (await self.snapshot())["pages"])
		self.assertFalse((await self.call("page", name="Scratch Pad"))["made"])
		refused = await self.client.request_frame("ied.taskboard/page", {"wsId": "w1", "name": "../x"})
		self.assertEqual("bad_request", refused["error"]["code"])
		picture = await self.call("attach", scratch=True, upload="up-page-1", name="a.png", mime="image/png", blobId=self.upload(b"png", "image/png"), offset=0, done=True)
		self.assertEqual(".ied/tasks/scratch/files/a.png", picture["path"])

	async def test_a_new_task_is_a_draft_until_it_is_created(self):
		draft = (await self.call("create", draft=True, set={}, column="todo"))["id"]
		self.assertEqual("T-1", draft)
		task = (await self.read(draft))["task"]
		self.assertEqual((True, "", "todo"), (task["draft"], task["title"], task["column"]))
		await self.call("update", id=draft, set={"column": "backlog", "description": "Escape opens it"})
		self.assertEqual("backlog", (await self.read(draft))["task"]["column"], "a draft's column is where Create puts it")
		self.assertNotIn("T-1", (await self.query("list", {}))["result"]["text"], "the AI never sees a draft")
		with self.assertRaisesRegex(Exception, "T-1"):
			await self.query("read", {"id": "T-1"})
		refused = await self.client.request_frame("ied.taskboard/publish", {"wsId": "w1", "id": draft})
		self.assertIn("title", refused["error"]["message"])
		refused = await self.client.request_frame("ied.taskboard/move", {"wsId": "w1", "id": draft, "column": "ready"})
		self.assertEqual("conflict", refused["error"]["code"], "the queue never gets a draft")
		await self.call("update", id=draft, set={"title": "Pause menu"})
		made = await self.call("publish", id=draft)
		self.assertEqual("backlog", made["column"])
		self.assertNotIn("draft", made["task"])
		with open(self.file(".ied/tasks/T-1.json"), encoding="utf-8") as file:
			self.assertNotIn('"draft"', file.read())
		refused = await self.client.request_frame("ied.taskboard/discard", {"wsId": "w1", "id": draft})
		self.assertEqual("conflict", refused["error"]["code"], "a task on the board is deleted, not discarded")
		# Create and Mark Ready: at the end of the queue (paused here, so nothing runs).
		await self.call("queue", paused=True)
		ready = (await self.call("create", draft=True, set={"title": "Options menu"}))["id"]
		self.assertEqual("ready", (await self.call("publish", id=ready, ready=True))["column"])
		self.assertEqual([ready], [q["id"] for q in (await self.snapshot())["queue"]["order"]])

	async def test_a_blank_draft_is_gone_and_another_goes_to_the_trash(self):
		blank = (await self.call("create", draft=True, set={}))["id"]
		self.assertTrue(os.path.exists(self.file(".ied/tasks/%s.json" % blank)))
		self.assertEqual({"gone": True}, await self.call("discard", id=blank, ifEmpty=True))
		await self.client.wait_for(TOPIC, lambda f: f.get("kind") == "task.gone" and f["data"]["id"] == blank, timeout=WAIT)
		self.assertFalse(os.path.exists(self.file(".ied/tasks/%s.json" % blank)))
		kept = (await self.call("create", draft=True, set={"title": "Keep me"}))["id"]
		self.assertEqual(blank, kept, "a blank draft's number is used again")
		self.assertEqual({"gone": False}, await self.call("discard", id=kept, ifEmpty=True), "closing its page keeps it")
		self.assertTrue((await self.snapshot())["tasks"][0]["draft"], "the snapshot lists it, as a draft")
		trash = (await self.call("discard", id=kept))["trash"]
		self.assertEqual(1, len(trash))
		self.assertFalse(os.path.exists(self.file(".ied/tasks/%s.json" % kept)))
		self.assertEqual("T-2", (await self.call("create", draft=True, set={}))["id"], "one that was in the trash keeps its number")

	async def test_views_are_saved_with_the_board(self):
		self.assertEqual(["board:board", "list:list", "calendar:calendar"], ["%s:%s" % (v["id"], v["kind"]) for v in self.board["views"]])
		await self.call("view", id="v1", set={"name": "Bugs", "kind": "list", "filter": "label:bug", "sort": "-due", "group": "priority"})
		event = (await self.client.wait_for(TOPIC, lambda f: f.get("kind") == "board" and len(f["data"].get("views", [])) == 4, timeout=WAIT))[-1]["data"]
		self.assertEqual({"id": "v1", "name": "Bugs", "kind": "list", "filter": "label:bug", "sort": "-due", "group": "priority"}, event["views"][3])
		await self.call("view", id="v1", before="board", set={"name": "Open bugs"})
		views = (await self.snapshot())["views"]
		self.assertEqual(["v1", "board", "list", "calendar"], [v["id"] for v in views])
		self.assertEqual("Open bugs", views[0]["name"])
		for refused_set, why in (({"kind": "board"}, "a view's kind is fixed"), ({"sort": "colour"}, "no such sort"), ({"group": "week"}, "no such group"), ({"name": ""}, "a view has a name")):
			refused = await self.client.request_frame("ied.taskboard/view", {"wsId": "w1", "id": "v1", "set": refused_set})
			self.assertEqual("bad_request", refused["error"]["code"], why)
		refused = await self.client.request_frame("ied.taskboard/view", {"wsId": "w1", "id": "v2", "set": {"kind": "list"}})
		self.assertEqual("bad_request", refused["error"]["code"], "a new view needs a name")
		with open(self.file(".ied/tasks/board.json"), encoding="utf-8") as file:
			self.assertIn('"name":"Open bugs"', file.read())
		for view in ("board", "list", "calendar"):
			await self.call("view", id=view, remove=True)
		refused = await self.client.request_frame("ied.taskboard/view", {"wsId": "w1", "id": "v1", "remove": True})
		self.assertEqual("conflict", refused["error"]["code"], "the board keeps one view")
		self.assertEqual(["v1"], [v["id"] for v in (await self.snapshot())["views"]])

	async def test_the_ais_tools(self):
		made = await self.query("create", {"title": "Save slots", "description": "Three of them", "checklist": ["UI", "Storage"], "links": [{"kind": "file", "ref": "src/main.c"}]}, "c9")
		self.assertIn("Made T-1 in Backlog", made["result"]["text"])
		self.assertIn("checklist 1/2", (await self.query("update", {"id": "T-1", "check": ["k2"], "column": "todo"}, "c9"))["result"]["text"])
		await self.query("comment", {"id": "1", "text": "Storage is a JSON file"}, "c9")
		text = (await self.query("read", {"id": "T-1"}))["result"]["text"]
		for part in ("# T-1: Save slots", "column: To Do", "- [x] k2: Storage", "- file src/main.c", "AI, "):
			self.assertIn(part, text)
		self.assertIn("- T-1 Save slots (checklist 1/2)", (await self.query("list", {}))["result"]["text"])
		with self.assertRaisesRegex(Exception, "only the owner marks tasks ready"):
			await self.query("ready", {"id": "T-1"}, "c9")
		with self.assertRaisesRegex(Exception, "no column later"):
			await self.query("update", {"id": "T-1", "column": "later", "title": "Not this"}, "c9")
		self.assertEqual("Save slots", (await self.read("T-1"))["task"]["title"], "a refused change changes nothing")


class TaskQueueTests(TaskBoardCase):
	async def test_ready_tasks_run_in_order_each_on_its_model(self):
		first = await self.task("Port the ring", description="Make Ring.h a template", model="fake", effort="high", checklist=["Port"])
		second = await self.task("Write the docs", model="other", mode="ask")
		self.model.queue(stalled(call_step("ticket_update", {"id": first, "check": ["k1"]}, "u1"), 2), finish("Ported the ring; tests pass"))
		self.other_model.queue(text_step("The docs are in docs/ring.md."))
		# The second is put before the first on the board: order is the queue's, not when a task was made.
		await self.call("queue", paused=True)
		await self.call("move", id=second, column="ready")
		await self.call("move", id=first, column="ready", before=second)
		queue = (await self.snapshot())["queue"]
		self.assertEqual([first, second], [e["id"] for e in queue["order"]])
		self.assertTrue(queue["paused"])
		self.assertEqual("ready", await self.column(first))
		await self.call("queue", paused=False)
		run = await self.run_state(first, "running")
		self.assertEqual("active", await self.column(first))
		self.assertEqual("ready", await self.column(second), "one at a time")
		conflict = await self.client.request_frame("ied.taskboard/move", {"wsId": "w1", "id": first, "column": "done"})
		self.assertIn("stop it first", conflict["error"]["message"])
		done = await self.in_column(first, "review")
		self.assertEqual(("finished", "Ported the ring; tests pass", "fake", run["chatId"]), tuple(done["runs"][0][k] for k in ("result", "summary", "model", "chatId")))
		self.assertTrue(done["checklist"][0]["done"], "the AI ticked its checklist")
		other = await self.in_column(second, "review")
		self.assertEqual(("The docs are in docs/ring.md.", "other"), (other["runs"][0]["summary"], other["runs"][0]["model"]))
		chat = await self.summary(run["chatId"])
		self.assertEqual(("T-1 Port the ring", "Tasks", "agent", "task"), (chat["title"], chat["section"], chat["mode"], chat["use"]))
		sent = [m for m in self.model.requests()[0]["body"]["messages"] if m["role"] == "user"][0]["content"]
		for part in ("# T-1: Port the ring", "Make Ring.h a template", "- [ ] k1: Port"):
			self.assertIn(part, sent)
		self.assertEqual([], (await self.snapshot())["queue"]["order"])
		await self.call("move", id=first, column="done")
		self.assertEqual(1, (await self.call("archiveDone"))["archived"])

	async def test_changes_go_to_the_same_chat_before_the_rest_of_the_queue(self):
		first = await self.task("Blue button")
		self.model.queue(finish("It is blue"))
		await self.call("move", id=first, column="ready")
		done = await self.in_column(first, "review")
		chat_id = done["runs"][0]["chatId"]
		second = await self.task("Red button", model="other")
		await self.call("queue", paused=True)
		await self.call("move", id=second, column="ready")
		self.model.queue(finish("It is navy", "f2"))
		self.other_model.queue(finish("It is red"))
		await self.call("changes", id=first, text="Darker, please")
		self.assertEqual([first, second], [e["id"] for e in (await self.snapshot())["queue"]["order"]])
		await self.call("queue", paused=False)
		await self.in_column(second, "review")
		again = (await self.read(first))["task"]
		self.assertEqual([(chat_id, "It is blue"), (chat_id, "It is navy")], [(r["chatId"], r["summary"]) for r in again["runs"]])
		told = [m for m in self.model.requests()[-1]["body"]["messages"] if m["role"] == "user"][-1]["content"]
		self.assertIn("Darker, please", told)
		self.assertEqual("Darker, please", again["comments"][0]["text"])

	async def test_a_task_that_needs_the_owner_holds_the_queue(self):
		first = await self.task("Ask me")
		second = await self.task("Not yet", model="other")
		self.model.queue(stalled(text_step("never"), 60))
		await self.call("move", id=first, column="ready")
		await self.call("move", id=second, column="ready")
		run = await self.run_state(first, "running")
		await self.client.request("chat.stop", {"chatId": run["chatId"]})
		stopped = await self.run_state(first, "needs")
		self.assertEqual("stopped", stopped["detail"])
		self.assertEqual("ready", await self.column(second), "nothing starts on half-done work")
		self.model.queue(finish("Asked and answered"))
		self.other_model.queue(finish("Now"))
		await self.call("continue", id=first, text="Go on with the second option")
		done = await self.in_column(first, "review")
		self.assertEqual("Asked and answered", done["runs"][0]["summary"])
		await self.in_column(second, "review")

	async def test_stop_puts_it_back_and_the_next_one_starts(self):
		first = await self.task("Long one")
		second = await self.task("Short one", model="other")
		self.model.queue(stalled(text_step("never"), 60))
		self.other_model.queue(finish("Short"))
		await self.call("move", id=first, column="ready")
		await self.call("move", id=second, column="ready")
		run = await self.run_state(first, "running")
		await self.call("stop", id=first)
		self.assertEqual("todo", await self.column(first))
		await self.in_column(second, "review")
		self.assertEqual("idle", (await self.summary(run["chatId"]))["state"])
		self.assertEqual("stopped", (await self.read(first))["task"]["runs"][0]["result"])

	async def test_a_task_after_another_waits_for_it(self):
		base = await self.task("Base", model="other")
		top = await self.task("Top", after=[base])
		free = await self.task("Free")
		self.model.queue(finish("Free is done", "f1"), finish("Top is done", "f2"))
		await self.call("move", id=top, column="ready")
		await self.call("move", id=free, column="ready")
		await self.in_column(free, "review")
		order = (await self.snapshot())["queue"]["order"]
		self.assertEqual([(top, [base])], [(e["id"], e["waits"]) for e in order])
		await self.call("move", id=base, column="done")
		await self.in_column(top, "review")

	async def test_a_task_that_cannot_start_says_why_and_keeps_its_place(self):
		first = await self.task("No such model", model="gone")
		await self.call("move", id=first, column="ready")

		async def problem():
			return (await self.snapshot())["queue"].get("problem")
		self.assertIn("T-1 could not start: no model gone", await self.until("a problem", problem))
		self.assertEqual("ready", await self.column(first))
		self.model.queue(finish("Started"))
		await self.call("update", id=first, set={"model": "fake"})
		await self.call("run", id=first)
		await self.in_column(first, "review")
		self.assertNotIn("problem", (await self.snapshot())["queue"])

	async def test_the_queue_goes_on_after_a_restart(self):
		first = await self.task("Before")
		second = await self.task("After", model="other")
		self.model.queue(stalled(text_step("never"), 60))
		await self.call("move", id=first, column="ready")
		await self.call("move", id=second, column="ready")
		run = await self.run_state(first, "running")

		async def asked():
			return self.model.requests()
		await self.until("the model is asked", asked)
		await asyncio.sleep(2)
		self.client.abort()
		self.server.stop(remove_data=False)
		# The chat goes on by itself once the server is back (docs/12), and the queue follows it.
		self.model.queue(finish("Finished after the restart"))
		self.other_model.queue(finish("Then this"))
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		await self.follow()
		done = await self.in_column(first, "review")
		self.assertEqual(("Finished after the restart", run["chatId"]), (done["runs"][0]["summary"], done["runs"][0]["chatId"]))
		await self.in_column(second, "review")


class TaskChatTests(TaskBoardCase):
	"""A task and its chat go together (docs/36 "A task and its chat")."""

	async def reviewed(self, title, summary="Done it"):
		"""A task the AI ran and finished: its id and its chat's."""
		task = await self.task(title)
		self.model.queue(finish(summary))
		await self.call("move", id=task, column="ready")
		done = await self.in_column(task, "review")
		return task, done["runs"][0]["chatId"]

	async def chats(self):
		return await self.client.request("chat.list", {"wsId": "w1"})

	async def chat_is(self, chat_id, where):
		"""Waits until the chat is in the list's `where` (chats, archived, deleted)."""
		async def check():
			return [c for c in (await self.chats())[where] if c["chatId"] == chat_id]
		await self.until("chat %s %s" % (chat_id, where), check, WAIT)

	async def archived(self, task_id, archived):
		async def check():
			return (await self.read(task_id))["task"]["archived"] == archived
		await self.until("%s archived %s" % (task_id, archived), check, WAIT)

	def loose(self, task_id, name, data, mime):
		"""A follow-up's file, uploaded as the dialog does: {name, path, mime, bytes}."""
		return self.client.request("ied.taskboard/attach", {"wsId": "w1", "id": task_id, "upload": "up-" + name.replace(".", "-"), "name": name, "mime": mime, "blobId": self.upload(data, mime), "offset": 0, "done": True, "loose": True}, timeout=WAIT)

	async def test_a_message_in_its_chat_puts_the_task_in_progress(self):
		task, chat_id = await self.reviewed("Blue button", "It is blue")
		self.model.queue(stalled(finish("It is navy", "f2"), 2))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Make it darker"})
		run = await self.run_state(task, "running")
		self.assertEqual((chat_id, "active"), (run["chatId"], await self.column(task)))
		done = await self.in_column(task, "review")
		self.assertEqual([(chat_id, "It is blue"), (chat_id, "It is navy")], [(r["chatId"], r["summary"]) for r in done["runs"]])

	async def test_changes_waiting_for_the_queue_go_with_the_owners_turn(self):
		task, chat_id = await self.reviewed("Red button")
		await self.call("queue", paused=True)
		shot = await self.loose(task, "shot.png", b"\x89PNG\r\n\x1a\n", "image/png")
		self.assertEqual(".ied/tasks/files/%s/shot.png" % task, shot["path"])
		self.assertNotIn("fileId", shot, "a follow-up's file is in no list of the task")
		files = [{"name": "shot.png", "path": shot["path"], "mime": "image/png", "bytes": 8}]
		await self.call("changes", id=task, text="Darker, please", files=files)
		read = (await self.read(task))["task"]
		self.assertEqual(([], [shot["path"]]), (read["files"], [f["path"] for f in read["comments"][0]["files"]]), "the comment keeps its files")
		self.assertEqual([task], [e["id"] for e in (await self.snapshot())["queue"]["order"]])
		self.model.queue(stalled(text_step("Looking"), 1), finish("Darker now", "f2"))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "And keep the border"})
		await self.run_state(task, "running")
		self.assertEqual([], (await self.snapshot())["queue"]["order"], "it left the queue")
		await self.in_column(task, "review")
		# The owner's turn was running when the changes were sent, so they join it as the owner's own message would.
		turns = (await self.client.request("chat.history", {"chatId": chat_id}))["turns"]
		told = [s for t in turns for s in t.get("segments", []) if s["type"] == "message" and "Darker, please" in s["text"]]
		self.assertTrue(told, "the changes reached the owner's turn: %r" % turns)
		self.assertTrue(any("Darker, please" in str(m["content"]) for m in self.model.requests()[-1]["body"]["messages"] if m["role"] == "user"), "the AI read them")
		self.assertEqual([shot["path"]], [a["path"] for a in told[0].get("attachments", [])], "with their files")
		refused = await self.client.request_frame("ied.taskboard/changes", {"wsId": "w1", "id": task, "text": "x", "files": [{"path": ".ied/tasks/files/T-9/x.png"}]})
		self.assertEqual("bad_request", refused["error"]["code"], "never another task's file")

	async def test_request_changes_sends_its_files_to_the_same_chat(self):
		task, chat_id = await self.reviewed("Green button")
		shot = await self.loose(task, "look.png", b"\x89PNG\r\n\x1a\n", "image/png")
		notes = await self.loose(task, "notes.txt", b"rounder corners", "text/plain")
		self.model.queue(finish("Greener", "f2"))
		await self.call("changes", id=task, text="Greener", files=[{"name": "look.png", "path": shot["path"], "mime": "image/png", "bytes": 8}, {"name": "notes.txt", "path": notes["path"], "mime": "text/plain", "bytes": 15}])
		done = await self.in_column(task, "review")
		self.assertEqual([chat_id, chat_id], [r["chatId"] for r in done["runs"]])
		last = (await self.client.request("chat.history", {"chatId": chat_id}))["turns"][-1]["user"]
		self.assertEqual([shot["path"], notes["path"]], [a["path"] for a in last["attachments"]])
		comment = done["comments"][0]
		await self.call("uncomment", commentId=comment["id"], id=task)
		self.assertFalse(os.path.exists(self.file(shot["path"])), "a deleted comment's files go to the trash")

	async def test_archived_together_both_ways(self):
		task, chat_id = await self.reviewed("Archive me")
		await self.call("archive", id=task, archived=True)
		await self.chat_is(chat_id, "archived")
		await self.call("archive", id=task, archived=False)
		await self.chat_is(chat_id, "chats")
		await self.client.request("chat.archive", {"chatId": chat_id})
		await self.archived(task, True)
		await self.client.request("chat.unarchive", {"chatId": chat_id})
		await self.archived(task, False)
		await self.call("move", id=task, column="done")
		self.assertEqual(1, (await self.call("archiveDone"))["archived"])
		await self.chat_is(chat_id, "archived")
		await self.call("move", id=task, column="todo")
		await self.chat_is(chat_id, "chats")

	async def test_deleted_together_and_back_together_both_ways(self):
		task, chat_id = await self.reviewed("Delete me")
		trash = (await self.call("delete", id=task))["trash"]
		await self.chat_is(chat_id, "deleted")
		for entry in trash:
			await self.client.request("trash.restore", {"wsId": "w1", "id": entry})
		await self.chat_is(chat_id, "chats")
		await self.client.wait_for(TOPIC, lambda f: f.get("kind") == "task" and f["data"]["id"] == task, timeout=WAIT)
		await self.client.request("chat.delete", {"chatId": chat_id})
		await self.client.wait_for(TOPIC, lambda f: f.get("kind") == "task.gone" and f["data"]["id"] == task, timeout=WAIT)
		self.assertFalse(os.path.exists(self.file(".ied/tasks/%s.json" % task)))
		await self.client.request("chat.restore", {"chatId": chat_id})

		async def back():
			return os.path.exists(self.file(".ied/tasks/%s.json" % task))
		await self.until("the task is back with its chat", back, WAIT)
		self.assertEqual("review", await self.column(task))
		await self.chat_is(chat_id, "chats")

	async def chat_runs_on(self, chat_id, model, effort):
		async def check():
			chat = await self.summary(chat_id)
			return (chat.get("pinnedModel", ""), chat.get("effort", "")) == (model, effort)
		await self.until("chat %s on %r, effort %r" % (chat_id, model, effort), check, WAIT)

	async def task_runs_on(self, task_id, model, effort):
		async def check():
			task = (await self.read(task_id))["task"]
			return (task.get("model", ""), task.get("effort", "")) == (model, effort)
		await self.until("%s on %r, effort %r" % (task_id, model, effort), check, WAIT)

	async def test_a_running_task_takes_a_new_model_at_its_next_step(self):
		"""Owner, 2026-12-05: a model changed while the task runs needs no pause and no restart. The step under way ends on
		the model it began on, the next is the new one's, and the chat says so (docs/04 "A new model mid-turn")."""
		task = await self.task("Port the ring", model="fake", effort="high")
		self.model.queue(stalled(call_step("fs_read", {"path": "src/main.c"}, "r1"), 4))
		self.other_model.queue(finish("Ported on the other model"))
		await self.call("move", id=task, column="ready")
		chat_id = (await self.run_state(task, "running"))["chatId"]
		await self.chat_runs_on(chat_id, "fake", "high")
		await self.call("update", id=task, set={"model": "other", "effort": "low"})
		await self.chat_runs_on(chat_id, "other", "low")
		done = await self.in_column(task, "review")
		self.assertEqual(("finished", "Ported on the other model", "other"), tuple(done["runs"][0][k] for k in ("result", "summary", "model")))
		self.assertEqual(1, len(self.model.requests()), "the step under way, on the model it began on")
		self.assertEqual(1, len(self.other_model.requests()), "the next, on the new one")
		self.assertIn("src/main.c", json.dumps(self.other_model.requests()[0]["body"]["messages"]), "it goes on from the first step's call")
		turn = await self.last_turn(chat_id)
		self.assertEqual("other", turn["model"])
		self.assertIn("switched to other: the chat's model changed", [s["text"] for s in turn["segments"] if s["type"] == "harness" and s.get("kind") == "routing"])

	async def test_the_task_and_its_chat_keep_one_model_and_effort(self):
		task, chat_id = await self.reviewed("Blue button")
		# The task's Model button: its chat follows.
		await self.call("update", id=task, set={"model": "other", "effort": "high"})
		await self.chat_runs_on(chat_id, "other", "high")
		# The chat's Model menu (or the AI's chat_set_model): the task follows, and nothing goes back and forth.
		await self.client.request("chat.set", {"chatId": chat_id, "model": "", "effort": "max"})
		await self.task_runs_on(task, "", "max")
		await asyncio.sleep(1.0)
		self.assertEqual(("", "max"), ((await self.summary(chat_id)).get("pinnedModel", ""), (await self.summary(chat_id)).get("effort", "")))
		# A chat that disagrees with its task (the task's file changed on disk) agrees again when the task starts in it again.
		path = self.file(".ied/tasks/%s.json" % task)
		with open(path, encoding="utf-8") as file:
			fields = json.load(file)
		fields.update(model="other", effort="low")
		with open(path, "w", encoding="utf-8", newline="\n") as file:
			json.dump(fields, file, indent="\t")
		await self.task_runs_on(task, "other", "low")
		self.assertEqual("", (await self.summary(chat_id)).get("pinnedModel", ""), "a file read again tells no chat")
		self.other_model.queue(finish("Navy, on the other model", "f2"))
		await self.call("changes", id=task, text="Darker, please")

		async def again():
			read = await self.read(task)
			return read["column"] == "review" and len(read["task"]["runs"]) == 2 and read["task"]
		runs = (await self.until("the changes ran", again))["runs"]
		self.assertEqual([(chat_id, "Done it"), (chat_id, "Navy, on the other model")], [(r["chatId"], r["summary"]) for r in runs])
		self.assertEqual("other", runs[-1]["model"])
		await self.chat_runs_on(chat_id, "other", "low")
