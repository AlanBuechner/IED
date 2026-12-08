// machinespage.js - Settings > Environment > Machines (docs/37 "Joining", "IED on every machine"): whether this machine
// joins the machines of the config server it follows (machines.enabled), its link live from the server topic - online
// under its name, or why not -, the projects it exposes (machines.projects: this workspace, a folder, renamed, removed),
// machines.autoUpdate, and every machine of the config server side by side: online or last seen, system, processor and
// memory, its IED build and whether a newer one of its kind is announced, its update (Update, Update all), the projects
// it exposes and Claude there. Always the User tier, whatever tier the window edits.

import { h, icon, replace } from "/ui-kit/dom.js";
import { keepDraft } from "/ui-kit/drafts.js";
import { ago } from "./configservermodel.js";
import { addProject, behindNames, defaultName, exposedProjects, linkLook, machineRows, removeProject, renameProject } from "./machinesmodel.js";

const ENABLED_KEY = "machines.enabled";
const PROJECTS_KEY = "machines.projects";
const AUTO_KEY = "machines.autoUpdate";
const TICK_MS = 10000;

export class MachinesPage {
	constructor(shell, ctx) {
		this.shell = shell;
		this.ctx = ctx;
		this.busy = false;
		this.asked = new Map();   // a machine's name: what Update said while its card has not caught up
		this.joinBox = h("input.set-check", { type: "checkbox", id: "mc-join", on: { change: (event) => this.write(ENABLED_KEY, event.target.checked) } });
		this.autoBox = h("input.set-check", { type: "checkbox", id: "mc-auto", on: { change: (event) => this.write(AUTO_KEY, event.target.checked) } });
		this.folderField = h("input.input-field", { type: "text", id: "mc-folder", placeholder: "A folder or .iedsln on this machine", spellcheck: "false", autocomplete: "off", on: { keydown: (event) => this.folderKey(event) } });
		this.folderDraft = keepDraft(this.folderField, "machines.folder");
		this.status = h("section.cs-status.mc-status", { "aria-label": "This machine", "aria-live": "polite" });
		this.projects = h("div.mc-projects", { role: "list", "aria-label": "Projects this machine exposes" });
		this.addThis = h("button.btn", { title: "Expose the workspace this window shows", on: { click: () => this.addWorkspace() } }, icon("add"), "Add this workspace");
		this.projectMessage = h("div.set-message.c-error", { role: "alert", hidden: true });
		this.listHead = h("div.mc-list-head");
		this.list = h("div.mc-list", { role: "list", "aria-label": "Machines" });
		this.message = h("div.set-message.c-error", { role: "alert", hidden: true });
		ctx.el.append(h("div.cs-page.mc-page", null,
			h("div.set-crumbs", null, "Environment \u203a Machines"),
			h("h1", null, "Machines"),
			h("div.set-desc", null, "Your computers work together through the config server they follow: each IED that joins is listed there with what it is and the projects it exposes, chats and the AI can run work on another one (another system, slower hardware, a long build), and IED is kept up to date on all of them. A machine is named by its reader token; nothing else of its disk is reachable."),
			this.status,
			h("h2.cs-head", null, "This machine"),
			h("div.cs-form", null,
				h("label.cs-label", { for: "mc-join" }, "Join"), h("div.cs-control", null,
					h("label.mc-check", null, this.joinBox, "Join the machines of the config server"),
					h("div.cs-note", null, "Lets your other machines - each with a reader token of that config server - run commands in the projects below and in copies of theirs, use Claude here and update IED here.")),
				h("label.cs-label", { for: "mc-auto" }, "Updates"), h("div.cs-control", null,
					h("label.mc-check", null, this.autoBox, "Update IED by itself"),
					h("div.cs-note", null, "Once another machine with the same kind of install announces a newer build, while nothing runs here (no workspace open, no nuke run in the checkout); then IED relaunches."))),
			h("h2.cs-head", null, "Exposed projects"),
			this.projects,
			h("div.cs-inline.mc-add", null, this.folderField, h("button.btn", { on: { click: () => this.addFolder() } }, icon("folder-opened"), "Add folder"), this.addThis),
			this.projectMessage,
			this.listHead,
			this.list,
			this.message));
		this.stopSettings = ctx.settings.onChange(() => this.render());
		this.stopServer = shell.onServerChange(() => this.render());
		this.timer = setInterval(() => this.renderList(), TICK_MS);
		this.render();
	}

	dispose() {
		this.stopSettings();
		this.stopServer();
		clearInterval(this.timer);
	}

	value(key) {
		const entry = this.ctx.settings.value(key);
		return entry ? entry.value : null;
	}

	state() {
		return this.shell.server.machines || null;
	}

	render() {
		this.joinBox.checked = this.value(ENABLED_KEY) === true;
		this.autoBox.checked = this.value(AUTO_KEY) === true;
		this.joinBox.disabled = this.busy;
		this.autoBox.disabled = this.busy;
		this.renderStatus();
		this.renderProjects();
		this.renderList();
	}

