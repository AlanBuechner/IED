"""Chats across the owner's machines (docs/37 "Chats across machines"), with a config server and two joined machines - the
desktop, whose workspace is a project of its own, and the laptop, which exposes the project Claymore:

- Claude through another machine: the desktop has no Claude Code signed in, the laptop does (tools/fake-claude) and its
  card says so; a desktop chat's turn runs the laptop's CLI through the relay, with IED's tools answered on the desktop,
  and the desktop's Claude account is the laptop's.
- Chats talk across machines: a desktop chat starts a helper in the laptop's project with require_reply and suspends; the
  helper's reply (chat_send with the desktop's machine) wakes it; chat_read and chat_list reach the laptop's chats.
- A chat moves: chat_move takes a desktop chat whole - its turns - into the laptop's project, where a turn goes on with it,
  and here it says where it went.

Each machine's chats run on a fake model server of its own (the desktop's `fake`, the laptop's `helper`), so each script
is its own whatever order the machines' requests come in."""

import asyncio
import json
import os
import shutil
import sys

from test_chat import SIGNED_OUT_CLAUDE, TURN_SECONDS, FakeModel, call_step, inline, make_home, write
from test_claude import FAKE_CLAUDE
from test_chat_replies import stalled
from test_machines import MachinesTestCase, write_json


def profile(model):
	return {"endpoint": model.url + "/v1", "watchdog": {"prefillBaseS": 60, "idleS": 30, "prefillRate": 1000000}}


def finished(text, call_id):
	"""An Agent turn's last step: `text`, then finish."""
	return inline({"text": text}, {"toolCall": {"name": "finish", "arguments": {"summary": text, "verification": "none"}, "id": call_id}}, {"finish": "tool_calls"})


class MachineChatsCase(MachinesTestCase):
	def setUp(self):
		super().setUp()
		shutil.rmtree(self.home)
		make_home(self.home)
		self.repo = os.path.join(self.root, "Game")
		write(os.path.join(self.repo, "src", "main.c"), "int main(void) { return 0; }\n")
		self.claymore = os.path.join(self.root, "projects", "Claymore")
		write(os.path.join(self.claymore, "README.md"), "Claymore\n")
		self.model = FakeModel()
		self.helper_model = FakeModel()

	def tearDown(self):
		for server in self.servers:
			server.stop()
		self.servers = []
		# IED_CHECKS_KEEP=<folder>: the machines' folders - their logs - kept there to look at.
		kept = os.environ.get("IED_CHECKS_KEEP")
		if kept:
			shutil.copytree(self.root, os.path.join(kept, self.id().rsplit(".", 1)[-1]), dirs_exist_ok=True, ignore=shutil.ignore_patterns("schemas", "*.exe"))
		super().tearDown()
		self.model.stop()
		self.helper_model.stop()

	def start_with(self, name, settings, workspace=None, projects=None):
		values = {"configServer.url": self.url, "configServer.token": {"env": "IED_CONFIG_TOKEN"}, "machines.enabled": True, "ai.claude.command": SIGNED_OUT_CLAUDE}
		if projects is not None:
			values["machines.projects"] = projects
		values.update(settings)
		write_json(os.path.join(self.root, name + "-app", "settings.json"), values)
		return self.start(name, extra=("--workspace", workspace) if workspace else (), env={"IED_CONFIG_TOKEN": self.tokens[name]})

	async def join(self, desktop_settings, laptop_settings):
		"""The config server and both machines online; a client of each (the desktop's workspace trusted)."""
		self.start_config()
		self.desktop = self.start_with("desktop", desktop_settings, workspace=self.repo)
		self.laptop = self.start_with("laptop", laptop_settings, projects=[{"path": self.claymore}])
		await self.until("both machines online", lambda: all(name in self.listed() and self.listed()[name]["online"] for name in ("desktop", "laptop")))
		self.client = await self.connect(self.desktop)
		self.laptop_client = await self.connect(self.laptop)
		await self.client.request("ws.setTrust", {"wsId": "w1", "trusted": True})

	async def chat(self, client, ws_id="w1", mode="agent", permission="auto"):
		created = await client.request("chat.create", {"wsId": ws_id, "mode": mode, "permission": permission})
		topic = "chat:" + created["chatId"]
		await client.sub([topic])
		await client.next_frame(topic)
		return created["chatId"], topic

	async def turn(self, chat_id, text, timeout=TURN_SECONDS):
		await self.client.request("chat.send", {"chatId": chat_id, "text": text})
		self.frames = await self.client.wait_for("chat:" + chat_id, lambda f: f.get("kind") == "turn.end", timeout=timeout)
		return self.frames[-1]["data"]

	async def summary(self, client, ws_id, chat_id):
		return [c for c in (await client.request("chat.list", {"wsId": ws_id}))["chats"] if c["chatId"] == chat_id][0]

	async def laptop_workspace(self):
		"""The laptop's Claymore once a machine opened it there."""
		async def opened():
			listed = (await self.laptop_client.request("ws.list"))["workspaces"]
			found = [w for w in listed if os.path.normcase(os.path.realpath(w["root"])) == os.path.normcase(os.path.realpath(self.claymore))]
			return found[0]["wsId"] if found else None
		return await self.until("the laptop opened Claymore", opened)

	def results(self, model):
		"""Every tool result `model` was sent, by call id."""
		found = {}
		for request in model.requests():
			for message in request["body"]["messages"]:
				if message["role"] == "tool":
					found[message["tool_call_id"]] = message["content"]
		return found


