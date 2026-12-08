// machines.test.js - Settings > Environment > Machines' model (docs/37): the link's words and accent, what a machine's
// card shows, which machines are behind the newest build of their kind, an update job's words, Claude there, and the
// edits of the projects this machine exposes.

import { test, assertEqual } from "./harness.js";
import { addProject, behindNames, claudeOf, defaultName, exposedProjects, isBehind, jobText, linkLook, machineRows, memoryText, newestBuilds, processorText, removeProject, renameProject, systemText } from "../src/shell/machinesmodel.js";

const agoText = (ms, now) => Math.round((now - ms) / 60000) + " min ago";

function machine(name, update, extra) {
	return Object.assign({ name, online: true, lastSeenMs: 0, card: { os: "windows", arch: "x64", cpus: 16, cores: 8, memoryMb: 32678, ied: { version: "0.9.0", install: update ? update.install : "unknown" }, projects: [], plugins: update ? { "ied.machines": { update } } : {} } }, extra || {});
}

test("machines: the link's states", () => {
	assertEqual([linkLook({ state: "online" }).label, linkLook({ state: "online" }).accent], ["Online", "saved"]);
	assertEqual(linkLook({ state: "refused" }).trouble && linkLook({ state: "unreachable" }).trouble, true, "the troubles");
	assertEqual([linkLook({ state: "connecting" }).accent, linkLook({ state: "connecting" }).trouble], ["info", false]);
	assertEqual(linkLook(null).label, "Not joined", "no state is off");
	assertEqual(linkLook({ state: "new" }).label, "new", "a state the page does not know is said as it is");
});

test("machines: what a card says", () => {
	const card = machine("a").card;
	assertEqual(systemText(card), "Windows x64");
	assertEqual(systemText({ os: "linux", arch: "arm64" }), "Linux arm64");
	assertEqual(processorText(card), "8 cores, 16 threads");
	assertEqual(processorText({ cpus: 4, cores: 4 }), "4 cores", "no hyperthreads");
	assertEqual(processorText({ cpus: 1 }), "1 thread", "cores unknown");
	assertEqual(memoryText(32678), "31.9 GB");
	assertEqual(memoryText(512), "512 MB");
	assertEqual(memoryText(0), "");
});

test("machines: Claude there, as the chat plugin's part says it", () => {
	assertEqual(claudeOf({ plugins: { "ied.chat": { claude: { signedIn: true, account: "alan" } } } }), { label: "Signed in (alan)", ok: true });
	assertEqual(claudeOf({ plugins: { "ied.chat": { signedIn: false } } }), { label: "Not signed in", ok: false }, "a flat part");
	assertEqual(claudeOf({ plugins: { "ied.chat": { installed: false } } }), { label: "Not installed", ok: false });
	assertEqual(claudeOf({ plugins: {} }), null, "nothing said");
	assertEqual(claudeOf(null), null);
});

test("machines: the newest build of each kind, and who is behind", () => {
	const machines = [
		machine("desktop", { install: "checkout", commit: "aaa", buildMs: 100, can: true }),
		machine("laptop", { install: "checkout", commit: "bbb", buildMs: 300, can: true }),
		machine("linux", { install: "dist", version: "2026.12.01-ddd", commit: "ddd", buildMs: 50, can: true }),
		machine("old", null),
	];
	const newest = newestBuilds(machines);
	assertEqual(newest.checkout, { buildMs: 300, commit: "bbb", machine: "laptop" });
	assertEqual(newest.dist.machine, "linux");
	assertEqual(isBehind(machines[0], newest), true, "an older checkout");
	assertEqual(isBehind(machines[1], newest), false, "the newest");
	assertEqual(isBehind(machines[2], newest), false, "a release compares with releases alone");
	assertEqual(isBehind(machines[3], newest), false, "a card with no update part");
	const same = [machine("a", { install: "checkout", commit: "x", buildMs: 100 }), machine("b", { install: "checkout", commit: "x", buildMs: 200 })];
	assertEqual(isBehind(same[0], newestBuilds(same)), false, "the same commit is not behind, whatever the times say");
});

