"""Chats (docs/10 "Chats", docs/12): turns run on the server against the fake model server (tools/fake-model), each
stop class recovered as docs/12's policy says - streamed segments, tool calls with permission checks and approvals,
calls written as text, retries, continuations, nudges, pauses - and chats survive a restart."""

import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import jsonc
from frames import FrameChecker
from iedclient import Client, RpcFailure
from routed import RoutedClient
from server import REPO, IedServer, ServerTestCase, local_state, read_json_file

FAKE_MODEL = os.path.join(REPO, "tools", "fake-model", "fake_model.py")
MAIN = "int main(void)\n{\n\treturn 0;\n}\n"
TURN_SECONDS = 60
# A Claude CLI that is never signed in: a check's server never finds the owner's own and sets Claude up behind it
# (docs/04 "Setting it up"), which would send a chat on the default chain - Claude, once it is set up - to their subscription.
SIGNED_OUT_CLAUDE = [sys.executable, "-I", "-c", "raise SystemExit(1)"]
DAY_MS = 24 * 60 * 60 * 1000


def write(path, value):
	os.makedirs(os.path.dirname(path), exist_ok=True)
	with open(path, "w", encoding="utf-8", newline="") as f:
		f.write(value)


def inline(*steps):
	"""A queued script of one response (tools/fake-model/README.md "Script format")."""
	return {"description": "inline", "stopClass": "none", "harness": "-", "responses": [{"steps": [{"role": "assistant"}] + list(steps) + [{"usage": True}, {"done": True}]}]}


def call_step(name, arguments, call_id=None):
	call = {"name": name, "arguments": arguments}
	if call_id:
		call["id"] = call_id
	return inline({"toolCall": call}, {"finish": "tool_calls"})


def text_step(text):
	return inline({"text": text}, {"finish": "stop"})


def harness_notes(frames, kinds=None):
	"""The harness notes among `frames`, as (kind, text), in order; only `kinds` when given."""
	notes = [(f["data"].get("kind"), f["data"].get("text", "")) for f in frames if f.get("kind") == "segment.start" and f["data"].get("type") == "harness"]
	return [n for n in notes if kinds is None or n[0] in kinds]


def tool_results(frames):
	"""The previews of the calls' results among `frames`, in order."""
	return [f["data"]["result"]["preview"] for f in frames if f.get("kind") == "tool.state" and "result" in f["data"]]


