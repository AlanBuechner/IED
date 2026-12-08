"""Projects on other machines (docs/37): a chat on one machine (desktop) lists the owner's machines and runs commands on
another (laptop) through the config server - in a copy of its workspace that machine_run sends first (only what the
other side lacks moves, files the workspace no longer has are removed, what a command made there stays), or in a
project the laptop exposes; a failing command, a time limit and a stopped chat end there; an unknown machine or project
says what there is."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

from server import EXECUTABLE_ENV, REPO, IedServer
from test_chat import ChatCase, call_step, text_step, write

TURN_SECONDS = 300
WINDOWS = os.name == "nt"


def show(path):
	"""A shell command printing a file of the folder it runs in."""
	return ("type " + path.replace("/", "\\")) if WINDOWS else ("cat " + path)


def write_json(path, value):
	write(path, json.dumps(value, indent="\t"))


class MachineRunTests(ChatCase):
	def start_server(self):
		# The chat's server is the machine "desktop": a config server first, then its app settings joining it.
		if not getattr(self, "config_server", None):
			shutil.copytree(os.path.join(REPO, "plugins", "machines"), os.path.join(self.home, "plugins", "machines"))
			self.config = os.path.join(self.root, "config")
			self.tokens = {name: self.make_token(name) for name in ("desktop", "laptop")}
			self.config_server = IedServer(data=os.path.join(self.root, "config-data"), extra=("--home", self.home, "--config-root", self.config))
			self.assertTrue(self.config_server.started, self.config_server.error)
			self.url = "http://127.0.0.1:%d/" % self.config_server.port
			self.exposed = os.path.join(self.root, "Tools")
			write(os.path.join(self.exposed, "readme.txt"), "the laptop's own checkout\n")
			write(os.path.join(self.exposed, "sub", "deep.txt"), "deeper\n")
			self.laptop = self.start_machine("laptop", [{"path": self.exposed}])
			write_json(os.path.join(self.data, "app", "settings.json"), self.machine_settings())
		return IedServer(data=self.data, extra=("--home", self.home, "--workspace", self.repo), env={"IED_CONFIG_TOKEN": self.tokens["desktop"]})

	def machine_settings(self, projects=None):
		settings = {"configServer.url": self.url, "configServer.token": {"env": "IED_CONFIG_TOKEN"}, "machines.enabled": True}
		if projects is not None:
			settings["machines.projects"] = projects
		return settings

	def make_token(self, name):
		made = subprocess.run([os.environ[EXECUTABLE_ENV], "--config-root", self.config, "--config-token", "reader", name, "--data", os.path.join(self.root, "token-data")],
			capture_output=True, text=True, timeout=60)
		self.assertEqual(0, made.returncode, made.stderr)
		return made.stdout.strip()

	def start_machine(self, name, projects):
		data = os.path.join(self.root, name + "-data")
		write_json(os.path.join(data, "app", "settings.json"), self.machine_settings(projects))
		server = IedServer(data=data, extra=("--home", self.home), env={"IED_CONFIG_TOKEN": self.tokens[name]})
		self.assertTrue(server.started, server.error)
		return server

	def tearDown(self):
		for server in (getattr(self, "laptop", None), getattr(self, "config_server", None)):
			if server:
				server.stop(remove_data=False)
		super().tearDown()

	async def asyncSetUp(self):
		await super().asyncSetUp()
		listed = None
		for _ in range(240):
			reply = self.config_server.request("GET", "/config/v1/machines", None, {"Authorization": "Bearer " + self.tokens["laptop"]})
			listed = {m["name"]: m["online"] for m in json.loads(reply.body)["machines"]}
			if listed == {"desktop": True, "laptop": True}:
				break
			await asyncio.sleep(0.25)
		self.assertEqual({"desktop": True, "laptop": True}, listed, "both machines joined")

	async def results(self, *calls, permission="auto"):
		chat_id, _ = await self.chat(permission=permission)
		self.model.queue(*[call_step(name, args, call_id) for call_id, name, args in calls], text_step("Done."))
		self.assertEqual("finished", (await self.turn(chat_id, timeout=TURN_SECONDS))["stop"])
		sent = self.model.requests()[-1]["body"]["messages"]
		return {m["tool_call_id"]: m["content"] for m in sent if m["role"] == "tool"}

	def copies(self):
		return os.path.join(self.root, "laptop-data", "plugins", "ied.machines", "copies", "desktop")

	async def test_machines_are_listed_and_a_copy_is_sent_and_run(self):
		write(os.path.join(self.repo, "notes", "plan.txt"), "first plan\n")
		# Larger than a pack (8 MiB): it goes in segments across two packs.
		large = os.urandom(12 * 1024 * 1024)
		os.makedirs(os.path.join(self.repo, "assets"), exist_ok=True)
		with open(os.path.join(self.repo, "assets", "large.bin"), "wb") as f:
			f.write(large)
		results = await self.results(
			("l1", "machine_list", {}),
			("r1", "machine_run", {"machine": "laptop", "command": show("notes/plan.txt")}),
			("r2", "machine_run", {"machine": "laptop", "command": "mkdir build && echo made > build" + ("\\" if WINDOWS else "/") + "out.txt && echo ok"}))
		self.assertIn("This machine: desktop - online", results["l1"])
		self.assertIn("- desktop (this one): online", results["l1"])
		self.assertIn("- laptop: online", results["l1"])
		self.assertIn("projects: Tools", results["l1"], "what the laptop exposes")
		self.assertIn("exit 0", results["r1"])
		self.assertIn("first plan", results["r1"], "the command ran in the copy of the workspace")
		first = re.search(r"sent (\d+) of (\d+) files", results["r1"])
		self.assertTrue(first and first.group(1) == first.group(2) and int(first.group(1)) >= 2, results["r1"])
		self.assertIn("sent 0 of %s files" % first.group(2), results["r2"], "nothing changed: nothing moves")
		copies = os.listdir(self.copies())
		folder = [c for c in copies if os.path.isdir(os.path.join(self.copies(), c))]
		self.assertEqual(1, len(folder), copies)
		copy = os.path.join(self.copies(), folder[0])
		self.assertTrue(os.path.isfile(os.path.join(copy, "build", "out.txt")))
		with open(os.path.join(copy, "assets", "large.bin"), "rb") as f:
			self.assertEqual(hashlib.sha256(large).hexdigest(), hashlib.sha256(f.read()).hexdigest(), "the large file whole")
		self.assertIn("12.0 MB", results["r1"], "what was sent")
		# A changed file, a new one and a removed one: only those move; what the command made stays.
		write(os.path.join(self.repo, "notes", "plan.txt"), "second plan\n")
		write(os.path.join(self.repo, "notes", "extra.txt"), "extra\n")
		os.remove(os.path.join(self.repo, "src", "main.c"))
		results = await self.results(("r3", "machine_run", {"machine": "laptop", "command": show("notes/plan.txt") + " && " + show("notes/extra.txt")}))
		self.assertIn("second plan", results["r3"])
		self.assertIn("extra", results["r3"])
		self.assertIn("sent 2 of %s files" % first.group(2), results["r3"], results["r3"])
		self.assertIn("removed 1", results["r3"])
		self.assertFalse(os.path.exists(os.path.join(copy, "src", "main.c")), "a file the workspace no longer has is gone")
		self.assertTrue(os.path.isfile(os.path.join(copy, "build", "out.txt")), "a command's output stays")

	async def test_a_workspace_of_many_files(self):
		# 4500 files: the list of the hashes the laptop lacks is larger than a relayed answer may carry, so it comes as a blob.
		for i in range(4500):
			write(os.path.join(self.repo, "many", "d%02d" % (i % 50), "f%04d.txt" % i), "file %d\n" % i)
		results = await self.results(("m1", "machine_run", {"machine": "laptop", "command": show("many/d49/f4499.txt")}))
		self.assertIn("exit 0", results["m1"], results["m1"])
		self.assertIn("file 4499", results["m1"])
		sent = re.search(r"sent (\d+) of (\d+) files", results["m1"])
		self.assertTrue(sent and int(sent.group(1)) >= 4500 and sent.group(1) == sent.group(2), results["m1"])

	async def test_a_project_the_machine_exposes_and_failures(self):
		results = await self.results(
			("p1", "machine_run", {"machine": "laptop", "project": "Tools", "command": show("readme.txt")}),
			("p2", "machine_run", {"machine": "laptop", "project": "Tools", "cwd": "sub", "command": show("deep.txt")}),
			("f1", "machine_run", {"machine": "laptop", "project": "Tools", "command": "echo failing && exit 3"}),
			("t1", "machine_run", {"machine": "laptop", "project": "Tools", "command": ("ping -n 30 127.0.0.1 > nul" if WINDOWS else "sleep 30"), "timeout_s": 2}),
			("n1", "machine_run", {"machine": "nobody", "command": "echo hi"}),
			("n2", "machine_run", {"machine": "laptop", "project": "Nope", "command": "echo hi"}))
		self.assertIn("exit 0", results["p1"])
		self.assertIn("the laptop's own checkout", results["p1"])
		self.assertIn("its project: " + self.exposed.replace("\\", "/"), results["p1"].replace("\\", "/"))
		self.assertIn("deeper", results["p2"])
		self.assertIn("exit 3", results["f1"])
		self.assertIn("failing", results["f1"])
		self.assertIn("ended after its 2 s (timeout_s)", results["t1"])
		self.assertIn("no machine is named nobody", results["n1"])
		self.assertIn("- laptop: online", results["n1"], "it says which machines there are")
		self.assertIn("exposes no project named Nope; it exposes Tools", results["n2"])