	renderStatus() {
		const state = this.state();
		if (!state) {
			replace(this.status, h("p.muted", null, "This IED server does not join machines: it is older than this page. Restart IED (ied stop, then ied) to use it."));
			return;
		}
		const look = linkLook(state);
		const followed = this.shell.server.configServer;
		const lines = [];
		if (state.error) lines.push(h("div.cs-line.c-error", null, state.error));
		if (!followed || !followed.url) lines.push(h("div.cs-line.muted", null, "No config server is followed: set one in ", h("button.btn.flat.mc-link", { on: { click: () => this.shell.commands.run("shell.settings", { page: "custom:shell.configServer" }) } }, "Config Server"), " first."));
		else if (state.state === "off" && !state.enabled) lines.push(h("div.cs-line.muted", null, "Turn Join on to be listed on " + followed.url + "."));
		replace(this.status,
			h("div.cs-state", null,
				h("span.cs-dot", { dataset: { accent: look.accent } }),
				h("span.cs-state-label", null, look.label),
				state.name ? h("span.mc-name", null, "as ", h("span.mono", null, state.name)) : null,
				h("span.grow"),
				look.trouble || state.state === "connecting" ? h("button.btn.flat", { title: "Try the config server again now", on: { click: () => this.retry() } }, icon("refresh"), "Retry now") : null),
			...lines);
	}

	// --- Exposed projects ------------------------------------------------------------------------------------------

	exposed() {
		return exposedProjects(this.value(PROJECTS_KEY));
	}

	shownRoot() {
		const ws = this.ctx.wsId && (this.shell.server.workspaces || []).find((w) => w.wsId === this.ctx.wsId);
		return ws ? ws.root : "";
	}

	renderProjects() {
		const list = this.exposed();
		const root = this.shownRoot();
		this.addThis.hidden = !root || list.some((entry) => entry.path.replace(/\\/g, "/").toLowerCase() === root.replace(/\\/g, "/").toLowerCase());
		this.addThis.disabled = this.busy;
		if (!list.length) {
			replace(this.projects, h("div.mc-empty.muted", null, "No project is exposed: other machines can still run work in copies of theirs here."));
			return;
		}
		// A name being typed is kept while the page draws itself again (docs/15 "Never lose input").
		const typing = this.projects.querySelector("input:focus");
		const kept = typing ? { index: Number(typing.dataset.index), text: typing.value, start: typing.selectionStart, end: typing.selectionEnd } : null;
		replace(this.projects, ...list.map((entry, index) => {
			const field = h("input.input-field.mc-project-name", { type: "text", value: entry.name || "", placeholder: defaultName(entry.path), "aria-label": "Name of " + entry.path, title: "The name the other machines know it by; empty is the folder's", spellcheck: "false", autocomplete: "off", dataset: { index: String(index) }, on: {
				keydown: (event) => {
					event.stopPropagation();
					if (event.key === "Enter") event.target.blur();
					if (event.key === "Escape") {
						event.target.value = entry.name || "";
						event.target.blur();
					}
				},
				change: (event) => this.rename(index, event.target.value),
			} });
			return h("div.mc-project", { role: "listitem" },
				field,
				h("span.mono.mc-project-path", { title: entry.path }, entry.path),
				h("button.ib", { title: "Stop exposing it", "aria-label": "Stop exposing " + entry.path, disabled: this.busy, on: { click: () => this.saveProjects(removeProject(list, index)) } }, icon("trash")));
		}));
		if (kept) {
			const field = this.projects.querySelector('input[data-index="' + kept.index + '"]');
			if (field) {
				field.value = kept.text;
				field.focus();
				field.setSelectionRange(kept.start, kept.end);
			}
		}
	}

	folderKey(event) {
		event.stopPropagation();
		if (event.key === "Enter") {
			event.preventDefault();
			this.addFolder();
		}
	}

	addFolder() {
		const added = addProject(this.exposed(), this.folderField.value);
		if (added.error) return this.sayProjects(added.error);
		this.saveProjects(added.list).then((ok) => {
			if (!ok) return;
			this.folderField.value = "";
			this.folderDraft.clear();
		});
	}

	addWorkspace() {
		const added = addProject(this.exposed(), this.shownRoot());
		if (added.error) return this.sayProjects(added.error);
		this.saveProjects(added.list);
	}

	rename(index, name) {
		const renamed = renameProject(this.exposed(), index, name);
		if (renamed.error) {
			this.sayProjects(renamed.error);
			this.renderProjects();
			return;
		}
		this.saveProjects(renamed.list);
	}

	async saveProjects(list) {
		this.sayProjects("");
		const ok = await this.write(PROJECTS_KEY, list, (text) => this.sayProjects(text));
		return ok;
	}

	sayProjects(text) {
		this.projectMessage.textContent = text || "";
		this.projectMessage.hidden = !text;
	}

	// --- The machines -----------------------------------------------------------------------------------------------

