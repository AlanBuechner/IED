// machinesmodel.js - what Settings > Environment > Machines shows, as plain data (docs/37 "Joining", "IED on every
// machine"): this machine's link as a label and an accent, the projects it exposes (machines.projects) and the edits of
// that list, and every machine of the config server - what it is, its IED build and whether a newer one of the same
// kind of install is announced, its update, Claude there. No DOM: machinespage.js draws it.

// Each state of the server topic's machines: its words and its semantic accent (docs/07: color only with meaning).
const LOOKS = {
	off: { label: "Not joined", accent: "", trouble: false },
	connecting: { label: "Connecting", accent: "info", trouble: false },
	online: { label: "Online", accent: "saved", trouble: false },
	unreachable: { label: "Cannot be reached", accent: "error", trouble: true },
	refused: { label: "Refused", accent: "error", trouble: true },
};

export function linkLook(state) {
	const name = (state && state.state) || "off";
	return LOOKS[name] || { label: String(name), accent: "", trouble: false };
}

const INSTALLS = { checkout: "Checkout", dist: "Release", source: "Source", unknown: "Unknown install" };

export function installLabel(kind) {
	return INSTALLS[kind] || INSTALLS.unknown;
}

const SYSTEMS = { windows: "Windows", linux: "Linux", macos: "macOS" };

// "Windows x64".
export function systemText(card) {
	if (!card || !card.os) return "";
	return (SYSTEMS[card.os] || card.os) + (card.arch ? " " + card.arch : "");
}

// "8 cores, 16 threads"; "16 threads" when the cores are not known.
export function processorText(card) {
	if (!card || !card.cpus) return "";
	const threads = card.cpus + (card.cpus === 1 ? " thread" : " threads");
	return card.cores && card.cores !== card.cpus ? card.cores + " cores, " + threads : card.cores ? card.cores + " cores" : threads;
}

// "31.9 GB", "512 MB".
export function memoryText(mb) {
	if (!mb) return "";
	return mb >= 1024 ? (mb / 1024).toFixed(1) + " GB" : mb + " MB";
}

export function shortCommit(commit) {
	return commit ? String(commit).slice(0, 9) : "";
}

// The card's update part (ied.machines, MachineUpdates.cf): {install, commit, buildMs, version, can, why, auto, job}.
export function updateOf(card) {
	const part = card && card.plugins && card.plugins["ied.machines"];
	return (part && part.update) || null;
}

// What the card says of Claude there (the chat plugin's part, docs/37 "Chats across machines"): {label, ok} - "Signed
// in" (with the account when it says one), "Not signed in", "Not installed", or null when the card says nothing.
export function claudeOf(card) {
	const part = card && card.plugins && card.plugins["ied.chat"];
	if (!part || typeof part !== "object") return null;
	const claude = part.claude && typeof part.claude === "object" ? part.claude : part;
	if (claude.installed === false) return { label: "Not installed", ok: false };
	if (claude.signedIn === true) return { label: "Signed in" + (claude.account ? " (" + claude.account + ")" : ""), ok: true };
	if (claude.signedIn === false) return { label: "Not signed in", ok: false };
	return null;
}

// The newest build each kind of install announces: {checkout: {buildMs, commit, machine}, ...}.
export function newestBuilds(machines) {
	const newest = {};
	for (const machine of machines || []) {
		const update = updateOf(machine.card);
		if (!update || !update.install || !update.buildMs) continue;
		const best = newest[update.install];
		if (!best || update.buildMs > best.buildMs) newest[update.install] = { buildMs: update.buildMs, commit: update.commit || "", machine: machine.name };
	}
	return newest;
}

// Whether a machine runs an older build than another of its kind announces.
export function isBehind(machine, newest) {
	const update = updateOf(machine && machine.card);
	if (!update || !update.buildMs) return false;
	const best = newest[update.install];
	return Boolean(best && best.buildMs > update.buildMs && best.commit !== update.commit);
}

// A job's words: "Updating: git pull", "Updated, relaunching", "Up to date", "Update failed: why".
const STEPS = { pull: "git pull", install: "nuke install-ied", installer: "the release's installer", relaunch: "relaunching" };

export function jobText(job) {
	if (!job) return "";
	if (job.state === "running") return "Updating: " + (STEPS[job.step] || job.step || "starting");
	if (job.state === "succeeded") return "Updated, relaunched";
	if (job.state === "current") return "Up to date";
	if (job.state === "failed") return "Update failed" + (job.message ? ": " + job.message : "");
	return job.state || "";
}

