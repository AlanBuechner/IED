"""The owner's machines (docs/37): masters that follow one config server and joined (machines.enabled) put their cards
there under their reader tokens' names and follow their inboxes; a call another machine makes reaches the callee's
inbox, the callee's master answers it (here the host's own machine.ping) and the caller's request gets the reply. The
list says who is online, each master's `server` topic follows it, a machine that turns machines.enabled off leaves,
and a config server that restarts gets every card again. Blobs carry files between machines."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time

from frames import FrameChecker
from routed import RoutedClient
from server import EXECUTABLE_ENV, REPO, IedServer, ServerTestCase


def write_json(path, value):
	os.makedirs(os.path.dirname(path), exist_ok=True)
	with open(path, "w", encoding="utf-8", newline="") as f:
		f.write(json.dumps(value, indent="\t"))


def free_port():
	import socket
	with socket.socket() as s:
		s.bind(("127.0.0.1", 0))
		return s.getsockname()[1]


class MachinesTestCase(ServerTestCase):
	"""A config server and the masters that join it, each with a reader token named for it."""

	def setUp(self):
		self.root = tempfile.mkdtemp(prefix="ied-machines-")
		self.home = os.path.join(self.root, "home")
		self.config = os.path.join(self.root, "config")
		shutil.copytree(os.path.join(REPO, "shared", "host-api", "schemas"), os.path.join(self.home, "shared", "host-api", "schemas"))
		self.servers = []
		self.clients = []
		self.tokens = {name: self.make_token("reader", name) for name in ("desktop", "laptop")}
		self.admin = self.make_token("admin", "deploy")

	def tearDown(self):
		for server in self.servers:
			server.stop()
		shutil.rmtree(self.root, ignore_errors=True)

	async def asyncTearDown(self):
		for client in self.clients:
			self.assertEqual([], client.violations)
			client.abort()

	def make_token(self, role, name):
		made = subprocess.run([os.environ[EXECUTABLE_ENV], "--config-root", self.config, "--config-token", role, name, "--data", os.path.join(self.root, "token-data")],
			capture_output=True, text=True, timeout=60)
		self.assertEqual(0, made.returncode, made.stderr)
		return made.stdout.strip()

	def start(self, name, extra=(), env=None, port=0):
		server = IedServer(data=os.path.join(self.root, name + "-data"), port=port, extra=("--home", self.home, "--app-data", os.path.join(self.root, name + "-app")) + tuple(extra), env=env)
		self.assertTrue(server.started, server.error)
		self.servers.append(server)
		return server

	def start_config(self, port=0):
		self.config_server = self.start("config", ("--config-root", self.config), port=port)
		self.url = "http://127.0.0.1:%d/" % self.config_server.port
		return self.config_server

	def start_machine(self, name, enabled=True, projects=None):
		settings = {"configServer.url": self.url, "configServer.token": {"env": "IED_CONFIG_TOKEN"}, "machines.enabled": enabled}
		if projects is not None:
			settings["machines.projects"] = projects
		write_json(os.path.join(self.root, name + "-app", "settings.json"), settings)
		return self.start(name, env={"IED_CONFIG_TOKEN": self.tokens[name]})

	async def connect(self, server):
		if not getattr(server, "cookie", None):
			server.cookie = server.sign_in()
		client = await RoutedClient.connect(server.ws_url, FrameChecker(), headers={"Cookie": server.cookie})
		self.clients.append(client)
		return client

	def api(self, method, path, token, body=None):
		if isinstance(body, (dict, list)):
			body = json.dumps(body).encode("utf-8")
		elif isinstance(body, str):
			body = body.encode("utf-8")
		return self.config_server.request(method, "/config/v1/" + path, body, {"Authorization": "Bearer " + token})

	def listed(self):
		reply = self.api("GET", "machines", self.admin)
		self.assertEqual(200, reply.status, reply.text())
		return {m["name"]: m for m in json.loads(reply.body)["machines"]}

	async def until(self, what, check, seconds=60):
		deadline = time.monotonic() + seconds
		while True:
			value = check()
			if asyncio.iscoroutine(value):
				value = await value
			if value:
				return value
			if time.monotonic() > deadline:
				self.fail("%s: not within %d s" % (what, seconds))
			await asyncio.sleep(0.25)

	async def machines_state(self, client, wanted, seconds=60):
		"""The server topic's `machines` once its state is `wanted`."""
		await client.sub(["server"])
		state = (await client.next_frame("server"))["data"].get("machines")
		deadline = time.monotonic() + seconds
		while not state or state["state"] != wanted:
			left = deadline - time.monotonic()
			if left <= 0:
				self.fail("the machines' state never became %s: %s" % (wanted, state))
			frame = await client.next_frame("server", left)
			if frame.get("kind") == "machines.changed":
				state = frame["data"]
		return state

	async def join_both(self):
		self.start_config()
		project = os.path.join(self.root, "projects", "Claymore")
		os.makedirs(project)
		self.desktop = self.start_machine("desktop")
		self.laptop = self.start_machine("laptop", projects=[{"path": project}])
		await self.until("both machines online", lambda: all(name in self.listed() and self.listed()[name]["online"] for name in ("desktop", "laptop")))
		return project