	renderList() {
		const state = this.state();
		const rows = state ? machineRows(state, Date.now(), ago) : [];
		for (const row of rows) if (row.job && this.asked.has(row.name) && this.asked.get(row.name).since <= (row.job.startedMs || 0)) this.asked.delete(row.name);
		const behind = behindNames(rows);
		replace(this.listHead,
			h("h2.cs-head", null, "Machines" + (rows.length ? " (" + rows.length + ")" : "")),
			h("span.grow"),
			rows.length ? h("button.btn", { title: behind.length ? "Update IED on " + behind.join(", ") + ": each relaunches when its update is installed; chats, builds and terminals resume" : "No machine is behind the newest build of its kind", disabled: !behind.length || this.busy, on: { click: () => this.updateAll(behind) } }, icon("cloud-download"), "Update all" + (behind.length ? " (" + behind.length + ")" : "")) : null);
		if (!state || !state.enabled) {
			replace(this.list, h("div.mc-empty.muted", null, state ? "Join to see your other machines." : ""));
			return;
		}
		if (!rows.length) {
			replace(this.list, h("div.mc-empty.muted", null, state.state === "online" ? "No machine is listed yet." : "The list comes once this machine is online."));
			return;
		}
		replace(this.list, ...rows.map((row) => this.machineRow(row)));
	}

	machineRow(row) {
		const asked = this.asked.get(row.name);
		const build = [h("span.mc-version", null, row.version ? "IED " + row.version : "IED"),
			h("span.mc-tag", null, row.install),
			row.release ? h("span.mono.muted", null, row.release) : row.commit ? h("span.mono.muted", { title: "Commit" }, row.commit) : null,
			row.behind ? h("span.mc-badge.mc-behind", { title: "Another machine with this kind of install runs a newer build" }, "Behind") : row.newest ? h("span.mc-badge.mc-newest", null, "Newest") : null];
		const job = asked ? h("div.mc-job", { dataset: { state: "asked" } }, asked.text)
			: row.jobText ? h("div.mc-job", { dataset: { state: row.job.state }, title: row.job.message || "" }, row.running ? icon("sync", "spin") : null, row.jobText)
			: null;
		const update = h("button.btn", {
			title: row.canUpdate ? "Update IED on " + row.name + " as its install allows, then relaunch it (chats, builds and terminals resume)" : row.why || (row.running ? "An update runs" : "It is offline"),
			disabled: !row.canUpdate || this.busy || Boolean(asked),
			on: { click: () => this.update([row.name]) },
		}, icon("cloud-download"), "Update");
		return h("div.mc-machine", { role: "listitem", dataset: { name: row.name, online: String(row.online) } },
			h("div.mc-cell.mc-who", null,
				h("div.mc-title", null, h("span.cs-dot", { dataset: { accent: row.online ? "saved" : "" } }), h("span.mc-machine-name", null, row.name), row.self ? h("span.mc-tag", null, "this machine") : null),
				h("div.muted", null, row.presence + (row.host && row.host !== row.name ? " \u00b7 " + row.host : ""))),
			h("div.mc-cell", null,
				h("div", null, row.system || h("span.muted", null, "unknown system")),
				h("div.muted", null, [row.processor, row.memory].filter(Boolean).join(" \u00b7 "))),
			h("div.mc-cell", null,
				h("div.mc-build", null, ...build),
				job,
				!row.canUpdate && row.why && !row.running ? h("div.muted.mc-why", null, row.why) : null),
			h("div.mc-cell", null,
				h("div.mc-label", null, "Projects"),
				h("div", null, row.projects.length ? row.projects.map((name, i) => [i ? ", " : null, h("span.mono", null, name)]) : h("span.muted", null, "none"))),
			h("div.mc-cell", null,
				h("div.mc-label", null, "Claude"),
				h("div", null, row.claude ? h("span", { class: row.claude.ok ? "" : "muted" }, row.claude.label) : h("span.muted", null, "unknown"))),
			h("div.mc-cell.mc-actions", null, update));
	}

	async update(names) {
		this.say("");
		const failed = [];
		await Promise.all(names.map(async (machine) => {
			this.asked.set(machine, { text: "Asked to update\u2026", since: Date.now() });
			this.renderList();
			try {
				const answer = await this.shell.client.request("ied.machines/updateMachine", { machine });
				if (answer && answer.job && answer.started === false) this.asked.set(machine, { text: "An update runs already", since: answer.job.startedMs || 0 });
			}
			catch (e) {
				this.asked.delete(machine);
				failed.push(machine + ": " + e.message);
			}
		}));
		if (failed.length) this.say(failed.join("\n"));
		this.renderList();
	}

	updateAll(names) {
		if (names.length) this.update(names);
	}

	say(text) {
		this.message.textContent = text || "";
		this.message.hidden = !text;
	}

	async retry() {
		try {
			await this.shell.client.request("machines.retry", {});
		}
		catch (e) {
			this.say(e.message);
		}
	}

	// The settings window's write, in the User tier whatever tier it edits: true when it was taken; a refusal said by
	// `say` (the page's message by default).
	async write(key, value, say = (text) => this.say(text)) {
		this.busy = true;
		this.render();
		try {
			const error = await this.ctx.settings.set(key, value, "app");
			if (error) {
				say(error);
				return false;
			}
			return true;
		}
		catch (e) {
			say(e.message);
			return false;
		}
		finally {
			this.busy = false;
			this.render();
		}
	}
}
