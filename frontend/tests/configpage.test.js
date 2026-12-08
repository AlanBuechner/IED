// configpage.test.js - the config server page's model (docs/35 "The web page"): where each served setting comes from,
// the tokens as listed and which IEDs follow, a server plugin's code, token names, times.

import { test, assertEqual } from "./harness.js";
import { ago, codeLook, compact, following, machineRows, readSettingsText, settingRows, tokenNameProblem, tokenRows } from "../config/configmodel.js";

test("config page: the machines, online first, and which are behind", () => {
	const now = 10000000;
	const card = (update, extra) => Object.assign({ host: "DESK", os: "windows", arch: "x64", cpus: 16, cores: 8, memoryMb: 32678, ied: { version: "0.9.0", install: "checkout", commit: "abcdef1234567" }, projects: [{ name: "Claymore", path: "C:/c" }], startedMs: now - 60000, plugins: { "ied.machines": { update } } }, extra || {});
	const rows = machineRows([
		{ name: "laptop", online: false, lastSeenMs: now - 180000, card: card({ install: "checkout", commit: "aaa", buildMs: 100 }, { os: "linux", plugins: { "ied.machines": { update: { install: "checkout", commit: "aaa", buildMs: 100 } }, "ied.chat": { claude: { signedIn: true } } } }) },
		{ name: "desktop", online: true, card: card({ install: "checkout", commit: "bbb", buildMs: 200, job: { state: "running", step: "pull" } }) },
	], now);
	assertEqual(rows.map((r) => r.name), ["desktop", "laptop"], "online first");
	assertEqual([rows[0].system, rows[0].processor, rows[0].memory], ["Windows x64", "8 cores, 16 threads", "31.9 GB"]);
	assertEqual(rows[0].ied, "IED 0.9.0 \u00b7 checkout \u00b7 bbb");
	assertEqual([rows[0].behind, rows[1].behind], [false, true], "the older checkout is behind");
	assertEqual(rows[1].seen, "last seen 3 min ago");
	assertEqual([rows[1].system, rows[1].claude], ["Linux x64", "signed in"]);
	assertEqual(rows[0].job.step, "pull");
	assertEqual(rows[0].projects, ["Claymore"]);
	assertEqual([rows[0].startedMs > 0, rows[1].startedMs], [true, 0], "an offline machine's start is not said");
	const release = machineRows([{ name: "r", online: true, card: card({ install: "dist", version: "2026.12.07-c0ffee12", commit: "c0ffee12", buildMs: 1 }) }], now);
	assertEqual(release[0].ied, "IED 0.9.0 \u00b7 release \u00b7 2026.12.07-c0ffee12", "a release's whole version");
	assertEqual(machineRows(null, now), []);
});

test("config page: where each setting comes from", () => {
	const served = { "ai.models": { "a@lan": {}, "b@lan": {} }, "editor.fontSize": 13 };
	const text = "// by hand\n{ \"editor.fontSize\": 13, \"ai.models\": { \"a@lan\": {} } }";
	const plugins = [{ id: "spark.models", published: { "ai.models": { "b@lan": {} } } }, { id: "other", published: {} }];
	assertEqual(settingRows(served, text, plugins).map((r) => [r.key, r.sources, r.members]), [
		["ai.models", ["settings.json", "spark.models"], ["a@lan", "b@lan"]],
		["editor.fontSize", ["settings.json"], null],
	]);
	assertEqual(readSettingsText("{ \"a\": \"// not a comment\" /* gone */ }"), { a: "// not a comment" }, "comments go, strings stay");
	assertEqual(readSettingsText("[1]"), null, "an object only");
	assertEqual(readSettingsText("{"), null);
	assertEqual(settingRows({ x: 1 }, "{", []).map((r) => r.sources), [[]], "a settings.json that does not read names no source");
});

test("config page: tokens and the IEDs that follow", () => {
	const now = 1800000000000;
	const tokens = [
		{ name: "laptop", role: "reader", createdMs: 1, lastUsedMs: now - 20000 },
		{ name: "web-edge-on-windows-1a2b3c", role: "admin", createdMs: 2, lastUsedMs: now },
		{ name: "desktop", role: "reader", createdMs: 3, lastUsedMs: now - 3600000 },
		{ name: "deploy", role: "admin", createdMs: 4 },
	];
	const rows = tokenRows(tokens, "web-edge-on-windows-1a2b3c", now);
	assertEqual(rows.map((t) => t.name), ["deploy", "web-edge-on-windows-1a2b3c", "desktop", "laptop"], "admins first, then by name");
	assertEqual(rows.map((t) => [t.you, t.browser, t.following]), [[false, false, false], [true, true, false], [false, false, false], [false, false, true]]);
	assertEqual(following(tokens, now).map((t) => t.name), ["laptop"]);
});

test("config page: a server plugin's code", () => {
	assertEqual(codeLook({ state: "loaded", code: { state: "active", builds: 2 } }), { label: "running", accent: "saved" });
	assertEqual(codeLook({ state: "loaded", code: { state: "active", building: true } }).accent, "info");
	assertEqual(codeLook({ state: "loaded", code: { state: "failed", problem: "x" } }), { label: "failed", accent: "error" });
	assertEqual(codeLook({ state: "failed" }).accent, "error");
});

test("config page: names, times, values", () => {
	assertEqual([tokenNameProblem("laptop"), tokenNameProblem("my.pc_2-a")], ["", ""]);
	assertEqual(Boolean(tokenNameProblem("")) && Boolean(tokenNameProblem("a b")) && Boolean(tokenNameProblem("x".repeat(65))), true);
	const now = 1800000000000;
	assertEqual([ago(0, now), ago(now - 2000, now), ago(now - 30000, now), ago(now - 120000, now), ago(now - 7200000, now), ago(now - 2 * 86400000, now)],
		["never", "just now", "30 s ago", "2 min ago", "2 h ago", "2 d ago"]);
	assertEqual(compact({ a: 1 }, 80), "{\"a\":1}");
	assertEqual(compact("x".repeat(200), 10).length, 10, "cut");
});