DEMO_PLUGIN = {
	"manifestVersion": 1, "id": "demo.lang", "name": "Demo Language", "version": "1.0.0", "ied": {"api": "^1"}, "runtime": {"kind": "declarative"},
	"contributes": {
		"projectIcons": [{"languageId": "demo", "label": "DM", "markers": ["demo.toml"]}],
		"skills": ["skills"],
		"systemMessageSections": [{"id": "style", "text": "Demo files end every line with a semicolon.", "when": "workspaceLanguage.demo"}],
		"toolCalls": [{"name": "demo_echo", "description": "Echo a word.", "class": "read", "inputSchema": {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"]},
			"run": [sys.executable, "-I", "-c", "import sys; print('echo:', sys.argv[1])", "${args.word}"]}]}}


CODE_PLUGIN = {
	"manifestVersion": 1, "id": "demo.code", "name": "Demo Code", "version": "1.0.0", "ied": {"api": "^1"},
	"runtime": {"kind": "c4", "entry": "DemoCode::Activate"}, "permissions": ["fs.read"],
	"contributes": {
		"bindings": {"provides": [{"name": "demo.count", "version": "1.0.0", "kind": "function"}], "consumes": [{"name": "chat.resource", "version": "1.0.0"}]},
		"systemMessageSections": [{"id": "files", "function": "DemoCode::Section"}],
		"toolCalls": [
			{"name": "demo_shout", "description": "Shout a file's first line.", "class": "read", "function": "DemoCode::Shout",
				"inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
			{"name": "demo_count", "description": "Count calls.", "class": "read", "binding": "demo.count", "inputSchema": {"type": "object"}},
			{"name": "demo_snap", "description": "Show the screen.", "class": "read", "function": "DemoCode::Snap", "inputSchema": {"type": "object"}},
			{"name": "demo_page", "description": "Open the demo page for the chat.", "class": "read", "function": "DemoCode::Page", "inputSchema": {"type": "object"}}]}}

CODE_PLUGIN_SOURCE = r'''include "api/Plugin.ch"

namespace DemoCode
{
	int64 s_Calls = 0;

	IED::ToolResult Shout(const IED::ToolCall& call)
	{
		Core::String text;
		Core::String problem;
		if (!IED::ReadFile(call.m_Workspace, call.m_Args.Member("path").AsView(), text, problem)) return IED::ToolFailure(problem.View());
		Core::StringBuilder out;
		Core::StringView first = text.View().Substring(0, text.View().IndexOf('\n', 0));
		for (int64 i = 0; i < first.ByteLength(); ++i) out.AppendByte(first.ByteAt(i) >= 'a' && first.ByteAt(i) <= 'z' ? first.ByteAt(i) - 32 : first.ByteAt(i));
		out.Append("! (in ");
		out.Append(call.m_Workspace.m_Name.View());
		out.Append(")");
		return IED::ToolText(out.View());
	}

	IED::ToolResult Snap(const IED::ToolCall& call)
	{
		IED::ToolResult result = IED::ToolText(Core::StringView("the screen"));
		IED::ToolImage shot;
		shot.m_Mime = Core::String("image/png");
		shot.m_Path = Core::String("shots/screen.png");
		result.m_Images.Push(shot);
		IED::ToolImage elsewhere;
		elsewhere.m_Mime = Core::String("image/png");
		elsewhere.m_Path = Core::String("../outside.png");
		result.m_Images.Push(elsewhere);
		return result;
	}

	IED::ToolResult Page(const IED::ToolCall& call)
	{
		Core::StringBuilder args;
		args.Append("{\"chatId\":\"");
		args.Append(call.m_ChatId.View());
		args.Append("\",\"ref\":\"demo:page1\",\"title\":\"Demo page\",\"kind\":\"page\"}");
		IED::Result told = IED::CallBinding(Core::StringView("chat.resource"), args.View());
		return told.Ok() ? IED::ToolText(Core::StringView("opened")) : IED::ToolFailure(told.m_Error.View());
	}

	Core::String Section(const IED::Workspace& ws)
	{
		Core::StringBuilder out;
		out.Append("Workspace ");
		out.Append(ws.m_Name.View());
		out.Append(" is computed by C4 plugin code.");
		return out.ToString();
	}

	void Activate(IED::PluginContext& context)
	{
		context.Provide(Core::StringView("demo.count"), [](const Serialization::DomNode& args) -> IED::Result {
			s_Calls += 1;
			Core::StringBuilder out;
			out.Append("{\"calls\":");
			out.AppendInt(s_Calls);
			out.Append("}");
			return IED::Answer(out.View());
		});
	}
}
'''


def chat_bindings():
	"""The bindings the chat plugin's manifest declares (its code provides them)."""
	with open(os.path.join(REPO, "plugins", "chat", "ied-plugin.json"), encoding="utf-8") as f:
		manifest = json.loads("".join(line for line in f if not line.lstrip().startswith("//")))
	return manifest["contributes"]["bindings"]


def chat_uses():
	"""The chat plugin's own uses (docs/04 "Defaults by use"), as its manifest contributes them."""
	return jsonc.load_file(os.path.join(REPO, "plugins", "chat", "ied-plugin.json"))["contributes"]["aiUses"]


def chat_permissions():
	"""The permissions the chat plugin's manifest asks for."""
	return jsonc.load_file(os.path.join(REPO, "plugins", "chat", "ied-plugin.json"))["permissions"]


def make_home(home):
	"""An install with the host's schemas, the chat plugin - its server code (compiled into the server, docs/26), its
	prompts, settings, bindings and output source, without its UI - and a demo language plugin with a system-message
	section, a skills folder and a command tool (docs/26)."""
	shutil.copytree(os.path.join(REPO, "shared", "host-api", "schemas"), os.path.join(home, "shared", "host-api", "schemas"))
	plugin = os.path.join(home, "plugins", "chat")
	shutil.copytree(os.path.join(REPO, "plugins", "chat", "prompts"), os.path.join(plugin, "prompts"))
	shutil.copy(os.path.join(REPO, "plugins", "chat", "settings.schema.json"), os.path.join(plugin, "settings.schema.json"))
	write(os.path.join(plugin, "ied-plugin.json"), json.dumps({"manifestVersion": 1, "id": "ied.chat", "name": "Chat", "version": "0.1.0", "ied": {"api": "^1"},
		"runtime": {"kind": "builtin", "entry": "Ai::Activate", "servers": ["master", "workspace"]}, "permissions": chat_permissions(),
		"contributes": {"settings": {"schema": "settings.schema.json", "page": "AI"}, "outputSources": [{"id": "ai", "title": "AI"}], "bindings": chat_bindings(), "aiUses": chat_uses()}}))
	write(os.path.join(home, "plugins", "demo", "ied-plugin.json"), json.dumps(DEMO_PLUGIN))
	write(os.path.join(home, "plugins", "democode", "ied-plugin.json"), json.dumps(CODE_PLUGIN))
	write(os.path.join(home, "plugins", "democode", "code", "democode.cf"), CODE_PLUGIN_SOURCE)
	return home


class FakeModel:
	"""tools/fake-model on a free port, its delays scaled down."""

	def __init__(self):
		self.process = subprocess.Popen([sys.executable, "-I", FAKE_MODEL, "--port", "0", "--time-scale", "0.02"], stdout=subprocess.PIPE, text=True)
		self.url = self.process.stdout.readline().split()[1]

	def post(self, path, body):
		request = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
		with urllib.request.urlopen(request, timeout=10) as reply:
			return json.loads(reply.read())

	def requests(self):
		with urllib.request.urlopen(self.url + "/_fake/requests", timeout=10) as reply:
			return json.loads(reply.read())

	def queue(self, *scripts):
		self.post("/_fake/queue", {"scripts": list(scripts)})

	def queue_matching(self, text, *scripts):
		"""Scripts only for requests whose messages hold `text` (tools/fake-model/README.md), such as a compaction's
		summarizer, answered apart from the turn's own steps."""
		self.post("/_fake/queue", {"scripts": list(scripts), "match": text})

	def stop(self):
		self.process.kill()
		self.process.wait(10)


class ChatCase(ServerTestCase):
	"""A server with the chat plugin against the fake model, and the helpers the chat checks share."""

	def setUp(self):
		self.root = tempfile.mkdtemp(prefix="ied-chat-")
		self.repo = os.path.join(self.root, "Game")
		self.data = os.path.join(self.root, "data")
		self.home = make_home(os.path.join(self.root, "home"))
		write(os.path.join(self.repo, "src", "main.c"), MAIN)
		self.model = FakeModel()
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)

	def start_server(self):
		return IedServer(data=self.data, extra=("--home", self.home, "--workspace", self.repo))

	def tearDown(self):
		self.server.stop(remove_data=False)
		self.model.stop()
		shutil.rmtree(self.root, ignore_errors=True)

	async def asyncSetUp(self):
		await super().asyncSetUp()
		await self.connect()
		await self.client.request("ws.setTrust", {"wsId": "w1", "trusted": True})
		await self.client.request("settings.set", {"tier": "app", "key": "ai.claude.command", "value": SIGNED_OUT_CLAUDE})
		await self.use_model({})

	async def connect(self):
		self.cookie = self.server.sign_in()
		self.client = await RoutedClient.connect(self.server.ws_url, FrameChecker(), headers={"Cookie": self.cookie})

	async def asyncTearDown(self):
		self.assertEqual([], self.client.violations)
		self.client.abort()

	async def use_model(self, profile, script=None):
		model = dict({"endpoint": self.model.url + "/v1", "watchdog": {"prefillBaseS": 2, "idleS": 1, "prefillRate": 1000000}}, **profile)
		if script:
			model["model"] = "script:" + script
		await self.client.request("settings.set", {"tier": "app", "key": "ai.models", "value": {script or "fake": model}})

	# Permission "ask" (Plan mode's "plan"), so the cases see approval cards; a new chat's default is "auto".
	async def chat(self, mode="ask", permission=None, **extra):
		permission = permission or ("plan" if mode == "plan" else "ask")
		created = await self.client.request("chat.create", dict({"wsId": "w1", "mode": mode, "permission": permission}, **extra))
		topic = "chat:" + created["chatId"]
		await self.client.sub([topic])
		await self.client.next_frame(topic)
		return created["chatId"], topic

	async def turn(self, chat_id, text="Hello", timeout=TURN_SECONDS):
		await self.client.request("chat.send", {"chatId": chat_id, "text": text})
		self.frames = await self.client.wait_for("chat:" + chat_id, lambda f: f.get("kind") == "turn.end", timeout=timeout)
		return self.frames[-1]["data"]

	async def turn_until(self, chat_id, until, text="Hello", timeout=TURN_SECONDS):
		"""A turn that never ends by itself - nothing past its bound stops one (docs/12 "Recovery policy") - stopped by the
		owner once `until(frames so far)` holds. The turn.end of the stop."""
		await self.client.request("chat.send", {"chatId": chat_id, "text": text})
		seen = []

		def done(frame):
			seen.append(frame)
			return frame.get("kind") == "turn.end" or until(seen)
		frames = await self.client.wait_for("chat:" + chat_id, done, timeout=timeout)
		self.assertNotEqual("turn.end", frames[-1].get("kind"), "the turn ended by itself: %s" % frames[-1].get("data"))
		self.assertEqual("running", (await self.summary(chat_id))["state"], "it never pauses")
		await self.client.request("chat.stop", {"chatId": chat_id})
		frames = frames + await self.client.wait_for("chat:" + chat_id, lambda f: f.get("kind") == "turn.end", timeout=10)
		self.frames = frames
		return frames[-1]["data"]

	async def last_turn(self, chat_id):
		return (await self.client.request("chat.history", {"chatId": chat_id}))["turns"][-1]

	async def summary(self, chat_id):
		chats = (await self.client.request("chat.list", {"wsId": "w1"}))["chats"]
		return [c for c in chats if c["chatId"] == chat_id][0]

	def segments(self, turn, kind):
		return [s for s in turn["segments"] if s["type"] == kind]

	# --- Answers -----------------------------------------------------------------------------------------------------


class ChatTests(ChatCase):
	async def test_an_answer_streams_into_a_text_segment(self):
		chat_id, topic = await self.chat()
		self.model.queue("ok-text")
		end = await self.turn(chat_id)
		self.assertEqual("finished", end["stop"])
		turn = await self.last_turn(chat_id)
		text = self.segments(turn, "text")
		self.assertEqual(1, len(text), turn)
		self.assertTrue(text[0]["text"].strip(), text)
		self.assertEqual("fake", turn["model"])
		deltas = [f for f in self.frames if f.get("kind") == "segment.delta"]
		self.assertTrue(deltas, "the text streamed")
		summary = await self.summary(chat_id)
		self.assertEqual(("idle", 1, "Hello"), (summary["state"], summary["turnCount"], summary["title"]), "the first message names a new chat")
		sent = self.model.requests()[-1]["body"]
		self.assertEqual(("system", "user"), (sent["messages"][0]["role"], sent["messages"][-1]["role"]))
		self.assertTrue(sent["stream"] and sent["tools"], "a streamed request with the tools")
		self.assertNotIn("finish", [t["function"]["name"] for t in sent["tools"]], "finish is offered in Agent mode only")
		context = [f for f in self.frames if f.get("kind") == "context.changed"][-1]["data"]
		self.assertEqual(32768, context["window"], "a profile without a window gets the server's (its slot context)")

	async def test_reasoning_is_a_thinking_segment(self):
		for script in ("ok-reasoning-then-answer", "reasoning-field-variants"):
			chat_id, _ = await self.chat()
			self.model.queue(script)
			self.assertEqual("finished", (await self.turn(chat_id))["stop"])
			turn = await self.last_turn(chat_id)
			self.assertTrue(self.segments(turn, "thinking") and self.segments(turn, "text"), (script, turn))

	async def test_unknown_finish_reasons_and_bad_chunks_still_end_the_turn(self):
		for script in ("unknown-finish-eos", "unknown-finish-end-turn", "malformed-chunk", "done-without-finish"):
			chat_id, _ = await self.chat()
			self.model.queue(script)
			end = await self.turn(chat_id)
			self.assertEqual(("finished", []), (end["stop"], end["recoveries"]), script)

	# --- What plugins give the AI (docs/26 section 8) -----------------------------------------------------------------

	async def test_plugin_sections_skills_and_command_tools(self):
		skill = "---\nname: {0}\ndescription: {1}\nkeywords: [{2}]\n---\n\n# {0}\n\n{3}\n"
		write(os.path.join(self.repo, ".ied", "skills", "greet", "SKILL.md"), skill.format("greet", "How this project greets people.", "hello, welcome", "Say hello first."))
		write(os.path.join(self.home, "plugins", "demo", "skills", "demo-style", "SKILL.md"), skill.format("demo-style", "Demo code style.", "semicolon", "Semicolons everywhere."))
		write(os.path.join(self.home, "plugins", "demo", "skills", "greet", "SKILL.md"), skill.format("greet", "The plugin's greet, which the project's hides.", "hello", "Wave."))
		chat_id, _ = await self.chat()
		self.model.queue(call_step("skill_search", {"query": "semicolon"}, "c1"), text_step("No demo here."))
		await self.turn(chat_id)
		system = self.model.requests()[0]["body"]["messages"][0]["content"]
		self.assertNotIn("Demo files end every line", system, "the section waits for a workspace that uses the language")
		self.assertIn("- demo-style: Demo code style.", system)
		self.assertIn("- greet: How this project greets people.", system, "the project's skill of a name wins over the plugin's")
		write(os.path.join(self.repo, "demo.toml"), "")
		chat_id, _ = await self.chat()
		self.model.queue(call_step("skill_read", {"name": "greet"}, "c2"), call_step("demo_echo", {"word": "hi"}, "c3"), text_step("Done."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		sent = self.model.requests()[-1]["body"]
		self.assertIn("## Demo Language\n\nDemo files end every line with a semicolon.", sent["messages"][0]["content"], "the workspace uses demo now")
		self.assertIn("demo_echo", [t["function"]["name"] for t in sent["tools"]])
		results = {m["tool_call_id"]: m["content"] for m in sent["messages"] if m["role"] == "tool"}
		self.assertIn("Say hello first.", results["c2"], "skill_read gives the body")
		self.assertNotIn("name: greet", results["c2"], "without its frontmatter")
		self.assertIn("echo: hi", results["c3"], "the command ran with the call's argument")

	async def test_plugin_code_tools_and_sections(self):
		chat_id, _ = await self.chat()
		self.model.queue(call_step("demo_shout", {"path": "src/main.c"}, "c1"), call_step("demo_count", {}, "c2"), call_step("demo_count", {}, "c3"), text_step("Done."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		sent = self.model.requests()[-1]["body"]
		self.assertIn("## Demo Code\n\nWorkspace Game is computed by C4 plugin code.", sent["messages"][0]["content"], "a section a C4 function computed")
		results = {m["tool_call_id"]: m["content"] for m in sent["messages"] if m["role"] == "tool"}
		self.assertEqual("INT MAIN(VOID)! (in Game)", results["c1"], "a C4 function tool read the workspace's file")
		self.assertEqual({"calls": 2}, json.loads(results["c3"]), "a binding tool keeps its plugin's state")
		tool = self.segments(await self.last_turn(chat_id), "tool")[0]
		self.assertEqual(("demo_shout", "ok", "plugin demo.code"), (tool["tool"], tool["state"], tool.get("source")))

	async def test_the_prompt_read_so_far_keeps_the_watchdog_off_and_reaches_the_clients(self):
		chat_id, topic = await self.chat()
		# five reports a second apart (scaled), past the 2 s prefill watchdog: each one extends it, as llama.cpp's do
		self.model.queue(inline({"progress": 5, "delayMs": 50000}, {"text": "Read it all."}, {"finish": "stop"}))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Hello"})
		seen = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.progress" and (f["data"]["prefill"] or {}).get("processed", 0) > 0, timeout=20))[-1]["data"]
		self.assertTrue(0 < seen["prefill"]["processed"] <= seen["prefill"]["total"], seen)
		turn = await self.last_turn(chat_id)
		self.assertIn("prefill", turn, "a client that joins now sees how far the prompt is read")
		frames = await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=TURN_SECONDS)
		self.assertEqual("finished", frames[-1]["data"]["stop"], "no stalled_prefill while the server reports progress")
		progress = [f["data"]["prefill"] for f in frames if f.get("kind") == "turn.progress"]
		self.assertIsNone(progress[-1], "cleared when the reply starts")
		self.assertNotIn("prefill", await self.last_turn(chat_id))
		self.assertIs(True, self.model.requests()[-1]["body"].get("return_progress"), "a llama.cpp server is asked for it")

	async def test_a_request_sends_the_newest_images_and_names_the_rest(self):
		os.makedirs(os.path.join(self.repo, "shots"))
		with open(os.path.join(self.repo, "shots", "screen.png"), "wb") as out:
			out.write(b"\x89PNG\r\n\x1a\n")
		await self.use_model({"vision": True})
		chat_id, _ = await self.chat()
		self.model.queue(*[call_step("demo_snap", {}, "c%d" % i) for i in range(1, 6)], text_step("Five screens."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 3))["stop"])
		sent = self.model.requests()[-1]["body"]["messages"]
		parts = [p for m in sent if m["role"] == "user" and isinstance(m["content"], list) for p in m["content"] if p["type"] == "image_url"]
		self.assertEqual(4, len(parts), "the newest four")
		first = [m for m in sent if m["role"] == "tool" and m["tool_call_id"] == "c1"][0]
		self.assertIn("[image shots/screen.png (image/png): an earlier image: a request sends the newest 4]", first["content"], "the oldest is named")

	async def test_a_server_that_takes_images_gets_them_unless_the_profile_says(self):
		os.makedirs(os.path.join(self.repo, "shots"))
		with open(os.path.join(self.repo, "shots", "screen.png"), "wb") as out:
			out.write(b"\x89PNG\r\n\x1a\n")
		self.model.post("/_fake/config", {"vision": True})
		chat_id, _ = await self.chat()
		self.model.queue(call_step("demo_snap", {}, "c1"), text_step("A screen."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		self.assertEqual("user", self.model.requests()[-1]["body"]["messages"][-1]["role"], "its /props says it takes images: they are sent")
		await self.use_model({"vision": False})
		chat_id, _ = await self.chat()
		self.model.queue(call_step("demo_snap", {}, "c2"), text_step("A screen."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		sent = self.model.requests()[-1]["body"]["messages"]
		self.assertEqual("tool", sent[-1]["role"], "the profile's false wins")
		self.assertIn("this model is not sent images", sent[-1]["content"])

	async def test_a_server_that_does_not_report_its_reading_gets_the_estimate_shown(self):
		self.model.post("/_fake/config", {"props": False})
		await self.use_model({"watchdog": {"prefillBaseS": 2, "idleS": 1, "prefillRate": 50}})
		chat_id, topic = await self.chat()
		self.model.queue(text_step("Read."))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Hello"})
		frames = await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=TURN_SECONDS)
		progress = [f["data"]["prefill"] for f in frames if f.get("kind") == "turn.progress"]
		self.assertTrue(progress and progress[0]["estimated"], progress)
		self.assertGreaterEqual(progress[0]["estimatedMs"], 3000, "shown only for a read that takes a while")
		self.assertGreater(progress[0]["total"], 0)
		self.assertIsNone(progress[-1], "cleared when the reply starts")
		self.assertNotIn("return_progress", self.model.requests()[-1]["body"], "only llama.cpp is asked for progress")

	async def test_a_llamacpp_server_gets_the_turns_earlier_thinking_back(self):
		chat_id, _ = await self.chat()
		thought = inline({"reasoning": "Echo it first, then answer."}, {"toolCall": {"id": "c1", "name": "demo_echo", "arguments": {"word": "hi"}}}, {"finish": "tool_calls"})
		self.model.queue(thought, text_step("Echoed."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		step = [m for m in self.model.requests()[-1]["body"]["messages"] if m.get("tool_calls")][0]
		self.assertEqual("Echo it first, then answer.", step.get("reasoning_content"), "its template shows a step's reasoning with the step")
		self.model.queue(text_step("Again."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		self.assertFalse(any("reasoning_content" in m for m in self.model.requests()[-1]["body"]["messages"]), "an earlier turn's thinking stays out")
		await self.use_model({"keepThinking": False})
		chat_id, _ = await self.chat()
		self.model.queue(thought, text_step("Echoed."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		self.assertFalse(any("reasoning_content" in m for m in self.model.requests()[-1]["body"]["messages"]), "the profile turns it off")

	async def test_a_turn_sends_its_effort_as_a_llamacpp_template_reads_it(self):
		chat_id, topic = await self.chat(effort="medium")
		self.model.queue(text_step("Thought some."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		body = self.model.requests()[-1]["body"]
		self.assertEqual({"reasoning_effort": "medium"}, body.get("chat_template_kwargs"), "the chat's effort, as the chat template reads it")
		self.assertNotIn("reasoning_effort", body, "llama.cpp ignores OpenAI's field")
		self.assertEqual("medium", (await self.last_turn(chat_id)).get("effort"), "the turn says what it used")
		with self.assertRaises(RpcFailure) as refused:
			await self.client.request("chat.set", {"chatId": chat_id, "effort": "extreme"})
		self.assertEqual("bad_request", refused.exception.code)
		await self.client.request("chat.set", {"chatId": chat_id, "effort": "xhigh"})
		self.model.queue(text_step("Thought hard."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		self.assertEqual({"reasoning_effort": "xhigh"}, self.model.requests()[-1]["body"].get("chat_template_kwargs"), "xhigh, as it is")
		await self.client.request("chat.set", {"chatId": chat_id, "effort": "low"})
		self.assertEqual("low", (await self.summary(chat_id))["effort"])
		self.model.queue(text_step("Thought less."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		self.assertEqual({"reasoning_effort": "low"}, self.model.requests()[-1]["body"].get("chat_template_kwargs"), "the chat's new pick")
		self.client.abort()
		self.server.stop(remove_data=False)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		self.assertEqual("low", (await self.summary(chat_id))["effort"], "kept across a restart")
		await self.client.sub([topic])
		snapshot = (await self.client.next_frame(topic))["data"]
		self.assertEqual(("low", ""), (snapshot["effort"], snapshot["defaultEffort"]), "the chat's own, and none from its use (ai.chats.effort is empty)")
		await self.client.request("chat.set", {"chatId": chat_id, "effort": ""})
		self.model.queue(text_step("As the model likes."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		body = self.model.requests()[-1]["body"]
		self.assertFalse("chat_template_kwargs" in body or "reasoning_effort" in body, "no effort: none is sent: %s" % sorted(body))
		self.assertEqual(None, (await self.last_turn(chat_id)).get("effort"))

	async def test_a_chats_use_gives_the_model_and_effort_it_names_none_of(self):
		"""docs/04 "Defaults by use": a chat's use - `chat`, the chats the owner starts, when chat.create names none - gives a
		chat with no model or effort of its own the ones the use's settings name (ai.chats.model, ai.chats.effort); its own
		win; a use no plugin contributes is refused."""
		await self.use_model({})
		models = await self.client.request("settings.get", {"wsId": "w1"})
		profiles = dict(models["values"]["ai.models"]["value"], other={"endpoint": self.model.url + "/v1", "model": "other-model", "watchdog": {"prefillBaseS": 2, "idleS": 1, "prefillRate": 1000000}})
		await self.client.request("settings.set", {"tier": "app", "key": "ai.models", "value": profiles})
		await self.client.request("settings.set", {"tier": "app", "key": "ai.chats.model", "value": "other"})
		await self.client.request("settings.set", {"tier": "app", "key": "ai.chats.effort", "value": "high"})
		chat_id, topic = await self.chat()
		self.assertEqual("chat", (await self.summary(chat_id))["use"])
		await self.client.request("chat.set", {"chatId": chat_id, "title": "Board: plan"})
		changed = (await self.client.wait_for(topic, lambda f: f.get("kind") == "chat.changed"))[-1]["data"]
		self.assertEqual(("other", "high"), (changed["model"], changed["defaultEffort"]), "what its next turn starts on: the use's model and effort")
		self.model.queue(text_step("On the use's model."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		body = self.model.requests()[-1]["body"]
		self.assertEqual(("other-model", {"reasoning_effort": "high"}), (body["model"], body.get("chat_template_kwargs")), "the use's model at the use's effort")
		await self.client.request("settings.set", {"tier": "app", "key": "ai.chats.effort", "value": "medium"})
		changed = (await self.client.wait_for(topic, lambda f: f.get("kind") == "chat.changed" and f["data"].get("defaultEffort") == "medium"))[-1]["data"]
		self.assertEqual("other", changed["model"], "a chat in memory says what it starts on once the settings change")
		await self.client.request("chat.set", {"chatId": chat_id, "model": "fake", "effort": "low"})
		self.model.queue(text_step("On its own."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		body = self.model.requests()[-1]["body"]
		self.assertEqual({"reasoning_effort": "low"}, body.get("chat_template_kwargs"), "the chat's own effort wins")
		self.assertNotEqual("other-model", body["model"], "and its own model")
		with self.assertRaises(RpcFailure) as refused:
			await self.client.request("chat.create", {"wsId": "w1", "use": "nothing-contributes-this"})
		self.assertEqual("bad_request", refused.exception.code)
		self.assertIn("chat", refused.exception.message, "the uses there are named")
		with self.assertRaises(RpcFailure):
			await self.client.request("chat.create", {"wsId": "w1", "use": "agent"})   # the AI's chats: no use with defaults

	async def test_a_profile_maps_effort_and_other_servers_get_openais_field(self):
		self.model.post("/_fake/config", {"props": False})
		await self.use_model({"effort": {"low": {"chat_template_kwargs": {"enable_thinking": False}}}})
		chat_id, _ = await self.chat(effort="low")
		self.model.queue(text_step("No thinking."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		body = self.model.requests()[-1]["body"]
		self.assertEqual({"enable_thinking": False}, body.get("chat_template_kwargs"), "the profile's fields for the level")
		self.assertNotIn("reasoning_effort", body)
		await self.client.request("chat.set", {"chatId": chat_id, "effort": "high"})
		self.model.queue(text_step("Mapped to nothing."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		body = self.model.requests()[-1]["body"]
		self.assertFalse("chat_template_kwargs" in body or "reasoning_effort" in body, "a level the mapping leaves out adds nothing: %s" % sorted(body))
		await self.use_model({})
		self.model.queue(text_step("OpenAI's way."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		body = self.model.requests()[-1]["body"]
		self.assertEqual("high", body.get("reasoning_effort"), "a server that is not llama.cpp, without a mapping")
		self.assertNotIn("chat_template_kwargs", body)

	async def test_image_info_reads_a_texture_header(self):
		header = b"DDS " + bytes(8) + (512).to_bytes(4, "little") + (256).to_bytes(4, "little") + bytes(8) + (10).to_bytes(4, "little") + bytes(48)
		header += (4).to_bytes(4, "little") + b"DXT1" + bytes(40)
		with open(os.path.join(self.repo, "rock.dds"), "wb") as out:
			out.write(header)
		chat_id, _ = await self.chat()
		self.model.queue(call_step("image_info", {"path": "rock.dds"}, "i1"), call_step("image_info", {"path": "src/main.c"}, "i2"), text_step("A texture."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		results = {m["tool_call_id"]: m["content"] for m in self.model.requests()[-1]["body"]["messages"] if m["role"] == "tool"}
		self.assertIn("rock.dds: DDS, 256x512, 10 mips, DXT1 (BC1)", results["i1"])
		self.assertIn("it is not a PNG, JPEG, GIF, WebP, BMP or DDS file", results["i2"])

	async def test_image_view_shows_a_workspace_image(self):
		os.makedirs(os.path.join(self.repo, "shots"))
		with open(os.path.join(self.repo, "shots", "menu.png"), "wb") as out:
			out.write(b"\x89PNG\r\n\x1a\n")
		await self.use_model({"vision": True})
		chat_id, _ = await self.chat()
		self.model.queue(call_step("image_view", {"path": "shots/menu.png"}, "v1"), call_step("image_view", {"path": "src/main.c"}, "v2"), text_step("Seen."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		sent = self.model.requests()[-1]["body"]["messages"]
		parts = [p for m in sent if m["role"] == "user" and isinstance(m["content"], list) for p in m["content"]]
		self.assertIn("call v1, shots/menu.png", parts[0]["text"])
		self.assertTrue(parts[1]["image_url"]["url"].startswith("data:image/png;base64,"))
		wrong = [m for m in sent if m["role"] == "tool" and m["tool_call_id"] == "v2"][0]
		self.assertIn("is not a PNG, JPEG, WebP or GIF file", wrong["content"])
		tool = self.segments(await self.last_turn(chat_id), "tool")[0]
		self.assertEqual([{"mime": "image/png", "path": "shots/menu.png"}], tool["result"]["images"], "the card shows it")

	async def test_a_tools_images_reach_a_model_that_sees_them(self):
		png = b"\x89PNG\r\n\x1a\n" + bytes(range(24))
		os.makedirs(os.path.join(self.repo, "shots"))
		with open(os.path.join(self.repo, "shots", "screen.png"), "wb") as out:
			out.write(png)
		chat_id, _ = await self.chat()
		self.model.queue(call_step("demo_snap", {}, "c1"), text_step("A screen."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		sent = self.model.requests()[-1]["body"]["messages"]
		result = [m for m in sent if m["role"] == "tool"][0]
		self.assertIn("[image shots/screen.png (image/png): this model is not sent images]", result["content"], "a model without vision is told the path")
		self.assertIn("[image ../outside.png left out:", result["content"], "an image outside the workspace is never sent")
		self.assertEqual("tool", sent[-1]["role"], "no image message for it")
		tool = self.segments(await self.last_turn(chat_id), "tool")[0]
		self.assertIn("[image shots/screen.png]", tool["result"]["preview"], "the card names the image")
		self.assertEqual([{"mime": "image/png", "path": "shots/screen.png"}], tool["result"]["images"], "and shows it")
		shown = self.server.request("GET", "/w/w1/files/shots/screen.png", headers={"Cookie": self.cookie})
		self.assertEqual((200, png), (shown.status, shown.body), "from the workspace's files")

		await self.use_model({"vision": True})
		chat_id, _ = await self.chat()
		self.model.queue(call_step("demo_snap", {}, "c2"), text_step("A screen."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		sent = self.model.requests()[-1]["body"]["messages"]
		self.assertEqual(["system", "user", "assistant", "tool", "user"], [m["role"] for m in sent], "the images follow the step's results")
		self.assertTrue(sent[3]["content"].startswith("the screen\n[image ../outside.png left out:"), sent[3]["content"])
		self.assertNotIn("this model is not sent images", sent[3]["content"], "a model that sees images is not told it does not")
		parts = sent[4]["content"]
		self.assertEqual(["text", "image_url"], [p["type"] for p in parts])
		self.assertIn("call c2, shots/screen.png", parts[0]["text"])
		self.assertEqual("data:image/png;base64," + base64.b64encode(png).decode(), parts[1]["image_url"]["url"], "the file's bytes")

	async def test_a_plugins_chat_is_kept_in_its_section(self):
		made = await self.client.request("chat.create", {"wsId": "w1", "title": "Board: Login", "section": "Boards"})
		self.assertEqual("Boards", made["section"], "the summary names it")
		mine = (await self.client.request("chat.create", {"wsId": "w1"}))["chatId"]
		self.assertNotIn("section", await self.summary(mine), "the owner's own chat has none")
		await self.client.request("chat.set", {"chatId": mine, "section": "Boards"})
		self.assertEqual("Boards", (await self.summary(mine))["section"], "a chat made before sections moves into one")
		self.client.abort()
		self.server.stop(remove_data=False)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		self.assertEqual("Boards", (await self.summary(made["chatId"]))["section"], "kept across a restart")
		await self.client.request("chat.set", {"chatId": mine, "section": ""})
		self.assertNotIn("section", await self.summary(mine), "and leaves it")

	async def test_a_plugins_data_is_kept_on_its_chat(self):
		meta = {"inline": {"path": "src/a.c", "startLine": 3, "endLine": 5, "state": "open"}}
		made = await self.client.request("chat.create", {"wsId": "w1", "title": "Inline: a.c", "section": "Inline", "meta": meta})
		self.assertEqual(meta, made["meta"], "the summary carries it")
		self.assertNotIn("meta", (await self.client.request("chat.create", {"wsId": "w1"})), "a chat without any has none")
		listed = [c for c in (await self.client.request("chat.list", {"wsId": "w1"}))["chats"] if c["chatId"] == made["chatId"]]
		self.assertEqual(meta, listed[0]["meta"], "chat.list gives it")
		for wrong in ("text", [1], {"x": "y" * 5000}):
			with self.assertRaises(RpcFailure) as raised:
				await self.client.request("chat.set", {"chatId": made["chatId"], "meta": wrong})
			self.assertEqual("bad_request", raised.exception.code, "refused: %r" % (wrong,))
		meta["inline"]["state"] = "accepted"
		await self.client.request("chat.set", {"chatId": made["chatId"], "meta": meta})
		self.client.abort()
		self.server.stop(remove_data=False)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		self.assertEqual(meta, (await self.summary(made["chatId"]))["meta"], "replaced whole, and kept across a restart")
		await self.client.request("chat.set", {"chatId": made["chatId"], "meta": None})
		self.assertNotIn("meta", await self.summary(made["chatId"]), "null takes it away")

	async def test_an_unsent_message_is_kept_until_it_is_sent(self):
		chat_id, topic = await self.chat()
		mentions = [{"kind": "file", "ref": "notes.md", "label": "notes.md"}]
		kept = await self.client.request("chat.draft", {"chatId": chat_id, "text": "Read @notes.md and", "mentions": mentions})
		self.assertEqual({"text": "Read @notes.md and", "mentions": mentions}, kept)
		told = await self.client.wait_for(topic, lambda f: f.get("kind") == "draft.changed")
		self.assertEqual("Read @notes.md and", told[-1]["data"]["text"], "its viewers are told")
		self.assertNotIn("updatedMs", told[-1]["data"])
		before = (await self.summary(chat_id))["updatedMs"]
		self.assertEqual("Read @notes.md and", (await self.client.request("chat.draft", {"chatId": chat_id}))["text"])
		new = await self.client.request("chat.draft", {"wsId": "w1", "text": "A new chat about"})
		self.assertEqual("A new chat about", new["text"])
		self.client.abort()
		self.server.stop(remove_data=False)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		await self.client.sub([topic])
		snapshot = (await self.client.next_frame(topic))["data"]
		self.assertEqual({"text": "Read @notes.md and", "mentions": mentions}, snapshot["draft"], "kept across a restart")
		self.assertEqual(before, (await self.summary(chat_id))["updatedMs"], "typing does not move the chat in the list")
		self.assertEqual("A new chat about", (await self.client.request("chat.draft", {"wsId": "w1"}))["text"], "the New chat draft too")
		self.model.queue(text_step("Done."))
		self.assertEqual("finished", (await self.turn(chat_id, text="Read @notes.md and say hi"))["stop"])
		self.assertEqual("", (await self.client.request("chat.draft", {"chatId": chat_id}))["text"], "sent: no longer unsent")
		await self.client.request("chat.draft", {"wsId": "w1", "text": ""})
		self.assertEqual("", (await self.client.request("chat.draft", {"wsId": "w1"}))["text"])
		with self.assertRaises(Exception):
			await self.client.request("chat.draft", {"chatId": chat_id, "text": "x" * (256 * 1024 + 1)})

	async def test_chats_talk_to_each_other(self):
		model = {"endpoint": self.model.url + "/v1", "watchdog": {"prefillBaseS": 2, "idleS": 1, "prefillRate": 1000000}}
		await self.client.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"fake": model, "fixed": dict(model, model="script:ok-text")}})
		await self.client.request("settings.set", {"tier": "app", "key": "ai.permissions", "value": {"allow": ["chat.send(*)"]}})
		helper = (await self.client.request("chat.create", {"wsId": "w1", "mode": "ask", "model": "fixed", "title": "Helper"}))["chatId"]
		chat_id, _ = await self.chat(mode="ask")
		self.model.queue(call_step("chat_send", {"chat": helper, "text": "ping"}, "s1"), call_step("chat_wait", {"chat": helper, "seconds": 30}, "w1"),
			call_step("chat_list", {}, "l1"), text_step("Done."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		mine = [r for r in self.model.requests() if r["body"].get("model") != "script:ok-text"][-1]
		results = {m["tool_call_id"]: m["content"] for m in mine["body"]["messages"] if m["role"] == "tool"}
		helper_turns = (await self.client.request("chat.history", {"chatId": helper}))["turns"]
		self.assertTrue(helper_turns, "chat_send started a turn in the helper: %s" % results)
		helper_turn = helper_turns[-1]
		self.assertEqual(("ping", chat_id), (helper_turn["user"]["text"], helper_turn["user"]["from"]["chatId"]), "the helper's turn says who sent it")
		self.assertIn("it started a turn for it", results["s1"])
		self.assertIn("its last turn finished", results["w1"], "chat_wait returned the helper's answer")
		self.assertIn('"Helper"', results["l1"])
		self.assertIn("- this chat", results["l1"])

	async def test_a_plugin_tells_the_chat_what_it_has_open(self):
		chat_id, topic = await self.chat()
		self.model.queue(call_step("demo_page", {}, "p1"), text_step("Opened."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS * 2))["stop"])
		changed = [f["data"] for f in self.frames if f.get("kind") == "resources.changed"]
		results = [m["content"] for m in self.model.requests()[-1]["body"]["messages"] if m["role"] == "tool"]
		self.assertTrue(changed, "resources.changed published: %s" % results)
		self.assertEqual([{"ref": "demo:page1", "title": "Demo page", "kind": "page"}], changed[-1]["resources"])
		other = await RoutedClient.connect(self.server.ws_url, FrameChecker(), headers={"Cookie": self.cookie})
		try:
			await other.sub([topic])
			snapshot = (await other.next_frame(topic))["data"]
			self.assertEqual("demo:page1", snapshot["resources"][0]["ref"], "the snapshot has it")
		finally:
			other.abort()
		self.client.abort()
		self.server.stop(remove_data=False)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		await self.client.sub([topic])
		self.assertEqual([], (await self.client.next_frame(topic))["data"]["resources"], "after a restart nothing is open until a plugin says so again")

	async def test_plugin_tools_load_on_demand(self):
		"""A plugin tool is a stub in the list from the first step - its first sentence, any arguments - and tool_search
		answers with its definition at the end; the list itself never changes (docs/13 "Loading tools on demand"). An
		OpenAI-compatible server: a llama.cpp one gets every tool whole (the next case)."""
		self.model.post("/_fake/config", {"props": False})
		tool = lambda body, name: [t["function"] for t in body["tools"] if t["function"]["name"] == name][0]
		chat_id, _ = await self.chat()
		self.model.queue(call_step("tool_search", {"query": "shout"}, "s1"), text_step("Loaded."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		first, last = self.model.requests()[-2]["body"], self.model.requests()[-1]["body"]
		self.assertEqual({"name": "demo_shout", "description": "Shout a file's first line. [deferred]", "parameters": {"type": "object"}}, tool(first, "demo_shout"), "a stub at first")
		self.assertIn("# Deferred tools", first["messages"][0]["content"], "the system message says what [deferred] means")
		self.assertEqual(first["tools"], last["tools"], "looking it up leaves the list as it was")
		self.assertEqual(first["messages"][0], last["messages"][0], "and the system message")
		self.assertIn("## demo_shout", [m for m in last["messages"] if m["role"] == "tool"][0]["content"], "its definition told the model")
		await self.client.request("settings.set", {"tier": "app", "key": "ai.tools.loadAll", "value": True})
		chat_id, _ = await self.chat()
		self.model.queue(text_step("Hi."))
		await self.turn(chat_id)
		sent = self.model.requests()[-1]["body"]
		self.assertEqual("Shout a file's first line.", tool(sent, "demo_shout")["description"], "ai.tools.loadAll sends them whole")
		self.assertNotIn("# Deferred tools", sent["messages"][0]["content"])

	async def test_a_llamacpp_server_gets_every_tool_whole(self):
		"""llama.cpp keeps only the arguments a tool's schema declares, and a deferred tool's stub declares none: a model
		could never pass it any (owner, 2026-11-13: a local model called chat_send({}) until the loop detector stopped it)."""
		chat_id, _ = await self.chat()
		self.model.queue(call_step("demo_shout", {"path": "src/main.c"}, "s1"), text_step("Shouted."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		sent = self.model.requests()[-1]["body"]
		shout = [t["function"] for t in sent["tools"] if t["function"]["name"] == "demo_shout"][0]
		self.assertEqual({"name": "demo_shout", "description": "Shout a file's first line.",
			"parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}, shout)
		self.assertFalse(any(t["function"]["description"].endswith("[deferred]") for t in sent["tools"]), "no stub at all")
		result = [m["content"] for m in sent["messages"] if m["role"] == "tool"][0]
		self.assertNotIn("invalid", result, "its call ran with its arguments")

	# --- Tools -------------------------------------------------------------------------------------------------------

	async def test_a_tool_call_runs_and_the_model_gets_its_result(self):
		chat_id, topic = await self.chat()
		self.model.queue(call_step("fs_read", {"path": "src/main.c"}, "call_1"), text_step("It returns 0."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		turn = await self.last_turn(chat_id)
		tool = self.segments(turn, "tool")[0]
		self.assertEqual(("fs_read", "ok", False), (tool["tool"], tool["state"], tool["result"]["isError"]))
		sent = self.model.requests()[-1]["body"]["messages"]
		result = [m for m in sent if m["role"] == "tool"][0]
		self.assertEqual("call_1", result["tool_call_id"])
		self.assertIn("1\tint main(void)", result["content"], "line-numbered")
		assistant = [m for m in sent if m.get("tool_calls")][0]
		self.assertEqual("fs_read", assistant["tool_calls"][0]["function"]["name"])

	async def test_calls_written_as_text_run_like_native_ones(self):
		for dialect in ("hermes", "qwen", "mistral", "mistral-args", "fenced-json", "harmony"):
			chat_id, _ = await self.chat()
			script = inline({"textToolCall": {"dialect": dialect, "name": "fs_read", "arguments": {"path": "src/main.c"}}}, {"finish": "stop"})
			self.model.queue(script, text_step("Done."))
			self.assertEqual("finished", (await self.turn(chat_id))["stop"], dialect)
			turn = await self.last_turn(chat_id)
			tools = self.segments(turn, "tool")
			self.assertEqual([("fs_read", "ok")], [(t["tool"], t["state"]) for t in tools], (dialect, turn))
			for text in self.segments(turn, "text"):
				self.assertNotIn("fs_read", text["text"], "the call's markup never shows as prose")

	async def test_merged_call_deltas(self):
		for script in ("tool-calls-same-index-different-ids", "tool-calls-without-ids", "tool-call-id-on-every-delta"):
			chat_id, _ = await self.chat()
			self.model.queue(script, text_step("Done."))
			await self.turn(chat_id)
			turn = await self.last_turn(chat_id)
			expected = 1 if script == "tool-call-id-on-every-delta" else 2
			self.assertEqual(expected, len(self.segments(turn, "tool")), (script, turn))

	async def test_writes_ask_and_the_owner_decides(self):
		chat_id, topic = await self.chat()
		self.model.queue(call_step("fs_write", {"path": "src/new.c", "content": "int x;\n"}), text_step("Written."))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "write it"})
		request = (await self.client.wait_for(topic, lambda f: f.get("kind") == "approval.request", timeout=20))[-1]["data"]
		self.assertEqual(("fs_write", "fs.write(src/**)"), (request["tool"], request["subject"]))
		self.assertIn("+int x;", request["diff"])
		self.assertEqual("awaiting_approval", (await self.summary(chat_id))["state"])
		self.assertFalse(os.path.exists(os.path.join(self.repo, "src", "new.c")), "nothing is written before the decision")
		await self.client.request("chat.approve", {"chatId": chat_id, "approvalId": request["approvalId"], "decision": "allow"})
		with self.assertRaises(RpcFailure) as twice:
			await self.client.request("chat.approve", {"chatId": chat_id, "approvalId": request["approvalId"], "decision": "deny"})
		self.assertIn(twice.exception.code, ("conflict", "not_found"))
		end = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=20))[-1]["data"]
		self.assertEqual("finished", end["stop"])
		with open(os.path.join(self.repo, "src", "new.c"), encoding="utf-8") as f:
			self.assertEqual("int x;\n", f.read())
		snapshot = await self.client.request("chat.history", {"chatId": chat_id})
		self.assertEqual("ok", self.segments(snapshot["turns"][-1], "tool")[0]["state"])

	async def test_a_denied_write_tells_the_model(self):
		chat_id, topic = await self.chat()
		self.model.queue(call_step("fs_write", {"path": "src/new.c", "content": "x"}), text_step("Understood."))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "write it"})
		request = (await self.client.wait_for(topic, lambda f: f.get("kind") == "approval.request", timeout=20))[-1]["data"]
		await self.client.request("chat.approve", {"chatId": chat_id, "approvalId": request["approvalId"], "decision": "deny", "message": "not now"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=20)
		turn = await self.last_turn(chat_id)
		self.assertEqual("denied", self.segments(turn, "tool")[0]["state"])
		result = [m for m in self.model.requests()[-1]["body"]["messages"] if m["role"] == "tool"][0]
		self.assertIn("not now", result["content"])
		self.assertFalse(os.path.exists(os.path.join(self.repo, "src", "new.c")))

	async def test_accept_edits_writes_without_asking_and_tracks_the_file(self):
		chat_id, topic = await self.chat(permission="acceptEdits")
		edit = {"path": "src/main.c", "edits": [{"old": "\treturn 0;", "new": "\treturn 1;"}]}
		self.model.queue(call_step("fs_edit", edit), text_step("Edited."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		with open(os.path.join(self.repo, "src", "main.c"), encoding="utf-8") as f:
			self.assertIn("return 1;", f.read())
		turn = await self.last_turn(chat_id)
		tool = self.segments(turn, "tool")[0]
		self.assertEqual(("ok", 1, 1), (tool["state"], tool["plus"], tool["minus"]))
		files = [f for f in self.frames if f.get("kind") == "files.changed"][-1]["data"]["files"]
		self.assertEqual([{"path": "src/main.c", "plus": 1, "minus": 1}], files)

	async def test_the_clipboard_copies_from_results_and_files_and_pastes_into_calls(self):
		chat_id, topic = await self.chat(permission="acceptEdits")
		paste = {"path": "src/main.c", "edits": [{"old": "{{clip:ret}}", "new": "\tputs(\"{{!clip:sig}}\");\n{{clip:ret}}"}]}
		self.model.queue(call_step("fs_read", {"path": "src/main.c"}, "r1"), call_step("clipboard_copy", {"name": "ret", "result": 1, "start_line": 3, "end_line": 3}, "c1"),
			call_step("clipboard_copy", {"name": "sig", "path": "src/main.c", "from": "int", "to": ")"}, "c2"), call_step("fs_edit", paste, "e1"),
			call_step("fs_write", {"path": "src/decl.h", "content": "{{clip:sig}};\n"}, "w1"), call_step("fs_read", {"path": "{{clip:nope}}"}, "x1"),
			call_step("clipboard_list", {}, "l1"), text_step("Done."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		sent = self.model.requests()[-1]["body"]["messages"]
		results = {m["tool_call_id"]: m["content"] for m in sent if m["role"] == "tool"}
		self.assertIn("Copied 1 line (11 bytes) of the fs_read result line 3 to the clip ret", results["c1"], "the read's line numbers are left out")
		self.assertIn("{{clip:ret}}", results["c1"], "the result says how to paste it")
		self.assertIn("Line: \treturn 0;", results["c1"])
		self.assertIn("of src/main.c to the clip sig", results["c2"])
		with open(os.path.join(self.repo, "src", "main.c"), encoding="utf-8") as f:
			self.assertEqual("int main(void)\n{\n\tputs(\"{{clip:sig}}\");\n\treturn 0;\n}\n", f.read(), "pasted into old and new; the escaped one written as text")
		with open(os.path.join(self.repo, "src", "decl.h"), encoding="utf-8") as f:
			self.assertEqual("int main(void);\n", f.read())
		self.assertIn("there is no clip nope (the clips are ret, sig)", results["x1"])
		self.assertIn("ret: 1 line (11 bytes), from the fs_read result line 3", results["l1"])
		calls = [c["function"]["arguments"] for m in sent if m.get("tool_calls") for c in m["tool_calls"]]
		self.assertTrue(any("{{clip:ret}}" in c for c in calls), "the model's own calls keep the tokens, not the pasted text")
		tools = {t["callId"]: t for t in self.segments(await self.last_turn(chat_id), "tool")}
		self.assertEqual(["ok", "ok", "ok", "ok", "ok", "error", "ok"], [t["state"] for t in tools.values()])
		clips = [f["data"]["clips"] for f in self.frames if f.get("kind") == "clips.changed"][-1]
		self.assertEqual([("ret", "the fs_read result line 3", 1, 11, "\treturn 0;\n"), ("sig", "src/main.c", 1, 14, "int main(void)")],
			[(c["name"], c["source"], c["lines"], c["bytes"], c["text"]) for c in clips])
		self.client.abort()
		self.server.stop(remove_data=False)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		await self.client.sub([topic])
		self.assertEqual(["ret", "sig"], [c["name"] for c in (await self.client.next_frame(topic))["data"]["clips"]], "the clipboard is kept with the chat")
		other, _ = await self.chat(permission="acceptEdits")
		self.model.queue(call_step("fs_write", {"path": "src/other.c", "content": "{{clip:sig}}"}, "o1"), text_step("No."))
		await self.turn(other)
		result = [m for m in self.model.requests()[-1]["body"]["messages"] if m["role"] == "tool"][0]["content"]
		self.assertIn("there is no clip sig (the clipboard is empty)", result, "each chat has its own clipboard")
		self.assertFalse(os.path.exists(os.path.join(self.repo, "src", "other.c")))

	async def test_a_plan_mode_chat_cannot_write(self):
		chat_id, _ = await self.chat(mode="plan")
		self.model.queue(call_step("fs_write", {"path": "src/new.c", "content": "x"}), text_step("Planned."))
		await self.turn(chat_id)
		tool = self.segments(await self.last_turn(chat_id), "tool")[0]
		self.assertEqual("error", tool["state"], "fs_write is not offered in Plan mode")
		self.assertIn("no tool named fs_write", tool["result"]["preview"])

	async def test_unknown_tools_and_bad_arguments_teach(self):
		chat_id, _ = await self.chat()
		self.model.queue(call_step("read_file", {"path": "src/main.c"}), call_step("fs_read", {"file": "src/main.c"}),
			call_step("fs_read", '{"path": "src/main.c", "line": }'), call_step("fs_read", {"path": "src/main.c"}), text_step("Ok."))
		self.assertEqual("finished", (await self.turn(chat_id))["stop"])
		unknown, missing, broken, fixed = self.segments(await self.last_turn(chat_id), "tool")
		self.assertIn("fs_read", unknown["result"]["preview"], "suggests the tool it meant")
		self.assertIn("path", missing["result"]["preview"], "names the missing argument")
		self.assertIn("not a JSON object", broken["result"]["preview"], "arguments that are not JSON are sent back, never run")
		self.assertEqual("ok", fixed["state"])

	async def test_ask_user_waits_for_the_answer(self):
		chat_id, topic = await self.chat()
		self.model.queue(call_step("ask_user", {"question": "Which one?", "options": ["A", "B"]}), text_step("B it is."))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "choose"})
		question = (await self.client.wait_for(topic, lambda f: f.get("kind") == "question.request", timeout=20))[-1]["data"]
		self.assertEqual(("Which one?", ["A", "B"]), (question["question"], question["options"]))
		self.assertEqual("awaiting_answer", (await self.summary(chat_id))["state"])
		await self.client.request("chat.answer", {"chatId": chat_id, "questionId": question["questionId"], "answer": "B"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=20)
		result = [m for m in self.model.requests()[-1]["body"]["messages"] if m["role"] == "tool"][0]
		self.assertIn("B", result["content"])

	async def test_agent_mode_ends_with_finish_and_keeps_tasks(self):
		chat_id, topic = await self.chat(mode="agent")
		self.model.queue(
			call_step("tasks_set", {"items": [{"title": "Read main", "status": "in_progress"}, {"title": "Report"}]}),
			call_step("finish", {"summary": "s", "verification": "v"}),
			call_step("task_update", {"id": "t1", "status": "done"}),
			call_step("task_update", {"id": "t2", "status": "skipped", "note": "nothing to report"}),
			call_step("finish", {"summary": "Read it", "verification": "looked"}))
		end = await self.turn(chat_id)
		self.assertEqual("finished", end["stop"])
		turn = await self.last_turn(chat_id)
		finishes = [t for t in self.segments(turn, "tool") if t["tool"] == "finish"]
		self.assertEqual(["error", "ok"], [t["state"] for t in finishes], "the first finish is sent back: tasks are open")
		summary = await self.summary(chat_id)
		self.assertEqual((2, 2), (summary["tasksDone"], summary["tasksTotal"]))

	# Changing the mode while a turn runs (docs/04 "Changing the mode"): owner, 2026-12-03: "start in agent until stopped
	# then switch to agent when i want the AI to wrap up what it was working on and come to a stop".
	async def test_until_stopped_to_agent_tells_the_ai_to_wrap_up(self):
		chat_id, topic = await self.chat(mode="agent", endless=True)
		slow = inline({"text": "word " * 200, "chunk": 4, "delayMs": 150}, {"toolCall": {"id": "c1", "name": "fs_list", "arguments": {"path": "src"}}}, {"finish": "tool_calls"})
		self.model.queue(slow, call_step("finish", {"summary": "Wrapped up", "verification": "looked"}))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Keep going"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		await self.client.request("chat.set", {"chatId": chat_id, "mode": "agent", "endless": False})
		end = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=30))[-1]["data"]
		self.assertEqual("finished", end["stop"], end)
		first, second = [r["body"] for r in self.model.requests()[-2:]]
		names = lambda body: [t["function"]["name"] for t in body["tools"]]
		self.assertNotIn("finish", names(first), "until stopped has no finish")
		self.assertIn("finish", names(second), "the next step has it")
		told = second["messages"][-1]
		self.assertEqual("user", told["role"])
		self.assertIn('from "Agent, until stopped" to "Agent": wrap up and come to a stop', told["content"])
		self.assertIn("finish(summary, verification)", told["content"])
		self.assertEqual(first["messages"][0], second["messages"][0], "the turn's system message stays, so its server reads it once")
		notes = [s["text"] for s in self.segments(await self.last_turn(chat_id), "harness") if s["kind"] == "mode_changed"]
		self.assertEqual(["The mode changed to Agent; the AI was told to wrap up and finish"], notes, "the owner sees it was told")

	async def test_a_reply_before_the_change_is_heard_is_not_nudged(self):
		chat_id, topic = await self.chat(mode="agent", endless=True)
		self.model.queue(inline({"text": "word " * 400, "chunk": 4, "delayMs": 150}, {"finish": "stop"}), call_step("finish", {"summary": "s", "verification": "v"}))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Keep going"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		await self.client.request("chat.set", {"chatId": chat_id, "mode": "agent", "endless": False})
		end = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=30))[-1]["data"]
		self.assertEqual("finished", end["stop"], end)
		kinds = [s["kind"] for s in self.segments(await self.last_turn(chat_id), "harness")]
		self.assertEqual(["mode_changed"], kinds, "one note, with no nudge to call finish before it")

	async def test_a_step_budget_starts_at_the_change_from_until_stopped(self):
		await self.client.request("settings.set", {"tier": "app", "key": "ai.maxSteps", "value": 3})
		chat_id, topic = await self.chat(mode="agent", endless=True)
		steps = [call_step("fs_list", {"path": "src"}) for _ in range(5)]
		slow = inline({"text": "word " * 200, "chunk": 4, "delayMs": 150}, {"toolCall": {"id": "c9", "name": "fs_read", "arguments": {"path": "src/main.c"}}}, {"finish": "tool_calls"})
		self.model.queue(*steps, slow, call_step("finish", {"summary": "s", "verification": "v"}))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Keep going"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta" and "word" in f["data"].get("text", ""), timeout=20)
		await self.client.request("chat.set", {"chatId": chat_id, "mode": "agent", "endless": False})
		end = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=30))[-1]["data"]
		self.assertEqual("finished", end["stop"], "the steps before the change do not use up the budget: %s" % end)

	async def test_a_mode_change_while_a_turn_runs_gives_the_new_instructions(self):
		chat_id, topic = await self.chat(mode="agent")
		slow = inline({"text": "word " * 200, "chunk": 4, "delayMs": 150}, {"toolCall": {"id": "c1", "name": "fs_list", "arguments": {"path": "src"}}}, {"finish": "tool_calls"})
		self.model.queue(slow, text_step("Here is the answer."))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Work"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		await self.client.request("chat.set", {"chatId": chat_id, "mode": "ask", "endless": False})
		end = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=30))[-1]["data"]
		self.assertEqual("finished", end["stop"], "a reply without a call ends an Ask turn")
		told = self.model.requests()[-1]["body"]["messages"][-1]["content"]
		self.assertIn('from "Agent" to "Ask" while you were working', told)
		self.assertIn("# Mode: Ask", told, "with the mode's own instructions")

	async def test_a_mode_change_between_turns_is_told_with_the_next_message(self):
		chat_id, topic = await self.chat(mode="agent", endless=True)
		self.model.queue(inline({"text": "word " * 400, "chunk": 4, "delayMs": 150}, {"finish": "stop"}))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Keep going"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		await self.client.request("chat.stop", {"chatId": chat_id})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=20)
		await self.client.request("chat.set", {"chatId": chat_id, "mode": "agent", "endless": False})
		self.model.post("/_fake/reset", {})
		self.model.queue(call_step("finish", {"summary": "s", "verification": "v"}), call_step("finish", {"summary": "s", "verification": "v"}))
		self.assertEqual("finished", (await self.turn(chat_id, "Do this one thing"))["stop"])
		sent = self.model.requests()[-1]["body"]["messages"]
		self.assertIn('from "Agent, until stopped" to "Agent" since your last turn', sent[-1]["content"])
		self.assertTrue(sent[-1]["content"].startswith("Do this one thing"), "the note follows the owner's words")
		self.assertNotIn("wrap up", sent[-1]["content"], "the owner's own message says what to do")
		self.assertRegex(sent[0]["content"], r"# Mode: Agent\r?\n", "and the system message is the new mode's")
		turn = await self.last_turn(chat_id)
		self.assertEqual("Do this one thing", turn["user"]["text"], "the note is the model's alone")
		self.assertEqual("finished", (await self.turn(chat_id, "And this"))["stop"])
		self.assertNotIn("changed this chat's mode", self.model.requests()[-1]["body"]["messages"][-1]["content"], "told once")

	async def test_a_mode_change_stops_a_wait(self):
		chat_id, topic = await self.chat(mode="agent", endless=True, permission="auto")
		self.model.queue(
			call_step("shell_run", {"command": "ping -n 60 127.0.0.1", "background": True}),
			call_step("background_wait", {"seconds": 50}),
			call_step("finish", {"summary": "s", "verification": "v"}))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "Keep going"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "tool.state" and f["data"]["state"] == "running" and f["data"].get("tool", "background_wait") == "background_wait", timeout=20)
		await asyncio.sleep(1)
		began = time.monotonic()
		await self.client.request("chat.set", {"chatId": chat_id, "mode": "agent", "endless": False})
		end = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=30))[-1]["data"]
		self.assertEqual("finished", end["stop"], end)
		self.assertLess(time.monotonic() - began, 20, "it did not wait the task out")

	async def test_the_ai_names_a_chat_with_no_name(self):
		"""Owner, 2026-11-05: "agents should make a name for the tab so i can better find a chat"."""
		chat_id, _ = await self.chat()
		self.model.queue(call_step("chat_title", {"title": "  Fix the ring buffer\nand more"}), text_step("Named."))
		await self.turn(chat_id)
		sent = self.model.requests()[0]["body"]
		self.assertIn("call chat_title", sent["messages"][-1]["content"], "a chat with no name is asked for one")
		offered = {t["function"]["name"]: t["function"] for t in sent["tools"]}
		self.assertFalse(offered["chat_title"]["description"].endswith("[deferred]"), "no tool_search first")
		self.assertEqual("Fix the ring buffer", (await self.summary(chat_id))["title"], "its first line")
		changed = [f["data"].get("title") for f in self.frames if f.get("kind") == "chat.changed"]
		self.assertIn("Fix the ring buffer", changed, "the tab is told")
		turn = await self.last_turn(chat_id)
		self.assertEqual("Hello", turn["user"]["text"], "the note is the model's alone")
		self.model.queue(text_step("Again."))
		await self.turn(chat_id, "Go on")
		self.assertNotIn("chat_title", self.model.requests()[-1]["body"]["messages"][-1]["content"], "a named chat is not asked again")
		self.server.stop(remove_data=False)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		self.client.abort()
		await self.connect()
		await self.client.sub(["chat:" + chat_id])
		self.model.queue(call_step("chat_title", {"title": "Now the pool"}), text_step("Renamed."))
		await self.turn(chat_id, "Now the pool")
		self.assertNotIn("call chat_title", self.model.requests()[-2]["body"]["messages"][-1]["content"], "still named after a restart")
		self.assertEqual("Now the pool", (await self.summary(chat_id))["title"], "and its AI may name it again when the work changes")

	async def test_a_chat_is_asked_for_a_name_until_it_has_one(self):
		chat_id, _ = await self.chat(mode="plan")
		self.model.queue(text_step("No name."), text_step("Still none."), call_step("chat_title", {"title": "Plan the port"}), text_step("Named."))
		await self.turn(chat_id)
		await self.turn(chat_id, "Go on")
		self.assertIn("call chat_title", self.model.requests()[-1]["body"]["messages"][-1]["content"], "asked again")
		await self.turn(chat_id, "And on")
		self.assertEqual("Plan the port", (await self.summary(chat_id))["title"], "Plan mode names it too")

	async def test_the_ai_keeps_a_name_someone_chose(self):
		given, _ = await self.chat(title="Helper")
		self.model.queue(text_step("Hi."))
		await self.turn(given)
		self.assertNotIn("call chat_title", self.model.requests()[-1]["body"]["messages"][-1]["content"], "a chat made with a name has one")
		chat_id, _ = await self.chat()
		self.model.queue(call_step("chat_title", {"title": "Its name"}), text_step("Named."))
		await self.turn(chat_id)
		await self.client.request("chat.set", {"chatId": chat_id, "title": "My name"})
		self.model.queue(call_step("chat_title", {"title": "Another name"}, "n2"), text_step("Tried."))
		await self.turn(chat_id, "Go on")
		self.assertNotIn("call chat_title", self.model.requests()[-2]["body"]["messages"][-1]["content"], "the owner's name is a name")
		self.assertEqual("My name", (await self.summary(chat_id))["title"], "the owner's name stays")
		results = [m["content"] for m in self.model.requests()[-1]["body"]["messages"] if m.get("tool_call_id") == "n2"]
		self.assertIn("keeps the name it was given", results[0], "and the AI is told, as no failure")

	# Owner, 2026-12-04: "there should NEVER be anything that will stop execution, we should always try to recover."
	async def test_agent_mode_nudges_a_reply_without_finish_and_never_pauses(self):
		chat_id, _ = await self.chat(mode="agent")
		await self.use_model({}, script="no-progress")
		kinds = ("agent_no_finish", "stuck", "recovering")
		end = await self.turn_until(chat_id, lambda seen: [k for k, _ in harness_notes(seen, kinds)][-2:] == ["recovering", "agent_no_finish"])
		self.assertEqual("user_cancelled", end["stop"])
		self.assertEqual(["agent_no_finish"] * 3 + ["stuck", "recovering", "agent_no_finish"], [k for k, _ in harness_notes(self.frames, kinds)])
		self.assertIn("You are stuck: your last replies had neither a tool call nor finish", harness_notes(self.frames, ("stuck",))[0][1])
		self.assertEqual("idle", (await self.summary(chat_id))["state"])

	# The owner's LS chat (2026-12-04): a call the model kept making the same way paused the chat.
	async def test_the_same_failing_call_three_times_is_a_loop_the_turn_gets_out_of(self):
		chat_id, _ = await self.chat(mode="agent")
		await self.use_model({}, script="loop-same-call")
		end = await self.turn_until(chat_id, lambda seen: any(r.startswith("Not run") for r in tool_results(seen)))
		self.assertEqual("user_cancelled", end["stop"])
		results = tool_results(self.frames)
		self.assertTrue(all(r.startswith("There is no tool named read_file") for r in results[:3]), results)
		self.assertIn("Not run: this same call (read_file with these arguments) failed the same way 3 times in a row", results[3])
		stuck = harness_notes(self.frames, ("stuck",))
		self.assertIn("You are stuck: you made the same call (read_file with the same arguments) 3 times in a row", stuck[0][1])
		self.assertIn(("recovering", "Stuck (loop_detected): IED told the model it is stuck."), harness_notes(self.frames))
		sent = [m for m in self.model.requests() if "You are stuck" in json.dumps(m["body"]["messages"])][0]["body"]["messages"]
		at = [i for i, m in enumerate(sent) if m["role"] == "user" and "You are stuck" in str(m["content"])][0]
		self.assertEqual("tool", sent[at - 1]["role"], "the note follows the call's result")
		self.assertTrue(any(r.startswith("recovered from loop_detected") for r in end["recoveries"]), end["recoveries"])

	# A small model looping on its tool format sent one reply of six calls with {} (owner, 2026-11-13: "the tool calls
	# dont finish even when i stop the chat"). The first three run and fail; the rest, the same call, are refused; the
	# stuck note waits for the reply's last result - a user message between tool results breaks strict chat templates.
	async def test_a_reply_that_repeats_a_failing_call_runs_it_three_times(self):
		chat_id, topic = await self.chat(mode="agent")
		await self.use_model({}, script="many-empty-calls")
		end = await self.turn_until(chat_id, lambda seen: len(tool_results(seen)) >= 9)
		self.assertEqual("user_cancelled", end["stop"])
		results = tool_results(self.frames)
		self.assertTrue(all(r.startswith("The arguments for fs_read were invalid") for r in results[:3]), results[:3])
		self.assertTrue(all(r.startswith("Not run: this same call (fs_read") for r in results[3:9]), results[3:9])
		second = self.model.requests()[1]["body"]["messages"]
		self.assertEqual(["assistant"] + ["tool"] * 6 + ["user"], [m["role"] for m in second[-8:]], "six results, then the note")
		self.assertIn("You are stuck", str(second[-1]["content"]))
		states = [s["state"] for s in self.segments(await self.last_turn(chat_id), "tool")]
		self.assertEqual([], [s for s in states if s not in ("error", "interrupted")], "no card spins after the stop: %s" % states)

	async def test_steps_are_not_capped_unless_ai_max_steps_says_so(self):
		chat_id, topic = await self.chat(mode="agent")
		await self.use_model({}, script="budget-runaway")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "read them all"})
		calls = []

		def past_the_old_cap(frame):
			if frame.get("kind") == "segment.start" and frame["data"].get("type") == "tool":
				calls.append(frame)
			return len(calls) > 120 or frame.get("kind") == "turn.end"
		last = (await self.client.wait_for(topic, past_the_old_cap, timeout=20))[-1]
		self.assertNotEqual("turn.end", last.get("kind"), "ai.maxSteps 0 (the default) never pauses for steps: %s" % last)
		await self.client.request("chat.stop", {"chatId": chat_id})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=20)
		await self.client.request("settings.set", {"tier": "app", "key": "ai.maxSteps", "value": 5})
		self.assertEqual("budget", (await self.turn(chat_id, "again"))["stop"])
		turn = await self.last_turn(chat_id)
		self.assertEqual(5, len(self.segments(turn, "tool")), "five model requests, each a call")
		self.assertTrue(any("80%" in s["text"] for s in self.segments(turn, "harness")), "the 80% note before the pause")

	# --- Recovery ----------------------------------------------------------------------------------------------------

	async def test_each_stop_class_is_recovered(self):
		cases = [
			("http-error-503", "retried after http_error 503"),
			("http-error-429-retry-after", "retried after http_error 429"),
			("connect-failed", "retried after connect_failed"),
			("max-tokens", "continued after max_tokens"),
			("max-tokens-mid-tool-args", "continued after max_tokens"),
			("disconnect-mid-stream", "continued after disconnected_mid_stream"),
			("eof-without-done", "continued after disconnected_mid_stream"),
			("stall-mid-stream", "continued after stalled_stream"),
			("stall-prefill", "retried after stalled_prefill"),
			("stall-prefill-after-headers", "retried after stalled_prefill"),
			("announced-no-action", "nudged after announced_no_action"),
			("reasoning-only", "nudged after reasoning_only"),
			("reasoning-only-think-tag", "nudged after reasoning_only"),
			("malformed-tool-args", None),
			("context-overflow-llamacpp", "retried after context_overflow"),
		]
		# These repeat their stop on every request (the last two name a tool IED does not have, write_file or read_file):
		# the turn climbs the recovery ladder and goes on until it is stopped.
		endless = ("announced-no-action", "reasoning-only", "reasoning-only-think-tag", "max-tokens-mid-tool-args", "malformed-tool-args")
		for script, recovery in cases:
			chat_id, _ = await self.chat()
			await self.use_model({}, script=script)
			self.model.post("/_fake/reset", {})
			if script in endless:
				end = await self.turn_until(chat_id, lambda seen: bool(harness_notes(seen, ("stuck",))))
				self.assertEqual("user_cancelled", end["stop"], (script, end))
			else:
				end = await self.turn(chat_id)
				self.assertEqual("finished", end["stop"], (script, end))
			if recovery:
				self.assertTrue(any(r.startswith(recovery) for r in end["recoveries"]), (script, end["recoveries"]))

	# Each time a model stays stuck past a reason's notes it climbs a rung: the stuck note, then a compacted context,
	# then (with no other model in the chain) a wait that doubles - never a pause.
	async def test_a_stop_class_past_its_bound_climbs_the_recovery_ladder(self):
		chat_id, _ = await self.chat()
		await self.use_model({}, script="empty")
		kinds = ("empty", "stuck", "recovering")
		end = await self.turn_until(chat_id, lambda seen: len(harness_notes(seen, ("recovering",))) >= 3)
		self.assertEqual("user_cancelled", end["stop"])
		self.assertEqual(["empty", "empty", "stuck", "recovering"] * 3, [k for k, _ in harness_notes(self.frames, kinds)])
		self.assertEqual(["Stuck (empty): IED told the model it is stuck.", "Stuck (empty): IED compacts the context, so the model no longer reads its stuck replies.",
			"Stuck (empty): IED waits 5 s before the next request."], [t for _, t in harness_notes(self.frames, ("recovering",))])
		self.assertEqual("idle", (await self.summary(chat_id))["state"], "the stop ended the wait")

	# With another model in the chain the third rung moves the turn to it - once: when that one is stuck too, the climb
	# waits rather than hand the turn back to the model that got stuck first.
	async def test_the_ladder_moves_to_the_chains_next_model_once(self):
		model = {"endpoint": self.model.url + "/v1", "model": "script:empty", "watchdog": {"prefillBaseS": 2, "idleS": 1, "prefillRate": 1000000}}
		await self.client.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"first": model, "second": dict(model)}})
		await self.client.request("settings.set", {"tier": "app", "key": "ai.defaultModel", "value": "first"})
		await self.client.request("settings.set", {"tier": "app", "key": "ai.fallbackModel", "value": "second"})
		chat_id, _ = await self.chat()
		end = await self.turn_until(chat_id, lambda seen: len(harness_notes(seen, ("recovering",))) >= 4)
		self.assertEqual("user_cancelled", end["stop"])
		self.assertEqual(["Stuck (empty): IED told the model it is stuck.", "Stuck (empty): IED compacts the context, so the model no longer reads its stuck replies.",
			"Stuck (empty): IED moved the turn to second.", "Stuck (empty): IED waits 5 s before the next request."],
			[t for _, t in harness_notes(self.frames, ("recovering",))])
		self.assertEqual(1, len([r for r in end["recoveries"] if r.startswith("switched to")]), end["recoveries"])
		self.assertEqual([("routing", "switched to second after empty")], harness_notes(self.frames, ("routing",)))

	async def test_a_retry_after_a_stalled_prefill_waits_longer(self):
		# The owner's report: a server still reading a cold prompt when the watchdog fires. The retry must not be handed
		# the deadline that just failed, or the turn pauses after two tries while the server was never broken.
		chat_id, _ = await self.chat()
		await self.use_model({}, script="stall-prefill-twice")
		self.model.post("/_fake/reset", {})
		end = await self.turn(chat_id, timeout=TURN_SECONDS * 3)
		self.assertEqual("finished", end["stop"], (end, "the second prefill finished inside the longer deadline"))
		self.assertEqual(2, len(self.model.requests()), "one stall, one retry")
		self.assertTrue(any(r.startswith("retried after stalled_prefill") for r in end["recoveries"]), end["recoveries"])

	async def test_a_server_still_reading_its_prompt_is_not_called_stalled(self):
		# The same silence, on a server whose gauges say the work is still in its engine (the owner's vLLM: a 250k prompt
		# read for 87 s with nothing on the wire). The watchdog asks, is told it is working, and waits - so the request is
		# never cancelled and the answer lands in one go. Cancelling is what turned a healthy long prefill into a stall:
		# the retry starts the read over and runs into the same short deadline twice, then pauses.
		chat_id, _ = await self.chat()
		self.model.post("/_fake/config", {"metrics": "busy"})
		await self.use_model({"watchdog": {"prefillBaseS": 1, "idleS": 1, "prefillRate": 1000000}}, script="stall-prefill-after-headers")
		self.model.post("/_fake/reset", {})
		end = await self.turn(chat_id, timeout=TURN_SECONDS * 2)
		frames = self.frames
		self.model.post("/_fake/config", {"metrics": "off"})
		self.assertEqual("finished", end["stop"], end)
		self.assertEqual([], end["recoveries"], "nothing was retried: the wait was never called a stall")
		self.assertEqual(1, len(self.model.requests()), "the one request was left alone until it answered")
		progress = [f["data"]["prefill"] for f in frames if f.get("kind") == "turn.progress" and f["data"]["prefill"]]
		self.assertTrue(any(p.get("working") for p in progress), "the client was told the server is still working")

	async def test_a_server_whose_engine_is_idle_still_counts_as_stalled(self):
		# The check must not hide a real stall: a server that answers /metrics with nothing in flight is a server that
		# lost the request, and that is still retried like one.
		chat_id, _ = await self.chat()
		self.model.post("/_fake/config", {"metrics": "idle"})
		await self.use_model({"watchdog": {"prefillBaseS": 1, "idleS": 1, "prefillRate": 1000000}}, script="stall-prefill-after-headers")
		self.model.post("/_fake/reset", {})
		end = await self.turn(chat_id, timeout=TURN_SECONDS * 2)
		self.model.post("/_fake/config", {"metrics": "off"})
		self.assertEqual("finished", end["stop"], end)
		self.assertTrue(any(r.startswith("retried after stalled_prefill") for r in end["recoveries"]), end["recoveries"])

	async def test_a_status_page_that_times_the_ask_out_is_not_a_stall(self):
		# The ask itself can be what fails: a vLLM under load answers /metrics in milliseconds, but a status page that
		# takes seconds times IED's 2 s ask out. That must not be read as "the server says it has nothing" - one timed-out
		# ask used to end a healthy prefill. The deadline moves by the asking and the request is left alone until it answers.
		chat_id, _ = await self.chat()
		self.model.post("/_fake/config", {"metrics": "slow"})
		await self.use_model({"watchdog": {"prefillBaseS": 1, "idleS": 1, "prefillRate": 1000000}}, script="stall-prefill-after-headers")
		self.model.post("/_fake/reset", {})
		end = await self.turn(chat_id, timeout=TURN_SECONDS * 2)
		self.model.post("/_fake/config", {"metrics": "off"})
		self.assertEqual("finished", end["stop"], end)
		self.assertEqual(1, len(self.model.requests()), "waited through the timed-out ask instead of retrying")

	async def test_a_looping_reply_is_cut_and_dropped(self):

		chat_id, _ = await self.chat()
		await self.use_model({}, script="repetition-loop")
		self.model.post("/_fake/reset", {})
		end = await self.turn(chat_id)
		self.assertEqual("finished", end["stop"], end)
		self.assertTrue(any(r.startswith("nudged after repetition") for r in end["recoveries"]), end["recoveries"])
		requests = self.model.requests()
		self.assertEqual(2, len(requests), "the loop was cut and asked again once")
		sent = json.dumps(requests[-1]["body"]["messages"])
		self.assertNotIn("check the header again", sent, "the looping reply is not sent back")
		self.assertIn("kept repeating the same text", sent, "the note says why")

	async def test_a_refused_request_pauses_with_the_servers_words(self):
		chat_id, _ = await self.chat()
		await self.use_model({}, script="context-overflow-openai")
		end = await self.turn(chat_id)
		self.assertIn(end["stop"], ("finished", "context_overflow"), end)

	async def test_a_model_that_is_not_there_falls_back(self):
		await self.client.request("settings.set", {"tier": "app", "key": "ai.models", "value": {
			"gone": {"endpoint": "http://127.0.0.1:9/v1", "watchdog": {"connectS": 1}},
			"fake": {"endpoint": self.model.url + "/v1", "watchdog": {"prefillRate": 1000000}}}})
		await self.client.request("settings.set", {"tier": "app", "key": "ai.defaultModel", "value": "gone"})
		await self.client.request("settings.set", {"tier": "app", "key": "ai.fallbackModel", "value": "fake"})
		chat_id, _ = await self.chat()
		self.model.queue("ok-text")
		end = await self.turn(chat_id)
		self.assertEqual("finished", end["stop"])
		self.assertTrue(any(r.startswith("switched to fake") for r in end["recoveries"]), end["recoveries"])

	async def test_no_model_says_so(self):
		await self.client.request("settings.set", {"tier": "app", "key": "ai.models", "value": {}})
		chat_id, _ = await self.chat()
		end = await self.turn(chat_id)
		self.assertEqual("no_model", end["stop"])
		self.assertIn("ai.models", self.segments(await self.last_turn(chat_id), "harness")[0]["text"])

	async def test_test_connection_reports_the_server(self):
		probe = await self.client.request("ai.probe", {"wsId": "w1", "model": "fake"})
		self.assertEqual((True, "llama.cpp", ["fake-model"], 32768, 1, False), (probe["ok"], probe["server"], probe["models"], probe["contextWindow"], probe["slots"], probe["modelServed"]))
		unsaved = await self.client.request("ai.probe", {"wsId": "w1", "profile": {"endpoint": self.model.url + "/v1", "model": "fake-model"}})
		self.assertTrue(unsaved["ok"] and unsaved["modelServed"], unsaved)
		gone = await self.client.request("ai.probe", {"wsId": "w1", "profile": {"endpoint": "http://127.0.0.1:9/v1", "watchdog": {"connectS": 1}}})
		self.assertFalse(gone["ok"])
		self.assertTrue(gone["error"], gone)
		with self.assertRaises(RpcFailure) as missing:
			await self.client.request("ai.probe", {"wsId": "w1", "model": "nope"})
		self.assertEqual("bad_request", missing.exception.code)
		alone = await self.client.request("ai.probe", {"model": "fake"})
		self.assertTrue(alone["ok"], "no workspace (Settings on the start page): the User tier's models")

	# --- Messages while a turn runs, and stopping ---------------------------------------------------------------------

	async def test_stop_cancels_the_turn(self):
		chat_id, topic = await self.chat()
		await self.use_model({}, script="long-stream")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "talk"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		await self.client.request("chat.stop", {"chatId": chat_id})
		end = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=20))[-1]["data"]
		self.assertEqual("user_cancelled", end["stop"])
		self.assertEqual("idle", (await self.summary(chat_id))["state"])

	async def test_stop_while_calls_stream_ends_their_cards(self):
		chat_id, topic = await self.chat()
		await self.use_model({}, script="slow-tool-calls")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "read it many times"})
		calls = []

		def second_call(frame):
			if frame.get("kind") == "segment.start" and frame["data"].get("type") == "tool":
				calls.append(frame)
			return len(calls) >= 2
		await self.client.wait_for(topic, second_call, timeout=20)
		await self.client.request("chat.stop", {"chatId": chat_id})
		frames = await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=20)
		self.assertEqual("user_cancelled", frames[-1]["data"]["stop"])
		states = [s["state"] for s in self.segments(await self.last_turn(chat_id), "tool")]
		self.assertTrue(len(states) >= 2 and all(state == "interrupted" for state in states), states)

	async def test_queued_messages_run_next_and_sent_ones_join_the_running_turn(self):
		chat_id, topic = await self.chat()
		self.model.queue("long-stream", "ok-text")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "first"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		queued = await self.client.request("chat.send", {"chatId": chat_id, "text": "second", "as": "queue"})
		self.assertEqual(1, queued["queued"])
		await self.client.request("chat.stop", {"chatId": chat_id})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=20)
		self.assertEqual(1, (await self.summary(chat_id))["turnCount"], "a stopped turn does not start the queue")
		self.assertEqual({"queued": [], "message": {"text": "second"}}, await self.client.request("chat.unqueue", {"chatId": chat_id, "index": 0}), "the message taken off, whole")
		with self.assertRaises(RpcFailure) as gone:
			await self.client.request("chat.unqueue", {"chatId": chat_id, "index": 0})
		self.assertEqual("not_found", gone.exception.code)
		self.model.post("/_fake/reset", {})
		self.model.queue(inline({"text": "word " * 200, "chunk": 4, "delayMs": 150}, {"toolCall": {"name": "fs_list", "arguments": {"path": "src"}}}, {"finish": "tool_calls"}), "ok-text")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "third"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta" and f["data"].get("text"), timeout=20)
		self.assertEqual({"pending": 1}, await self.client.request("chat.send", {"chatId": chat_id, "text": "use tabs"}), "a message to a running turn waits for its next step")
		told = (await self.client.wait_for(topic, lambda f: f.get("kind") == "queue.changed" and f["data"]["pending"], timeout=20))[-1]["data"]
		self.assertEqual({"queued": [], "pending": ["use tabs"]}, told, "every device sees it waiting")
		frames = await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end" and f["data"]["turnId"] != "u1", timeout=30)
		self.assertIn({"queued": [], "pending": []}, [f["data"] for f in frames if f.get("kind") == "queue.changed"], "it leaves the list when the turn takes it")
		history = (await self.client.request("chat.history", {"chatId": chat_id}))["turns"]
		self.assertEqual(["first", "third"], [t["user"]["text"] for t in history[:2]])
		joined = [s for t in history for s in self.segments(t, "message")]
		self.assertEqual(["use tabs"], [s["text"] for s in joined])
		self.assertGreater(joined[0]["atMs"], 0)
		third = history[1]["segments"]
		self.assertEqual("tool", third[third.index(joined[0]) - 1]["type"], "shown after the tool round it came in")
		last = self.model.requests()[-1]["body"]["messages"]
		self.assertEqual(("tool", "user", "use tabs"), (last[-2]["role"], last[-1]["role"], last[-1]["content"]), "the model gets it as a plain message after the results")

	async def test_a_message_during_the_last_answer_still_reaches_the_model(self):
		chat_id, topic = await self.chat()
		long_answer = inline({"text": "word " * 400, "chunk": 4, "delayMs": 150}, {"finish": "stop"})
		self.model.queue(long_answer, text_step("Using tabs."))
		await self.client.request("chat.send", {"chatId": chat_id, "text": "explain"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		await self.client.request("chat.send", {"chatId": chat_id, "text": "use tabs"})
		end = (await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=30))[-1]["data"]
		self.assertEqual("finished", end["stop"])
		last = self.model.requests()[-1]["body"]["messages"]
		self.assertEqual("use tabs", last[-1]["content"], "the answer that would have ended the turn is followed by a step with the message")

	async def test_a_message_the_turn_did_not_take_waits_for_the_next(self):
		chat_id, topic = await self.chat()
		await self.use_model({}, script="long-stream")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "talk"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		await self.client.request("chat.send", {"chatId": chat_id, "text": "and then this"})
		await self.client.request("chat.stop", {"chatId": chat_id})
		frames = await self.client.wait_for(topic, lambda f: f.get("kind") == "turn.end", timeout=20)
		told = [f["data"] for f in frames if f.get("kind") == "queue.changed"][-1]
		self.assertEqual({"queued": ["and then this"], "pending": []}, told, "a stopped turn leaves it queued, not lost")
		with self.assertRaises(RpcFailure) as wrong:
			await self.client.request("chat.send", {"chatId": chat_id, "text": "x", "as": "inject"})
		self.assertEqual("bad_request", wrong.exception.code)

	# --- Persistence -------------------------------------------------------------------------------------------------

	async def test_chats_survive_a_restart_and_an_interrupted_turn_pauses(self):
		chat_id, topic = await self.chat()
		self.model.queue("ok-text")
		await self.turn(chat_id)
		await self.use_model({}, script="long-stream")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "talk"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		self.client.abort()
		self.server.process.kill()
		self.server.process.wait(10)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		summary = await self.summary(chat_id)
		self.assertEqual((2, "paused", "interrupted"), (summary["turnCount"], summary["state"], summary["stateReason"]))
		history = (await self.client.request("chat.history", {"chatId": chat_id}))["turns"]
		self.assertEqual(["finished", "interrupted"], [t["stop"] for t in history])
		self.model.queue("ok-text")
		await self.use_model({})
		await self.client.sub([topic])
		await self.client.next_frame(topic)
		self.assertEqual("finished", (await self.turn(chat_id, "continue"))["stop"], "a paused chat continues with the next message")

	async def test_an_interrupted_agent_turn_goes_on_by_itself(self):
		"""ai.resumeInterrupted is "agent" by default: an Agent turn a crash cut off goes on by itself once the server is
		back, its message IED's (docs/12 "Restart behavior"); an Ask chat waits, as the check above shows."""
		chat_id, topic = await self.chat(mode="agent")
		await self.use_model({}, script="long-stream")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "work"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		self.client.abort()
		self.server.process.kill()
		self.server.process.wait(10)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		deadline = time.time() + 30
		while True:
			history = (await self.client.request("chat.history", {"chatId": chat_id}))["turns"]
			if len(history) == 2:
				break
			self.assertLess(time.time(), deadline, "the cut-off turn did not go on: %r" % [t["stop"] for t in history])
			await asyncio.sleep(0.25)
		self.assertEqual("interrupted", history[0]["stop"])
		self.assertEqual("interrupted", history[1]["user"].get("resumed"), "IED started it, not the owner")
		self.assertIn("cut it off", history[1]["user"]["text"])
		await self.client.request("chat.stop", {"chatId": chat_id})

	async def test_a_chat_file_that_is_not_utf8_still_loads(self):
		"""A running.json written before C4 BUG-384 held a console's code-page bytes as they were, and the JSON reader
		refused it: the chat came back without its turn. Its stray bytes now read as U+FFFD."""
		chat_id, topic = await self.chat()
		await self.use_model({}, script="long-stream")
		await self.client.request("chat.send", {"chatId": chat_id, "text": "talk"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		self.client.abort()
		self.server.process.kill()
		self.server.process.wait(10)
		running = os.path.join(local_state(self.data, self.repo), "chats", chat_id, "running.json")
		with open(running, "rb") as f:
			data = f.read()
		self.assertIn(b'"talk"', data)
		with open(running, "wb") as f:
			f.write(data.replace(b'"talk"', b'"talk \x83 roadmap"', 1))
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		history = (await self.client.request("chat.history", {"chatId": chat_id}))["turns"]
		self.assertEqual(["interrupted"], [t["stop"] for t in history], "the turn the restart interrupted is there")
		self.assertIn("talk " + chr(0xFFFD) + " roadmap", json.dumps(history, ensure_ascii=False))
		self.assertFalse(os.path.exists(running), "and taken in, as any interrupted turn")

	async def test_delete_keeps_the_chat_restorable_until_it_is_purged(self):
		chat_id, topic = await self.chat()
		self.model.queue("ok-text")
		await self.turn(chat_id)
		state = local_state(self.data, self.repo)
		folder = os.path.join(state, "chats", chat_id)
		kept = os.path.join(state, "chats-deleted", chat_id)
		self.assertTrue(os.path.exists(os.path.join(folder, "turns.jsonl")))
		self.assertFalse(os.path.exists(os.path.join(self.repo, ".ied", "local")), "a folder's chats live in the app data, never in the folder")
		await self.client.sub(["chats:w1"])
		await self.client.next_frame("chats:w1")
		reply = await self.client.request("chat.delete", {"chatId": chat_id})
		self.assertFalse(os.path.exists(folder))
		self.assertTrue(os.path.exists(os.path.join(kept, "turns.jsonl")), "kept whole among the deleted chats")
		listed = await self.client.request("chat.list", {"wsId": "w1"})
		self.assertEqual([], [c for c in listed["chats"] if c["chatId"] == chat_id])
		entry = listed["deleted"][0]
		self.assertEqual((chat_id, 1, 30 * DAY_MS), (entry["chatId"], entry["turnCount"], entry["purgeMs"] - entry["deletedMs"]), "kept 30 days by default")
		self.assertEqual(entry, reply["deleted"])
		restored = await self.client.request("chat.restore", {"chatId": chat_id})
		self.assertEqual((chat_id, 1), (restored["chatId"], restored["turnCount"]))
		self.assertFalse(os.path.exists(kept))
		listed = await self.client.request("chat.list", {"wsId": "w1"})
		self.assertEqual(([chat_id], []), ([c["chatId"] for c in listed["chats"]], listed["deleted"]))
		await self.client.sub([topic])
		await self.client.next_frame(topic)
		self.model.queue("ok-text")
		self.assertEqual("finished", (await self.turn(chat_id, "again"))["stop"], "a restored chat goes on")
		await self.client.request("chat.delete", {"chatId": chat_id})
		await self.client.request("chat.purge", {"chatId": chat_id})
		self.assertFalse(os.path.exists(kept))
		listed = await self.client.request("chat.list", {"wsId": "w1"})
		self.assertEqual(([], []), (listed["chats"], listed["deleted"]))
		frames = await self.client.wait_for("chats:w1", lambda f: f.get("kind") == "chat.purged")
		kinds = [f["kind"] for f in frames if f.get("kind") in ("chat.deleted", "chat.restored", "chat.purged")]
		self.assertEqual(["chat.deleted", "chat.restored", "chat.deleted", "chat.purged"], kinds)
		with self.assertRaises(RpcFailure) as gone:
			await self.client.request("chat.restore", {"chatId": chat_id})
		self.assertEqual("not_found", gone.exception.code)

	# --- Reverting (docs/04 "Reverting a chat") ---------------------------------------------------------------------

	def turn_lines(self, chat_id, name="turns.jsonl"):
		path = os.path.join(local_state(self.data, self.repo), "chats", chat_id, name)
		with open(path, encoding="utf-8") as f:
			return [json.loads(line) for line in f if line.strip()]

	async def test_a_revert_drops_the_turn_and_those_after_it_and_keeps_them(self):
		chat_id, topic = await self.chat(title="Reverted")
		for word in ("one", "two", "three"):
			self.model.queue(text_step("Answer " + word + "."))
			self.assertEqual("finished", (await self.turn(chat_id, word))["stop"])
		history = (await self.client.request("chat.history", {"chatId": chat_id}))["turns"]
		# what compression shows of a kept turn and of a dropped one (context.json), as a restart reads it
		self.client.abort()
		self.server.stop(remove_data=False)
		view = os.path.join(local_state(self.data, self.repo), "chats", chat_id, "context.json")
		write(view, json.dumps({"messages": [{"turn": history[0]["turnId"], "at": 0, "shown": "one, shown shorter"}, {"turn": history[1]["turnId"], "at": 0, "shown": "two, shown shorter"}]}))
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		await self.client.sub([topic])
		await self.client.next_frame(topic)
		reply = await self.client.request("chat.revert", {"chatId": chat_id, "turnId": history[1]["turnId"]})
		self.assertEqual((history[1]["turnId"], 2), (reply["turnId"], reply["dropped"]))
		self.assertTrue(reply["file"].startswith("reverted/") and reply["file"].endswith("-" + history[1]["turnId"] + ".jsonl"), reply)
		self.assertEqual([history[0]["turnId"]], [t["turnId"] for t in (await self.client.request("chat.history", {"chatId": chat_id}))["turns"]])
		self.assertEqual([history[0]["turnId"]], [t["turnId"] for t in self.turn_lines(chat_id)], "turns.jsonl keeps the turns before")
		moved = self.turn_lines(chat_id, reply["file"])
		self.assertEqual([history[1]["turnId"], history[2]["turnId"]], [t["turnId"] for t in moved], "the dropped turns are kept whole, never deleted")
		self.assertTrue(moved[0]["messages"], "with what the model was sent")
		told = (await self.client.wait_for(topic, lambda f: f.get("kind") == "chat.reverted"))[-1]["data"]
		self.assertEqual((history[1]["turnId"], 2), (told["turnId"], told["dropped"]))
		self.assertEqual([history[0]["turnId"]], [t["turnId"] for t in told["snapshot"]["turns"]], "every client's transcript gets the chat as it is now")
		self.assertEqual((1, "idle"), (told["snapshot"]["turnCount"], told["snapshot"]["state"]))
		self.assertTrue(told["snapshot"]["context"], "the meter is made again from the turns kept")
		self.assertEqual(1, (await self.summary(chat_id))["turnCount"])
		self.assertEqual([history[0]["turnId"]], [m["turn"] for m in read_json_file(view)["messages"]], "context.json keeps the turns kept only")
		header = read_json_file(os.path.join(os.path.dirname(view), "chat.json"))
		self.assertEqual((0, 0), (header.get("lastPromptTokens", 0), header.get("promptHead", 0)), "what the server's cache held is forgotten")
		self.model.queue(text_step("Answer two again."))
		self.assertEqual("finished", (await self.turn(chat_id, "two again"))["stop"])
		said = [m["content"] for m in self.model.requests()[-1]["body"]["messages"] if m["role"] in ("user", "assistant")]
		self.assertEqual(["one, shown shorter", "Answer one.", "two again"], [s.strip() for s in said], "the model is sent only what the chat kept, as compression shows it")
		turn_ids = [t["turnId"] for t in (await self.client.request("chat.history", {"chatId": chat_id}))["turns"]]
		self.assertNotIn(turn_ids[1], [t["turnId"] for t in moved], "a new turn never takes a dropped turn's id")
		self.client.abort()
		self.server.stop(remove_data=False)
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		self.assertEqual(turn_ids, [t["turnId"] for t in (await self.client.request("chat.history", {"chatId": chat_id}))["turns"]], "a restart reads the chat as reverted")
		self.assertEqual(2, len(self.turn_lines(chat_id, reply["file"])), "and the dropped turns are still kept")

	async def test_a_revert_stops_a_running_turn_first(self):
		chat_id, topic = await self.chat()
		self.model.queue(text_step("First."))
		await self.turn(chat_id, "first")
		await self.use_model({}, script="long-stream")
		started = await self.client.request("chat.send", {"chatId": chat_id, "text": "talk"})
		await self.client.wait_for(topic, lambda f: f.get("kind") == "segment.delta", timeout=20)
		reply = await self.client.request("chat.revert", {"chatId": chat_id, "turnId": started["turnId"]})
		self.assertEqual(1, reply["dropped"])
		frames = await self.client.wait_for(topic, lambda f: f.get("kind") == "chat.reverted")
		self.assertEqual(["user_cancelled"], [f["data"]["stop"] for f in frames if f.get("kind") == "turn.end" and f["data"]["turnId"] == started["turnId"]], "stopped as chat.stop stops it")
		summary = await self.summary(chat_id)
		self.assertEqual((1, "idle"), (summary["turnCount"], summary["state"]))
		self.assertFalse(os.path.exists(os.path.join(local_state(self.data, self.repo), "chats", chat_id, "running.json")))
		with self.assertRaises(RpcFailure) as gone:
			await self.client.request("chat.revert", {"chatId": chat_id, "turnId": started["turnId"]})
		self.assertEqual("not_found", gone.exception.code, "a turn reverted already")

	async def test_a_deleted_chat_is_purged_once_kept_its_days(self):
		old_id, _ = await self.chat()
		new_id, _ = await self.chat()
		await self.client.request("settings.set", {"tier": "app", "key": "ai.chats.keepDeletedDays", "value": 2})
		await self.client.request("chat.delete", {"chatId": old_id})
		await self.client.request("chat.delete", {"chatId": new_id})
		self.client.abort()
		self.server.stop(remove_data=False)
		state = local_state(self.data, self.repo)
		marker = os.path.join(state, "chats-deleted", old_id, "deleted.json")
		with open(marker, encoding="utf-8") as f:
			deleted_ms = json.load(f)["deletedMs"]
		write(marker, json.dumps({"deletedMs": deleted_ms - 3 * DAY_MS}))
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		deleted = (await self.client.request("chat.list", {"wsId": "w1"}))["deleted"]
		self.assertEqual([new_id], [d["chatId"] for d in deleted], "the one kept past ai.chats.keepDeletedDays went at load")
		self.assertEqual(2 * DAY_MS, deleted[0]["purgeMs"] - deleted[0]["deletedMs"])
		self.assertFalse(os.path.exists(os.path.join(state, "chats-deleted", old_id)))

	async def test_an_archived_chat_is_kept_apart_for_good_until_unarchived_or_deleted(self):
		chat_id, topic = await self.chat()
		self.model.queue("ok-text")
		await self.turn(chat_id)
		state = local_state(self.data, self.repo)
		archived_folder = os.path.join(state, "chats-archived", chat_id)
		await self.client.sub(["chats:w1"])
		await self.client.next_frame("chats:w1")
		await self.client.request("settings.set", {"tier": "app", "key": "ai.chats.keepDeletedDays", "value": 1})
		reply = await self.client.request("chat.archive", {"chatId": chat_id})
		self.assertTrue(os.path.exists(os.path.join(archived_folder, "turns.jsonl")), "kept whole among the archived chats")
		self.assertFalse(os.path.exists(os.path.join(state, "chats", chat_id)))
		listed = await self.client.request("chat.list", {"wsId": "w1"})
		self.assertEqual(([], [], [chat_id]), ([c["chatId"] for c in listed["chats"]], listed["deleted"], [a["chatId"] for a in listed["archived"]]))
		self.assertEqual(listed["archived"][0], reply["archived"])
		self.assertNotIn("purgeMs", reply["archived"], "no time limit")
		# Archived long ago, it is still there after a restart: the keeper purges only the deleted.
		self.client.abort()
		self.server.stop(remove_data=False)
		marker = os.path.join(archived_folder, "archived.json")
		with open(marker, encoding="utf-8") as f:
			archived_ms = json.load(f)["archivedMs"]
		write(marker, json.dumps({"archivedMs": archived_ms - 400 * DAY_MS}))
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		listed = await self.client.request("chat.list", {"wsId": "w1"})
		self.assertEqual(([chat_id], 1), ([a["chatId"] for a in listed["archived"]], listed["archived"][0]["turnCount"]), "kept past ai.chats.keepDeletedDays")
		await self.client.sub(["chats:w1"])
		await self.client.next_frame("chats:w1")
		back = await self.client.request("chat.unarchive", {"chatId": chat_id})
		self.assertEqual((chat_id, 1), (back["chatId"], back["turnCount"]))
		self.assertFalse(os.path.exists(archived_folder))
		await self.client.sub([topic])
		await self.client.next_frame(topic)
		self.model.queue("ok-text")
		self.assertEqual("finished", (await self.turn(chat_id, "again"))["stop"], "an unarchived chat goes on")
		await self.client.request("chat.archive", {"chatId": chat_id})
		deleted = (await self.client.request("chat.delete", {"chatId": chat_id}))["deleted"]
		self.assertEqual((chat_id, 1 * DAY_MS), (deleted["chatId"], deleted["purgeMs"] - deleted["deletedMs"]), "deleted from the archive: kept its days among the deleted")
		listed = await self.client.request("chat.list", {"wsId": "w1"})
		self.assertEqual(([], [chat_id]), (listed["archived"], [d["chatId"] for d in listed["deleted"]]))
		self.assertTrue(os.path.exists(os.path.join(state, "chats-deleted", chat_id, "deleted.json")))
		self.assertFalse(os.path.exists(os.path.join(state, "chats-deleted", chat_id, "archived.json")))
		frames = await self.client.wait_for("chats:w1", lambda f: f.get("kind") == "chat.deleted")
		kinds = [f["kind"] for f in frames if f.get("kind") in ("chat.archived", "chat.restored", "chat.deleted")]
		self.assertEqual(["chat.restored", "chat.archived", "chat.deleted"], kinds)
		with self.assertRaises(RpcFailure) as gone:
			await self.client.request("chat.unarchive", {"chatId": chat_id})
		self.assertEqual("not_found", gone.exception.code)

	async def test_chats_an_older_server_left_in_the_folder_move_to_the_app_data(self):
		chat_id, _ = await self.chat()
		self.model.queue("ok-text")
		await self.turn(chat_id)
		self.client.abort()
		self.server.stop(remove_data=False)
		state = local_state(self.data, self.repo)
		os.makedirs(os.path.join(self.repo, ".ied", "local"))
		shutil.move(os.path.join(state, "chats"), os.path.join(self.repo, ".ied", "local", "chats"))
		write(os.path.join(self.repo, ".ied", "local", "lsp-options", "Game.json"), "{}")
		self.server = self.start_server()
		self.assertTrue(self.server.started, self.server.error)
		await self.connect()
		chats = (await self.client.request("chat.list", {"wsId": "w1"}))["chats"]
		self.assertIn(chat_id, [c["chatId"] for c in chats], "the chat is still there")
		self.assertTrue(os.path.exists(os.path.join(state, "chats", chat_id, "turns.jsonl")), "moved to the app data")
		self.assertEqual(["lsp-options"], os.listdir(os.path.join(self.repo, ".ied", "local")), "what is not IED's own stays")