class ClaudeThroughAMachineTests(MachineChatsCase):
	def setUp(self):
		super().setUp()
		self.state = os.path.join(self.root, "claude")
		os.makedirs(os.path.join(self.state, "sessions"))

	def fake_log(self):
		path = os.path.join(self.state, "log.jsonl")
		if not os.path.exists(path):
			return []
		with open(path, encoding="utf-8") as f:
			return [json.loads(line) for line in f if line.strip()]

	async def test_a_chat_runs_claude_on_the_machine_where_it_is_signed_in(self):
		fake = [sys.executable, "-I", FAKE_CLAUDE, "--state", self.state]
		await self.join({"ai.models": {"claude-opus": {"provider": "claude-code", "model": "opus"}}}, {"ai.claude.command": fake, "ai.claude.usageRefreshMinutes": 0})

		def laptop_has_claude():
			claude = self.listed()["laptop"]["card"].get("plugins", {}).get("ied.chat", {}).get("claude", {})
			return claude.get("signedIn") and claude.get("subscription")
		await self.until("the laptop's card says Claude is signed in there", laptop_has_claude, seconds=90)
		desktop_claude = self.listed()["desktop"]["card"].get("plugins", {}).get("ied.chat", {}).get("claude", {})
		self.assertFalse(desktop_claude.get("signedIn"), "the desktop's own CLI is not signed in: %s" % desktop_claude)
		with open(os.path.join(self.state, "script.json"), "w", encoding="utf-8") as f:
			json.dump({"responses": [{"blocks": [{"text": "Reading it."}, {"tool": "fs_read", "input": {"path": "src/main.c"}, "id": "toolu_a"}]},
				{"blocks": [{"text": "It returns 0."}]}]}, f)
		chat_id, _ = await self.chat(self.client, mode="ask", permission="auto")
		ended = await self.turn(chat_id, "What does main return?")
		self.assertEqual("finished", ended["stop"], ended)
		turn = (await self.client.request("chat.history", {"chatId": chat_id}))["turns"][-1]
		self.assertEqual("claude-opus", turn["model"])
		texts = [s["text"].strip() for s in turn["segments"] if s["type"] == "text"]
		self.assertEqual(["Reading it.", "It returns 0."], texts)
		notes = [s["text"] for s in turn["segments"] if s["type"] == "harness"]
		self.assertTrue(any("Claude Code runs on laptop" in n for n in notes), notes)
		tool = [s for s in turn["segments"] if s["type"] == "tool"][0]
		self.assertEqual(("fs_read", "ok"), (tool["tool"], tool["state"]), tool)
		results = {e["toolResult"]["id"]: e["toolResult"] for e in self.fake_log() if "toolResult" in e}
		self.assertIn("return 0", results["toolu_a"]["result"]["content"][0]["text"], "the desktop's fs_read answered the laptop's CLI: the file is the desktop's")
		sessions = [e for e in self.fake_log() if "argv" in e and "-p" in e["argv"] and "--no-session-persistence" not in e["argv"]]
		self.assertEqual(1, len(sessions), sessions)
		argv = sessions[0]["argv"]
		self.assertEqual("", argv[argv.index("--tools") + 1], "no built-in tools on the laptop either")
		self.assertEqual("opus", argv[argv.index("--model") + 1])
		self.assertTrue(os.path.normcase(sessions[0]["cwd"]).startswith(os.path.normcase(os.path.join(self.root, "laptop-data"))), "it runs in the laptop's relay folder: %s" % sessions[0]["cwd"])
		system = argv[argv.index("--system-prompt-file") + 1]
		self.assertTrue(os.path.normcase(system).startswith(os.path.normcase(os.path.join(self.root, "laptop-data"))), "the system message went with it: %s" % system)
		self.assertEqual("1", sessions[0]["env"].get("CLAUDE_CODE_DISABLE_CLAUDE_MDS"), "the laptop's CLI runs with IED's environment there")
		# The desktop's Claude account is the laptop's.
		usage = await self.client.request("ai.usage", {"refresh": True})
		self.assertEqual(("laptop", "signed_in", True), (usage["claude"]["cli"].get("machine"), usage["claude"]["cli"]["signIn"], usage["claude"]["cli"]["subscription"]), usage["claude"]["cli"])
		# Never another machine: the desktop's own CLI, which is not signed in - the turn waits for Claude.
		await self.client.request("settings.set", {"tier": "app", "key": "ai.claude.machine", "value": ""})
		chat_id, topic = await self.chat(self.client, mode="ask", permission="auto")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Again?"})
		waiting = (await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.start" and f["data"].get("kind") == "waiting", timeout=TURN_SECONDS))[-1]["data"]
		self.assertIn("not signed in", waiting["text"])
		await self.client.request("chat.stop", {"chatId": chat_id})


	async def test_a_machine_with_claude_that_comes_online_is_taken_without_a_refresh(self):
		# The desktop has asked its own CLI (signed out) before the laptop with Claude joins; its keeper notices the laptop
		# by itself, long before its next usage refresh (2026-12-08: the owner's laptop waited its 5 minutes).
		fake = [sys.executable, "-I", FAKE_CLAUDE, "--state", self.state]
		self.start_config()
		self.desktop = self.start_with("desktop", {"ai.models": {"claude-opus": {"provider": "claude-code", "model": "opus"}}}, workspace=self.repo)
		self.client = await self.connect(self.desktop)

		# The keeper's first look (15 s after the start) finds no Claude anywhere.
		await asyncio.sleep(20)
		self.assertFalse((await self.client.request("ai.usage", {}))["claude"]["cli"].get("machine"), "no machine runs Claude yet")
		self.laptop = self.start_with("laptop", {"ai.claude.command": fake, "ai.claude.usageRefreshMinutes": 0}, projects=[{"path": self.claymore}])

		async def through_laptop():
			cli = (await self.client.request("ai.usage", {}))["claude"]["cli"]
			return cli.get("machine") == "laptop" and cli.get("signIn") == "signed_in"
		await self.until("the desktop's Claude is the laptop's, with no refresh asked", through_laptop, seconds=90)


class ChatsAcrossMachinesTests(MachineChatsCase):
	async def join_with_models(self):
		await self.join({"ai.models": {"fake": profile(self.model)}}, {"ai.models": {"helper": profile(self.helper_model)}})

	async def test_a_helper_on_another_machine_replies_to_the_chat_that_started_it(self):
		await self.join_with_models()
		lead_id, topic = await self.chat(self.client)
		self.model.queue(call_step("chat_create", {"machine": "laptop", "project": "Claymore", "title": "Helper", "text": "Port Ring.h and tell me what changed.", "mode": "agent",
			"model": "helper", "effort": "default", "require_reply": True}, "c1"), call_step("suspend", {"reason": "Waiting for the laptop"}, "s1"))
		self.helper_model.queue(stalled(call_step("finish", {"summary": "Ported", "verification": "none"}, "hf"), 3),
			call_step("chat_send", {"machine": "desktop", "chat": lead_id, "text": "Ported Ring.h; the tests pass."}, "hr"),
			call_step("finish", {"summary": "Ported", "verification": "tests"}, "hf2"))
		ended = await self.turn(lead_id, "Get Ring.h ported on the laptop")
		self.assertEqual("suspended", ended["stop"], self.results(self.model))
		created = self.results(self.model)["c1"]
		self.assertIn("on laptop", created)
		self.assertIn("It owes this chat a reply now", created)
		ws_id = await self.laptop_workspace()
		helpers = [c for c in (await self.laptop_client.request("chat.list", {"wsId": ws_id}))["chats"]]
		self.assertEqual(1, len(helpers), helpers)
		helper_id = helpers[0]["chatId"]
		self.assertEqual([helper_id + "@laptop"], [a["chatId"] for a in (await self.summary(self.client, "w1", lead_id))["awaits"]])
		self.assertEqual([lead_id + "@desktop"], [o["chatId"] for o in helpers[0]["owes"]], "the laptop's helper owes the desktop's lead")
		# The reply wakes the lead.
		started = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.start", timeout=TURN_SECONDS))[-1]["data"]
		self.assertEqual((helper_id + "@laptop", "answer"), (started["user"]["from"]["chatId"], started["user"]["from"].get("reply")), started["user"])
		self.assertEqual("Ported Ring.h; the tests pass.", started["user"]["text"])
		self.model.queue(call_step("chat_read", {"machine": "laptop", "chat": helper_id}, "r1"), call_step("chat_list", {"machine": "laptop"}, "l1"),
			call_step("finish", {"summary": "Ported on the laptop", "verification": "its reply"}, "f1"))
		woken = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=TURN_SECONDS))[-1]["data"]
		self.assertEqual("finished", woken["stop"], self.results(self.model))
		results = self.results(self.model)
		self.assertIn("Port Ring.h and tell me what changed.", results["r1"], "chat_read reads the laptop's chat")
		self.assertIn(helper_id, results["l1"], "chat_list lists the laptop's project's chats")
		helper = self.results(self.helper_model)
		self.assertIn("Not finished: this chat owes a reply", helper["hf"])
		self.assertIn('chat_send({"machine": "desktop", "chat": "%s"' % lead_id, helper["hf"], "the note shows the call that replies across machines")
		self.assertIn("Sent your reply to", helper["hr"])
		first = [m for m in self.helper_model.requests()[0]["body"]["messages"] if m["role"] == "user"][0]["content"]
		self.assertIn(lead_id + "@desktop", first, "the helper is told which machine's chat sent it")
		self.assertEqual([], (await self.summary(self.client, "w1", lead_id))["awaits"], "the debt is paid here")
		self.assertEqual([], (await self.summary(self.laptop_client, ws_id, helper_id))["owes"], "and there")

	async def test_a_chat_of_this_machine_no_other_reached_is_not_reachable(self):
		await self.join_with_models()
		chat_id, _ = await self.chat(self.client)
		reply = self.api("POST", "machines/desktop/call", self.tokens["laptop"], {"method": "ied.chat/chat.read", "params": {"chat": chat_id, "from": {"chat": "x"}}, "timeoutMs": 20000})
		self.assertIn("no chat %s here that another machine may reach" % chat_id, reply.text())
		reply = self.api("POST", "machines/laptop/call", self.tokens["desktop"], {"method": "ied.chat/chat.list", "params": {"project": "Nope"}, "timeoutMs": 20000})
		self.assertIn("it exposes Claymore", reply.text())

	async def test_a_chat_moves_to_another_machine_and_goes_on_there(self):
		await self.join_with_models()
		chat_id, topic = await self.chat(self.client)
		self.model.queue(finished("Profiled it here: 40 ms.", "f0"))
		self.assertEqual("finished", (await self.turn(chat_id, "Profile the loading screen"))["stop"])
		self.model.queue(call_step("chat_move", {"machine": "laptop", "project": "Claymore", "text": "Profile it again here: this laptop is the slow one."}, "m1"),
			call_step("finish", {"summary": "Moving to the laptop", "verification": "none"}, "f1"))
		self.helper_model.queue(finished("On the laptop: 120 ms.", "hf"))
		self.assertEqual("finished", (await self.turn(chat_id, "Now on the slow laptop"))["stop"])
		self.assertIn("moves to laptop", self.results(self.model)["m1"])

		async def moved():
			return (await self.summary(self.client, "w1", chat_id)).get("movedTo")
		self.assertEqual(chat_id + "@laptop", await self.until("the chat moved", moved))
		self.assertIn("(moved to laptop)", (await self.summary(self.client, "w1", chat_id))["title"])
		ws_id = await self.laptop_workspace()

		async def went_on():
			turns = (await self.laptop_client.request("chat.history", {"wsId": ws_id, "chatId": chat_id}))["turns"]
			return turns if len(turns) == 3 and turns[-1].get("stop") else None
		turns = await self.until("the moved chat's turn there ended", went_on)
		self.assertEqual(["Profile the loading screen", "Now on the slow laptop"], [t["user"]["text"] for t in turns[:2]], "its turns came with it")
		self.assertIn("moved here from the machine desktop", turns[2]["user"]["text"])
		self.assertIn("this laptop is the slow one", turns[2]["user"]["text"])
		self.assertEqual("finished", turns[2]["stop"], turns[2])
		sent = [m["content"] for m in self.helper_model.requests()[-1]["body"]["messages"] if m["role"] in ("user", "assistant") and isinstance(m.get("content"), str)]
		self.assertTrue(any("Profiled it here: 40 ms." in m for m in sent), "the laptop's model is sent the conversation so far: %s" % sent)
		# A message to it here is refused with where it is now.
		reply = self.api("POST", "machines/desktop/call", self.tokens["laptop"], {"method": "ied.chat/chat.read", "params": {"chat": chat_id, "from": {"chat": "x"}}, "timeoutMs": 20000})
		self.assertIn("moved on", reply.text())
		self.assertIn(chat_id + "@laptop", reply.text(), "it says where it is now")
