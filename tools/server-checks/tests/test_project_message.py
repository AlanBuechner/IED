"""project_message (docs/36 "A message to another project"): an agent in a game's solution files a task on the board of
the engine it links - another repository - and the engine's own workspace, open in a server process of its own, shows
it at once; a project that shares the game's board, or none of that name, is refused and says what to use."""

import json
import os

from server import ControlPipe
from test_chat import TURN_SECONDS, call_step, text_step, write
from test_taskboard import WAIT, TaskBoardCase


class ProjectMessageTests(TaskBoardCase):
	def start_server(self):
		self.engine_repo = os.path.join(self.root, "Claymore")
		os.makedirs(os.path.join(self.engine_repo, ".git"), exist_ok=True)
		write(os.path.join(self.engine_repo, "Claymore.iedsln"), json.dumps({"version": 1, "name": "Claymore", "projects": []}))
		write(os.path.join(self.engine_repo, "Engine", "src", "e.cf"), "int32 Engine() { return 1; }\n")
		os.makedirs(os.path.join(self.repo, ".git"), exist_ok=True)
		write(os.path.join(self.repo, "Game.iedsln"), json.dumps({"version": 1, "name": "Game", "projects": [{"file": "build/ied/*.iedproj"}]}))
		write(os.path.join(self.repo, "build", "ied", "Game.iedproj"), json.dumps({"version": 1, "name": "Game", "root": "../../src", "kind": "executable"}))
		engine_root = os.path.join(self.engine_repo, "Engine").replace("\\", "/")
		write(os.path.join(self.repo, "build", "ied", "Engine.iedproj"), json.dumps({"version": 1, "name": "Engine", "root": engine_root, "kind": "library"}))
		return super().start_server()

	async def open_engine(self):
		pipe = ControlPipe(self.server.control)
		try:
			opened = pipe.call("open", {"path": self.engine_repo})["result"]
		finally:
			pipe.close()
		topic = "ied.taskboard/ws:" + opened["wsId"]
		await self.client.sub([topic])
		snap = (await self.client.wait_for(topic, lambda f: f["t"] == "snap", timeout=WAIT))[-1]["data"]
		self.assertEqual([], snap["tasks"], "the engine's board starts empty")
		return topic

	async def results(self, *calls):
		chat_id, _ = await self.chat(permission="auto")
		self.model.queue(*[call_step(name, args, call_id) for call_id, name, args in calls], text_step("Done."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS))["stop"])
		sent = self.model.requests()[-1]["body"]["messages"]
		return {m["tool_call_id"]: m["content"] for m in sent if m["role"] == "tool"}

	async def test_a_message_lands_on_the_linked_projects_own_board(self):
		topic = await self.open_engine()
		results = await self.results(
			("m1", "project_message", {"project": "Engine", "title": "Resize event lost", "description": "Win32 drops WM_SIZE while minimized", "priority": "high"}),
			("m2", "project_message", {"project": "Game", "title": "Not here"}),
			("m3", "project_message", {"project": "Renderer", "title": "Nowhere"}))
		self.assertIn("Filed T-1 on Engine's board", results["m1"])
		self.assertIn("ticket_create", results["m2"], "a project sharing this board")
		self.assertIn("no project Renderer", results["m3"])
		self.assertIn(": Engine", results["m3"], "it names the projects with boards of their own")
		frames = await self.client.wait_for(topic, lambda f: f["t"] == "evt" and f["kind"] == "task" and f["data"]["id"] == "T-1", timeout=WAIT)
		self.assertEqual("Resize event lost", frames[-1]["data"]["title"], "the engine's own server shows it at once")
		with open(os.path.join(self.engine_repo, ".ied", "tasks", "T-1.json"), encoding="utf-8") as f:
			task = json.load(f)
		self.assertTrue(task["description"].startswith("From the workspace Game ("), task["description"])
		self.assertTrue(task["description"].endswith("Win32 drops WM_SIZE while minimized"))
		self.assertEqual(("backlog", "high"), (task["column"], task["priority"]))
		self.assertFalse(os.path.exists(os.path.join(self.repo, ".ied", "tasks", "T-1.json")), "nothing on the game's own board")