test("machines: the rows, this machine first, and Update all", () => {
	const now = 1000000;
	const state = { name: "laptop", machines: [
		machine("desktop", { install: "checkout", commit: "aaa", buildMs: 100, can: true }),
		machine("laptop", { install: "checkout", commit: "bbb", buildMs: 300, can: true }),
		machine("busy", { install: "checkout", commit: "ccc", buildMs: 200, can: true, job: { state: "running", step: "install", startedMs: 5 } }),
		machine("away", { install: "checkout", commit: "ddd", buildMs: 150, can: true }, { online: false, lastSeenMs: now - 240000 }),
		machine("src", { install: "source", commit: "eee", buildMs: 50, can: false, why: "runs from its checkout" }),
	] };
	const rows = machineRows(state, now, agoText);
	assertEqual(rows.map((r) => r.name), ["laptop", "away", "busy", "desktop", "src"], "this machine first, then by name");
	assertEqual(rows[0].self && rows[0].newest && !rows[0].behind, true);
	const byName = Object.fromEntries(rows.map((r) => [r.name, r]));
	assertEqual(byName.away.presence, "Last seen 4 min ago");
	assertEqual(byName.away.canUpdate, false, "an offline machine cannot be asked");
	assertEqual([byName.busy.running, byName.busy.canUpdate, byName.busy.jobText], [true, false, "Updating: nuke install-ied"]);
	assertEqual([byName.src.canUpdate, byName.src.why, byName.src.install], [false, "runs from its checkout", "Source"]);
	assertEqual(byName.desktop.commit, "aaa");
	assertEqual(behindNames(rows), ["desktop"], "behind, online, idle and able");
	assertEqual(machineRows({ name: "x", machines: [machine("x", null)] }, now, agoText)[0].why.includes("older build"), true, "a card with no update part says why");
});

test("machines: an update's words", () => {
	assertEqual(jobText({ state: "running", step: "pull" }), "Updating: git pull");
	assertEqual(jobText({ state: "running", step: "installer" }), "Updating: the release's installer");
	assertEqual(jobText({ state: "current" }), "Up to date");
	assertEqual(jobText({ state: "succeeded" }), "Updated, relaunched");
	assertEqual(jobText({ state: "failed", message: "git pull --ff-only failed (exit 1)" }), "Update failed: git pull --ff-only failed (exit 1)");
	assertEqual(jobText(null), "");
});

test("machines: the exposed projects edited", () => {
	assertEqual(exposedProjects([{ path: "C:/a" }, { path: " " }, null, { path: "D:/b", name: "B" }, "x"]), [{ path: "C:/a" }, { path: "D:/b", name: "B" }], "what reads as a project");
	assertEqual(exposedProjects(null), []);
	assertEqual(defaultName("C:\\Games\\Claymore\\"), "Claymore");
	assertEqual(defaultName("/home/a/Claymore/Claymore.iedsln"), "Claymore", "a solution file's folder");
	let list = [];
	list = addProject(list, " C:\\Games\\Claymore ").list;
	assertEqual(list, [{ path: "C:\\Games\\Claymore" }], "trimmed, named by its folder");
	assertEqual(addProject(list, "c:/games/claymore/").error.includes("exposed already"), true, "the same folder, written otherwise");
	assertEqual(addProject(list, "D:/Other/Claymore").error.includes("named 'Claymore'"), true, "two of one name");
	list = addProject(list, "D:/Other/Claymore", "Claymore2").list;
	assertEqual(list[1], { path: "D:/Other/Claymore", name: "Claymore2" });
	assertEqual(addProject(list, "").error.includes("Type the folder"), true);
	assertEqual(renameProject(list, 0, "Claymore2").error.includes("named 'Claymore2'"), true, "a rename onto another's name");
	assertEqual(renameProject(list, 1, "").error.includes("named 'Claymore'"), true, "back to the folder's name, which another has");
	assertEqual(renameProject(list, 0, "Game").list[0], { path: "C:\\Games\\Claymore", name: "Game" });
	assertEqual(renameProject(list, 0, "Claymore").list[0], { path: "C:\\Games\\Claymore" }, "the folder's own name keeps none");
	assertEqual(removeProject(list, 0), [list[1]]);
});
