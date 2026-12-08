"""IED on every machine (docs/37 "IED on every machine"): each machine's card says its build under the ied.machines
plugin's part (`update`: its kind of install, commit, the build's time, whether it can update itself and why not), and
`ied.machines/update` updates it as its install allows - refused with why for one that cannot, the plan of a release's
installer (dryRun: a check never downloads a release), a checkout's `git pull --ff-only` then developer mode's install
build (ied.developer.install), which a fake checkout fails, so nothing relaunches. The settings page asks through its
own master (`ied.machines/updateMachine`), and machines.autoUpdate updates by itself once another machine of the same
kind announces a newer build."""

import http.server
import json
import os
import shutil
import subprocess
import threading
import time

from server import REPO
from test_machines import MachinesTestCase, write_json

GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def git(cwd, *args):
	done = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True, env=GIT_ENV, timeout=60)
	assert done.returncode == 0, done.stderr
	return done.stdout.strip()


class MachineUpdatesTests(MachinesTestCase):
	def setUp(self):
		super().setUp()
		self.homes = {}

	def home_for(self, name, record=None):
		"""A home of the machine's own: the schemas, the plugins that serve updates, and its install.json."""
		home = os.path.join(self.root, name + "-home")
		shutil.copytree(os.path.join(REPO, "shared", "host-api", "schemas"), os.path.join(home, "shared", "host-api", "schemas"))
		for plugin in ("machines", "developer"):
			shutil.copytree(os.path.join(REPO, "plugins", plugin), os.path.join(home, "plugins", plugin), ignore=shutil.ignore_patterns("code"))
		if record is not None:
			write_json(os.path.join(home, "install.json"), record)
		self.homes[name] = home
		return home

	def start_machine(self, name, enabled=True, projects=None, record=None, auto=False):
		home = self.home_for(name, record)
		settings = {"configServer.url": self.url, "configServer.token": {"env": "IED_CONFIG_TOKEN"}, "machines.enabled": enabled, "machines.autoUpdate": auto}
		write_json(os.path.join(self.root, name + "-app", "settings.json"), settings)
		previous = self.home
		self.home = home
		try:
			return self.start(name, env={"IED_CONFIG_TOKEN": self.tokens[name]})
		finally:
			self.home = previous

	def call(self, caller, machine, method, params=None, timeout_ms=20000):
		reply = self.api("POST", "machines/%s/call" % machine, self.tokens[caller], {"method": method, "params": params or {}, "timeoutMs": timeout_ms})
		self.assertIn(reply.status, (200, 502), reply.text())
		return json.loads(reply.body)

	async def update_part(self, name, check=lambda part: True, seconds=60):
		"""The machine's card's update part once `check` holds."""
		def ready():
			listed = self.listed()
			part = listed.get(name, {}).get("card", {}).get("plugins", {}).get("ied.machines", {}).get("update")
			return part if part and check(part) else None
		return await self.until("%s's update part" % name, ready, seconds)

	async def job_end(self, caller, machine, seconds=120):
		async def ended():
			state = self.call(caller, machine, "ied.machines/updateState").get("result") or {}
			job = state.get("job")
			return state if job and job["state"] != "running" else None
		return await self.until("%s's update to end" % machine, ended, seconds)

	def checkout(self, name):
		"""A bare remote and a clone of it shaped like IED's checkout (.git, C4/C4Lib/src, src/nuke.toml): (remote, clone)."""
		remote = os.path.join(self.root, name + "-remote.git")
		seed = os.path.join(self.root, name + "-seed")
		os.makedirs(os.path.join(seed, "C4", "C4Lib", "src"))
		os.makedirs(os.path.join(seed, "src"))
		with open(os.path.join(seed, "C4", "C4Lib", "src", "keep.txt"), "w") as f:
			f.write("x\n")
		with open(os.path.join(seed, "src", "nuke.toml"), "w") as f:
			f.write("[project]\n")
		git(seed, "init", "-q", "-b", "main")
		git(seed, "add", "-A")
		git(seed, "commit", "-q", "-m", "first")
		git(self.root, "clone", "-q", "--bare", seed, remote)
		clone = os.path.join(self.root, name + "-checkout")
		git(self.root, "clone", "-q", remote, clone)
		self.seed = seed
		return remote, clone

	def push_commit(self, message):
		with open(os.path.join(self.seed, "change.txt"), "a") as f:
			f.write(message + "\n")
		git(self.seed, "add", "-A")
		git(self.seed, "commit", "-q", "-m", message)
		git(self.seed, "push", "-q", os.path.join(self.root, os.path.basename(self.seed).replace("-seed", "-remote.git")), "main")

	async def test_an_install_that_cannot_update_says_why(self):
		self.start_config()
		self.desktop = self.start_machine("desktop")
		self.laptop = self.start_machine("laptop")
		part = await self.update_part("laptop")
		self.assertEqual("unknown", part["install"])
		self.assertFalse(part["can"])
		self.assertIn("install.json", part["why"])
		self.assertFalse(part["auto"])
		answer = self.call("desktop", "laptop", "ied.machines/update")
		self.assertIn("error", answer, answer)
		self.assertIn("cannot update its IED", answer["error"]["message"])
		self.assertIn("install.json", answer["error"]["message"])
		state = self.call("desktop", "laptop", "ied.machines/updateState")["result"]
		self.assertEqual("unknown", state["build"]["install"])
		self.assertNotIn("job", state, "nothing ran")
		# The settings page asks its own master, which asks the other machine through the relay.
		page = await self.connect(self.desktop)
		with self.assertRaises(Exception) as refused:
			await page.request("ied.machines/updateMachine", {"machine": "laptop"})
		self.assertIn("install.json", str(refused.exception))
		with self.assertRaises(Exception) as offline:
			await page.request("ied.machines/updateMachine", {"machine": "nobody"})
		self.assertTrue(str(offline.exception), "a machine no one knows is said")

	async def test_a_release_plans_its_installer(self):
		self.start_config()
		self.desktop = self.start_machine("desktop")
		record = {"product": "ied", "name": "IED", "version": "2026.12.01-c0ffee12", "commit": "c0ffee12" + "0" * 32, "built": "2026-12-01T08:30:00+00:00",
			"installedMs": 1, "dist": {"server": "http://gitea.lan:3000/", "owner": "alan", "platform": "windows-x64", "archives": {}}}
		self.laptop = self.start_machine("laptop", record=record)
		part = await self.update_part("laptop")
		self.assertEqual(("dist", True, "2026.12.01-c0ffee12"), (part["install"], part["can"], part["version"]))
		self.assertEqual(1796113800000, part["buildMs"], "the release's time: 2026-12-01T08:30:00Z")
		plan = self.call("desktop", "laptop", "ied.machines/update", {"dryRun": True})["result"]["plan"]
		self.assertEqual(["check", "installer", "relaunch"], [step["kind"] for step in plan])
		self.assertEqual(["http://gitea.lan:3000/api/packages/alan/generic/ied/latest/release.json"], plan[0]["argv"], "latest's release.json is read first")
		installer = plan[1]
		windows = os.name == "nt"
		url = "http://gitea.lan:3000/api/packages/alan/generic/ied/latest/" + ("install.ps1" if windows else "install.sh")
		self.assertIn(url, installer["argv"][-1])
		self.assertEqual("powershell.exe" if windows else "sh", installer["argv"][0])
		self.assertEqual(["DIST_DIR=" + self.homes["laptop"]], installer["env"], "into this install's folder")
		# The page's form of it, through the desktop's master.
		page = await self.connect(self.desktop)
		asked = await page.request("ied.machines/updateMachine", {"machine": "laptop", "dryRun": True})
		self.assertEqual(plan, asked["plan"])
		self.assertNotIn("job", self.call("desktop", "laptop", "ied.machines/updateState")["result"], "a dry run runs nothing")

	async def test_a_release_never_goes_back_to_an_older_latest(self):
		# The server's latest is older than the release this machine runs (a test release): the update installs nothing.
		served = {"/api/packages/alan/generic/ied/latest/release.json": json.dumps({"product": "ied", "version": "2026.11.22-2aab6cf2",
			"commit": "2aab6cf2" + "0" * 32, "built": "2026-11-22T19:09:40+00:00"}).encode()}

		class Release(http.server.BaseHTTPRequestHandler):
			def do_GET(self):
				body = served.get(self.path)
				self.send_response(200 if body else 404)
				self.send_header("Content-Length", str(len(body or b"")))
				self.end_headers()
				self.wfile.write(body or b"")

			def log_message(self, *args):
				pass
		gitea = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Release)
		threading.Thread(target=gitea.serve_forever, daemon=True).start()
		self.addCleanup(gitea.shutdown)
		self.start_config()
		self.desktop = self.start_machine("desktop")
		record = {"product": "ied", "name": "IED", "version": "2026.12.08-825afbb7", "commit": "825afbb7" + "0" * 32, "built": "2026-12-08T06:54:37+00:00",
			"installedMs": 1, "dist": {"server": "http://127.0.0.1:%d/" % gitea.server_address[1], "owner": "alan", "platform": "windows-x64", "archives": {}}}
		self.laptop = self.start_machine("laptop", record=record)
		await self.update_part("laptop")
		started = self.call("desktop", "laptop", "ied.machines/update", {})["result"]
		self.assertTrue(started["started"], started)
		deadline = time.monotonic() + 60
		while True:
			job = self.call("desktop", "laptop", "ied.machines/updateState")["result"]["job"]
			if job["state"] != "running" or time.monotonic() > deadline:
				break
			time.sleep(0.5)
		self.assertEqual("current", job["state"], job)
		self.assertIn("the newest release is 2026.11.22-2aab6cf2, not newer than this one (2026.12.08-825afbb7)", job["message"])
		self.assertEqual("check", job["step"], "it stopped at the check: no installer ran")

	async def test_a_checkout_pulls_then_installs(self):
		self.start_config()
		_, clone = self.checkout("laptop")
		head = git(clone, "rev-parse", "HEAD")
		self.desktop = self.start_machine("desktop")
		self.laptop = self.start_machine("laptop", record={"source": clone.replace("\\", "/"), "commit": head, "dirty": False, "installedMs": 1, "complete": True})
		part = await self.update_part("laptop")
		self.assertEqual(("checkout", True, head), (part["install"], part["can"], part["commit"]))
		self.assertEqual(int(git(clone, "show", "-s", "--format=%ct", head)) * 1000, part["buildMs"], "the commit's time")
		# Nothing newer on its remote: the pull brings nothing, nothing is installed.
		started = self.call("desktop", "laptop", "ied.machines/update")["result"]
		self.assertTrue(started["started"])
		self.assertEqual(("running", "desktop"), (started["job"]["state"], started["job"]["from"]))
		state = await self.job_end("desktop", "laptop")
		self.assertEqual("current", state["job"]["state"], state)
		self.assertIn("> git pull --ff-only", state["log"])
		await self.update_part("laptop", lambda p: p.get("job", {}).get("state") == "current")
		# A new commit pushed: pulled, then developer mode's install build runs - and fails in this fake checkout, so
		# nothing is installed and nothing relaunches.
		self.push_commit("second")
		self.call("desktop", "laptop", "ied.machines/update")
		state = await self.job_end("desktop", "laptop")
		self.assertEqual(("failed", "install"), (state["job"]["state"], state["job"]["step"]), state)
		self.assertIn("nothing was installed", state["job"]["message"])
		self.assertNotEqual(head, git(clone, "rev-parse", "HEAD"), "the pull fast-forwarded the checkout")
		self.assertTrue(self.laptop.process.poll() is None, "it did not relaunch")
		failed = await self.update_part("laptop", lambda p: p.get("job", {}).get("state") == "failed")
		self.assertIn("nothing was installed", failed["job"]["message"])

	async def test_auto_update_follows_a_newer_build_of_its_kind(self):
		self.start_config()
		_, older = self.checkout("laptop")
		old_head = git(older, "rev-parse", "HEAD")
		time.sleep(1.1)   # commit times are in seconds
		self.push_commit("newer")
		newer = os.path.join(self.root, "desktop-checkout")
		git(self.root, "clone", "-q", os.path.join(self.root, "laptop-remote.git"), newer)
		new_head = git(newer, "rev-parse", "HEAD")
		self.desktop = self.start_machine("desktop", record={"source": newer.replace("\\", "/"), "commit": new_head, "installedMs": 1})
		self.laptop = self.start_machine("laptop", record={"source": older.replace("\\", "/"), "commit": old_head, "installedMs": 1}, auto=True)
		await self.update_part("desktop", lambda p: p["commit"] == new_head)
		part = await self.update_part("laptop", lambda p: p.get("job") is not None, seconds=120)
		self.assertTrue(part["auto"])
		self.assertTrue(part["job"]["from"].startswith("auto (desktop"), part)
		state = await self.job_end("desktop", "laptop")
		self.assertEqual(("failed", "install"), (state["job"]["state"], state["job"]["step"]), "pulled, then the fake checkout's install fails")
		self.assertEqual(new_head, git(older, "rev-parse", "HEAD"))
		# The desktop, with autoUpdate off, says so and stays as it was.
		desktop = self.call("laptop", "desktop", "ied.machines/updateState")["result"]
		self.assertEqual("machines.autoUpdate is off", desktop["build"].get("autoWhy"))
		self.assertNotIn("job", desktop)