// "online", "last seen 4 min ago": the presence words of a machine.
export function presenceText(machine, now, agoText) {
	if (machine.online) return "Online";
	return machine.lastSeenMs ? "Last seen " + agoText(machine.lastSeenMs, now) : "Offline";
}

// The rows of the machines list, this machine first, then by name: what each shows and may do.
export function machineRows(state, now, agoText) {
	const machines = (state && state.machines) || [];
	const self = state && state.name;
	const newest = newestBuilds(machines);
	const rows = machines.map((machine) => {
		const card = machine.card || {};
		const update = updateOf(card);
		const ied = card.ied || {};
		const running = Boolean(update && update.job && update.job.state === "running");
		const behind = isBehind(machine, newest);
		return {
			name: machine.name,
			self: machine.name === self,
			online: Boolean(machine.online),
			presence: presenceText(machine, now, agoText),
			host: card.host || "",
			system: systemText(card),
			processor: processorText(card),
			memory: memoryText(card.memoryMb),
			version: ied.version || "",
			install: installLabel((update && update.install) || ied.install),
			commit: shortCommit((update && update.commit) || ied.commit),
			release: (update && update.version) || "",
			behind,
			newest: Boolean(update && update.buildMs && !behind && newest[update.install] && newest[update.install].buildMs === update.buildMs),
			canUpdate: Boolean(update && update.can) && machine.online && !running,
			why: update && !update.can ? update.why || "" : !update ? "Its IED says nothing of updates (an older build)" : "",
			auto: Boolean(update && update.auto),
			job: update && update.job ? update.job : null,
			jobText: update && update.job ? jobText(update.job) : "",
			running,
			projects: (card.projects || []).map((p) => p.name),
			claude: claudeOf(card),
		};
	});
	rows.sort((a, b) => Number(b.self) - Number(a.self) || a.name.localeCompare(b.name));
	return rows;
}

// The machines Update all updates: those behind that can update now.
export function behindNames(rows) {
	return rows.filter((row) => row.behind && row.canUpdate).map((row) => row.name);
}

// --- The projects this machine exposes (machines.projects) ----------------------------------------------------------

// The setting's value as a list of {path, name?}, whatever it holds.
export function exposedProjects(value) {
	if (!Array.isArray(value)) return [];
	return value.filter((entry) => entry && typeof entry.path === "string" && entry.path.trim()).map((entry) => (entry.name ? { path: entry.path, name: entry.name } : { path: entry.path }));
}

// The name the other machines know a project by when none is given: the folder's (a .iedsln's folder).
export function defaultName(path) {
	const parts = String(path || "").replace(/[\\/]+$/, "").split(/[\\/]/);
	let last = parts[parts.length - 1] || "";
	if (/\.iedsln$/i.test(last)) last = parts[parts.length - 2] || last;
	return last;
}

function samePath(a, b) {
	const norm = (p) => String(p).replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
	return norm(a) === norm(b);
}

// The list with `path` added: {list} or {error} (empty, already exposed, a name another project has).
export function addProject(list, path, name) {
	const folder = String(path || "").trim();
	if (!folder) return { error: "Type the folder (or .iedsln) to expose." };
	if (list.some((entry) => samePath(entry.path, folder))) return { error: "'" + folder + "' is exposed already." };
	const shown = (name || "").trim() || defaultName(folder);
	if (list.some((entry) => (entry.name || defaultName(entry.path)) === shown)) return { error: "Another exposed project is named '" + shown + "': give this one another name." };
	return { list: [...list, (name || "").trim() ? { path: folder, name: name.trim() } : { path: folder }] };
}

export function removeProject(list, index) {
	return list.filter((_, i) => i !== index);
}

// The list with entry `index` renamed: {list} or {error}; an empty name, or the folder's own, keeps no name.
export function renameProject(list, index, name) {
	const entry = list[index];
	if (!entry) return { error: "No such project." };
	const wanted = String(name || "").trim();
	const shown = wanted || defaultName(entry.path);
	if (list.some((other, i) => i !== index && (other.name || defaultName(other.path)) === shown)) return { error: "Another exposed project is named '" + shown + "'." };
	const renamed = wanted && wanted !== defaultName(entry.path) ? { path: entry.path, name: wanted } : { path: entry.path };
	return { list: list.map((other, i) => (i === index ? renamed : other)) };
}