class MachinesTests(MachinesTestCase):
	async def test_machines_join_and_are_listed_with_their_cards(self):
		project = await self.join_both()
		listed = self.listed()
		card = listed["laptop"]["card"]
		self.assertIn(card["os"], ("windows", "linux"))
		self.assertEqual("x64", card["arch"])
		self.assertGreater(card["cpus"], 0)
		self.assertGreater(card["memoryMb"], 0)
		self.assertTrue(card["ied"]["version"])
		self.assertEqual([{"name": "Claymore", "path": project}], card["projects"], "the projects it exposes")
		self.assertEqual([], listed["desktop"]["card"]["projects"])
		# Each master hears the list on its server topic.
		watcher = await self.connect(self.desktop)
		state = await self.machines_state(watcher, "online")
		self.assertEqual("desktop", state["name"], "named by its token")
		self.assertTrue(state["enabled"])

		async def both():
			state = await watcher.request("machines.state", {})
			return {m["name"] for m in state["machines"] if m["online"]} == {"desktop", "laptop"}
		await self.until("the desktop's list holds both", both)
		self.assertIn("machine-joined", self.security_events(self.config_server))

	def security_events(self, server):
		path = os.path.join(server.data, "logs", "security.log")
		with open(path, encoding="utf-8") as f:
			return f.read()

	async def test_a_call_reaches_the_machine_and_its_reply_comes_back(self):
		await self.join_both()
		reply = self.api("POST", "machines/laptop/call", self.tokens["desktop"], {"method": "machine.ping", "params": {"n": 7}, "timeoutMs": 20000})
		self.assertEqual(200, reply.status, reply.text())
		result = json.loads(reply.body)["result"]
		self.assertTrue(result["pong"])
		self.assertEqual("desktop", result["from"], "the callee is told who called, as the config server names it")
		self.assertEqual({"n": 7}, result["echo"])
		self.assertEqual("linux" if os.name != "nt" else "windows", result["card"]["os"])
		# A method nothing serves there is the callee's refusal, not a relay failure.
		reply = self.api("POST", "machines/laptop/call", self.tokens["desktop"], {"method": "no.such/method"})
		self.assertEqual(200, reply.status, reply.text())
		self.assertEqual("not_found", json.loads(reply.body)["error"]["code"])
		# A machine no one knows, and a malformed call.
		self.assertEqual(404, self.api("POST", "machines/nobody/call", self.tokens["desktop"], {"method": "machine.ping"}).status)
		self.assertEqual(400, self.api("POST", "machines/laptop/call", self.tokens["desktop"], {"method": "a b"}).status)

	async def test_a_machine_that_turns_machines_off_leaves(self):
		await self.join_both()
		watcher = await self.connect(self.laptop)
		await watcher.request("settings.set", {"tier": "app", "key": "machines.enabled", "value": False})
		await self.until("the laptop left", lambda: "laptop" not in self.listed())
		state = await self.machines_state(watcher, "off")
		self.assertFalse(state["enabled"])
		reply = self.api("POST", "machines/laptop/call", self.tokens["desktop"], {"method": "machine.ping"})
		self.assertEqual(404, reply.status, reply.text())
		self.assertIn("machine-left", self.security_events(self.config_server))
		# On again: it joins again.
		await watcher.request("settings.set", {"tier": "app", "key": "machines.enabled", "value": True})
		await self.until("the laptop back", lambda: "laptop" in self.listed() and self.listed()["laptop"]["online"])

	async def test_a_machine_not_joined_is_not_listed_and_says_why(self):
		self.start_config()
		quiet = self.start_machine("laptop", enabled=False)
		watcher = await self.connect(quiet)
		state = await self.machines_state(watcher, "off")
		self.assertFalse(state["enabled"])
		self.assertEqual({}, self.listed())
		# Joined, but the token is not the config server's.
		self.tokens["desktop"] = "f" * 64
		refused = self.start_machine("desktop")
		other = await self.connect(refused)
		state = await self.machines_state(other, "refused")
		self.assertIn("token", state["error"])

	async def test_a_restarted_config_server_gets_every_card_again(self):
		port = free_port()
		self.start_config(port)
		self.desktop = self.start_machine("desktop")
		self.laptop = self.start_machine("laptop")
		await self.until("both online", lambda: len([m for m in self.listed().values() if m["online"]]) == 2)
		self.config_server.stop()
		self.servers.remove(self.config_server)
		watcher = await self.connect(self.laptop)
		await self.machines_state(watcher, "unreachable")
		self.start_config(port)
		# Known from machines.json at once (offline), then online once each puts its card again.
		await self.until("both online again", lambda: len([m for m in self.listed().values() if m["online"]]) == 2, seconds=90)
		reply = self.api("POST", "machines/desktop/call", self.tokens["laptop"], {"method": "machine.ping"})
		self.assertEqual(200, reply.status, reply.text())

	async def test_blobs(self):
		self.start_config()
		data = b"a file on its way to another machine\n"
		digest = hashlib.sha256(data).hexdigest()
		token = self.tokens["laptop"]
		missing = self.api("POST", "blobs/missing", token, [digest])
		self.assertEqual({"missing": [digest]}, json.loads(missing.body))
		self.assertEqual(400, self.config_server.request("PUT", "/config/v1/blobs/" + hashlib.sha256(b"other").hexdigest(), data, {"Authorization": "Bearer " + token}).status, "bytes of another hash")
		put = self.config_server.request("PUT", "/config/v1/blobs/" + digest, data, {"Authorization": "Bearer " + token})
		self.assertEqual(200, put.status, put.text())
		got = self.api("GET", "blobs/" + digest, self.tokens["desktop"])
		self.assertEqual((200, data), (got.status, got.body))
		self.assertEqual({"missing": []}, json.loads(self.api("POST", "blobs/missing", token, [digest]).body))
		self.assertEqual(401, self.config_server.request("GET", "/config/v1/blobs/" + digest, None, {}).status, "a token, as for all of the config API")
		# The blobs live in the data folder, never in the served config folder.
		self.assertFalse(os.path.exists(os.path.join(self.config, "machine-blobs")))
