// modelsettings.js - Settings > AI > Models (docs/04 "Model profiles"): Claude Code's models first - how they stay current,
// each family's profile with the model it runs now and the versions the CLI offers (docs/04 "The Claude models") - then
// the model servers: each ai.models profile with its endpoint, model,
// window, privacy and whether it is sent images (left out: its server says), a form to add or change one, and Test
// connection (ai.probe), which asks the server what it serves: its models, its context per slot, its slots and whether
// it takes images. Profiles live in the app tier (the User settings file), never in a
// repository; a key is only ever named by its environment variable.

import { h, icon, replace } from "/ui-kit/dom.js";
import { confirmDialog } from "/ui-kit/dialog.js";
import { keepDraft } from "/ui-kit/drafts.js";
import { compact } from "./chatmodel.js";
import { catalogEfforts, familyName, follows, runsOf, versionsOf } from "./claudecatalog.js";

const PRIVACY = ["local", "lan", "cloud"];

// What a Claude model's efforts say: "effort low, medium, high", "no effort levels" when the CLI listed none.
function effortText(efforts, said) {
	if (!said) return "no effort levels";
	return efforts.length ? "effort " + efforts.join(", ") : "no effort levels";
}
// ai.models `vision`: left out, the server says (llama.cpp's /props modalities).
const IMAGES = [["", "As its server says"], ["true", "Send them"], ["false", "Never send them"]];

// A probe's one-line summary.
export function probeLine(probe) {
	if (!probe.ok) return "Not reachable: " + (probe.error || "no answer");
	const parts = [probe.server];
	if (probe.slots) parts.push(probe.slots + (probe.slots === 1 ? " slot" : " slots"));
	if (probe.contextWindow) parts.push(compact(probe.contextWindow) + " context");
	if (probe.vision) parts.push("takes images");
	parts.push(probe.models.length ? "serves " + probe.models.join(", ") : "serves no model");
	parts.push(probe.ms + " ms");
	return parts.join(" \u00b7 ");
}

// The profile a form's fields describe; throws when one is not usable.
export function profileFrom(fields) {
	const name = fields.name.trim();
	if (!name) throw new Error("a model needs a name");
	if (!/^http:\/\//.test(fields.endpoint.trim())) throw new Error("the endpoint must be an http:// URL, like http://127.0.0.1:8080/v1");
	const profile = { endpoint: fields.endpoint.trim() };
	if (fields.model.trim()) profile.model = fields.model.trim();
	for (const key of ["contextWindow", "maxOutput"]) {
		if (!String(fields[key]).trim()) continue;
		const value = Number(fields[key]);
		if (!Number.isInteger(value) || value < 0) throw new Error(key + " must be a whole number");
		profile[key] = value;
	}
	profile.privacy = fields.privacy;
	if (fields.vision === "true" || fields.vision === "false") profile.vision = fields.vision === "true";
	if (fields.apiKeyEnv.trim()) profile.apiKey = { env: fields.apiKeyEnv.trim() };
	return { name, profile };
}

export class ModelsPage {
	constructor(ctx) {
		this.ctx = ctx;
		this.settings = ctx.settings;
		this.probes = new Map();
		this.editing = null;
		this.catalog = null;   // the Claude models the CLI offers (aiusage claude.models); null until asked
		this.claude = h("div.set-models.set-claude-models");
		this.list = h("div.set-models");
		replace(ctx.el,
			h("div.set-crumbs", null, "AI \u203a Models \u00b7 ", h("span.mono", null, "ai.models")),
			h("h1", null, "Models"),
			h("p.set-lead", null, "Where each model is served and how to talk to it. Models are kept in your User settings, never in a repository."),
			this.claude,
			h("h2.set-sub", null, "Model servers"),
			h("p.set-lead", null, "An OpenAI-compatible endpoint each: llama.cpp, vLLM, LM Studio, Ollama's /v1."),
			h("div.set-bar", null, h("button.btn", { on: { click: () => this.edit("") } }, icon("add"), "Add model")),
			this.list);
		this.stop = this.settings.onChange(() => this.render());
		this.render();
		this.loadCatalog();
	}

	async loadCatalog() {
		const client = this.ctx.ied && this.ctx.ied.client;
		if (!client) return;
		try {
			const usage = await client.request("ai.usage", {});
			this.catalog = (usage && usage.claude && usage.claude.models) || [];
		}
		catch (e) {
			this.catalog = [];
		}
		this.render();
	}

	models() {
		return Object.assign({}, this.settings.value("ai.models").value || {});
	}

	render() {
		const models = this.models();
		const names = Object.keys(models);
		const claude = names.filter((name) => models[name].provider === "claude-code");
		const others = names.filter((name) => models[name].provider !== "claude-code");
		const cards = others.map((name) => this.editing === name ? this.form(name, models[name]) : this.card(name, models[name]));
		if (this.editing === "") cards.unshift(this.form("", { endpoint: "http://", privacy: "local" }));
		replace(this.list, ...cards, others.length || this.editing === "" ? null : h("p.muted", null, "No model server yet. Add the endpoint of one you run."));
		replace(this.claude, ...this.claudeSection(claude, models));
	}

	// Claude Code's models (docs/04 "The Claude models"): how they stay current, each family's profile with what it runs
	// now, and the versions the CLI offers, folded.
	claudeSection(names, models) {
		const catalog = this.catalog || [];
		const versions = versionsOf(catalog);
		if (!names.length && !versions.length) return [];
		const fold = versions.length ? h("details.set-claude-versions", null,
			h("summary", null, "Versions Claude Code offers ", h("span.muted", null, "(" + versions.length + ")")),
			h("p.muted", null, "Each can be picked in a chat's Model menu (Claude > Versions) to keep a chat on it; it stays there while Claude Code offers it. Nothing here is written to your settings."),
			h("div.set-claude-version-list", null, ...versions.map((m) => h("div.set-claude-version", { dataset: { model: m.value } },
				h("b", null, m.label || m.value), h("span.mono.muted", null, m.value),
				m.newest ? h("span.chip", null, "newest " + familyName(m.family)) : null,
				h("span.grow"),
				h("span.muted", null, effortText(catalogEfforts(m), Array.isArray(m.efforts))))))) : null;
		return [
			h("h2.set-sub", null, "Claude Code"),
			h("p.set-lead", null, "Claude's models stay current by themselves: each family below runs the newest model of its family Claude Code offers - the day a new one is out, with nothing to change - and every version it still offers can be picked in a chat's Model menu. Sign-in and usage: AI > Claude."),
			...names.map((name) => this.claudeCard(name, models[name], catalog)),
			this.catalog === null ? h("p.muted", null, "Asking Claude Code which models it offers\u2026") : !catalog.length ? h("p.muted", null, "Claude Code has not said which models it offers yet: AI > Claude, Refresh.") : null,
			fold,
		];
	}

	card(name, profile) {
		const probe = this.probes.get(name);
		return h("div.set-model", { dataset: { model: name } },
			h("div.set-model-head", null, h("b", null, name), h("span.chip" + (profile.privacy === "cloud" ? ".warn" : ""), null, profile.privacy || "local"),
				h("span.grow"),
				h("button.btn", { on: { click: () => this.test(name) } }, icon("plug"), "Test connection"),
				h("button.btn", { on: { click: () => this.edit(name) } }, icon("edit"), "Edit"),
				h("button.btn.flat", { title: "Remove " + name, "aria-label": "Remove " + name, on: { click: () => this.remove(name) } }, icon("trash"))),
			h("div.set-model-facts", null,
				h("span.mono", null, profile.endpoint), h("span", null, "model " + (profile.model || name)),
				h("span", null, profile.contextWindow ? compact(profile.contextWindow) + " context" : "context: asked from the server"),
				profile.vision === true ? h("span", null, "sent images") : profile.vision === false ? h("span", null, "never sent images") : null,
				profile.apiKey ? h("span", null, "key from %" + profile.apiKey.env + "%") : null),
			probe ? h("div.set-probe" + (probe.ok ? (probe.modelServed || !probe.models.length ? ".ok" : ".warn") : ".bad"), null,
				icon(probe.ok ? "pass" : "error"), probeLine(probe),
				probe.ok && probe.models.length && !probe.modelServed ? " - it does not serve " + (profile.model || name) : "") : null);
	}

	// A Claude model of ai.models (provider claude-code): Claude Code runs it on the owner's subscription, so there is no
	// endpoint to test or edit. A family's profile (`model` an alias or a family's name) runs the newest of its family the
	// CLI offers; one naming a full id stays on that version.
	claudeCard(name, profile, catalog) {
		const model = profile.model || "default";
		const runs = runsOf(model, catalog);
		const named = (catalog || []).find((m) => m.value === model);
		const lags = named && named.alias && runs && runs.value !== named.value;
		const efforts = Array.isArray(profile.efforts) ? profile.efforts : runs ? catalogEfforts(runs) : null;
		const what = follows(model)
			? (runs ? "the newest " + familyName(runs.family) + ": " + runs.label + " (" + runs.resolved + ")" : "the newest model of Claude Code's " + model)
			: (runs ? "this version: " + runs.label : model);
		return h("div.set-model.claude-model", { dataset: { model: name } },
			h("div.set-model-head", null, h("b", null, profile.label || (runs && runs.label) || name), h("span.mono.muted", null, name),
				h("span.chip", null, "Claude Code"),
				h("span.grow"),
				h("button.btn.flat", { title: "Remove " + name, "aria-label": "Remove " + name, on: { click: () => this.remove(name) } }, icon("trash"))),
			h("div.set-model-facts", null,
				h("span", null, "runs " + what),
				lags ? h("span.muted", null, "Claude Code's " + model + " alias is still " + named.label) : null,
				efforts && efforts.length < 5 ? h("span", null, effortText(efforts, true)) : null,
				profile.contextWindow ? h("span", null, compact(profile.contextWindow) + " context") : null,
				h("span", null, "on your subscription")));
	}

	form(name, profile) {
		const field =(label, key, value, extra) => {
			const input = h("input.input-field", Object.assign({ "aria-label": label, spellcheck: "false", value: value === undefined ? "" : String(value) }, extra || {}));
			fields[key] = input;
			// What is typed and not saved is kept (docs/15 "Never lose input"); Save or Cancel forgets it.
			kept.push(keepDraft(input, "chat.model:" + (name || "new") + ":" + key));
			return h("label.set-field", null, h("span", null, label), input);
		};
		const fields = {};
		const kept = [];
		const forget = () => kept.forEach((draft) => draft.clear());
		const privacy = h("select.input-field", { "aria-label": "Privacy" }, ...PRIVACY.map((p) => h("option", Object.assign({ value: p }, (profile.privacy || "local") === p ? { selected: true } : {}), p)));
		const visionNow = profile.vision === undefined ? "" : String(profile.vision);
		const vision = h("select.input-field", { "aria-label": "Images" }, ...IMAGES.map(([value, label]) => h("option", Object.assign({ value }, value === visionNow ? { selected: true } : {}), label)));
		// A choice made and not saved is kept as a box's text is.
		kept.push(keepDraft(privacy, "chat.model:" + (name || "new") + ":privacy"), keepDraft(vision, "chat.model:" + (name || "new") + ":vision"));
		const message = h("div.set-message", { hidden: true });
		const result = h("div.set-probe", { hidden: true });
		const read = () => profileFrom({
			name: fields.name.value, endpoint: fields.endpoint.value, model: fields.model.value, contextWindow: fields.contextWindow.value,
			maxOutput: fields.maxOutput.value, privacy: privacy.value, vision: vision.value, apiKeyEnv: fields.apiKeyEnv.value,
		});
		const fail = (e) => {
			message.textContent = e.message;
			message.className = "set-message c-error";
			message.hidden = false;
		};
		const save = async () => {
			let made;
			try {
				made = read();
			}
			catch (e) {
				return fail(e);
			}
			const models = this.models();
			if (made.name !== name && models[made.name]) return fail(new Error("there is a model " + made.name + " already"));
			const kept = Object.assign({}, models[name] || {}, made.profile);
			if (!made.profile.apiKey) delete kept.apiKey;
			for (const key of ["model", "contextWindow", "maxOutput", "vision"]) if (made.profile[key] === undefined) delete kept[key];
			if (name && name !== made.name) delete models[name];
			models[made.name] = kept;
			const error = await this.settings.set("ai.models", models, "app");
			if (error) return fail(new Error(error));
			forget();
			this.editing = null;
			this.render();
			return null;
		};
		const test = async () => {
			let made;
			try {
				made = read();
			}
			catch (e) {
				return fail(e);
			}
			result.hidden = false;
			result.className = "set-probe";
			replace(result, icon("loading", "spin"), "Asking " + made.profile.endpoint + "\u2026");
			const probe = await this.probe({ profile: made.profile });
			result.className = "set-probe " + (probe.ok ? "ok" : "bad");
			replace(result, icon(probe.ok ? "pass" : "error"), probeLine(probe));
			if (probe.ok && probe.contextWindow && !fields.contextWindow.value) fields.contextWindow.placeholder = "server says " + probe.contextWindow;
			return null;
		};
		return h("div.set-model.editing", { dataset: { model: name || "new" } },
			h("div.set-form", null,
				field("Name", "name", name, { placeholder: "qwen-coder@desk" }),
				field("Endpoint", "endpoint", profile.endpoint, { placeholder: "http://127.0.0.1:8080/v1" }),
				field("Model id", "model", profile.model, { placeholder: "the name above" }),
				field("Context window", "contextWindow", profile.contextWindow, { placeholder: "asked from the server", inputmode: "numeric" }),
				field("Max output", "maxOutput", profile.maxOutput, { placeholder: "the server's default", inputmode: "numeric" }),
				h("label.set-field", null, h("span", null, "Privacy"), privacy),
				h("label.set-field", null, h("span", null, "Images tool results show"), vision),
				field("API key variable", "apiKeyEnv", profile.apiKey ? profile.apiKey.env : "", { placeholder: "none (an environment variable's name)" })),
			message, result,
			h("div.set-bar", null,
				h("button.btn.primary", { on: { click: save } }, "Save"),
				h("button.btn", { on: { click: test } }, icon("plug"), "Test connection"),
				h("button.btn.flat", { on: { click: () => {
					forget();
					this.editing = null;
					this.render();
				} } }, "Cancel")));
	}

	edit(name) {
		this.editing = name;
		this.render();
		const first = this.list.querySelector(".set-model.editing input");
		if (first) first.focus();
	}

	async probe(params) {
		try {
			return await this.ctx.ied.client.request("ai.probe", Object.assign(this.ctx.wsId ? { wsId: this.ctx.wsId } : {}, params));
		}
		catch (e) {
			return { ok: false, error: e.message, models: [] };
		}
	}

	async test(name) {
		this.probes.set(name, { ok: false, error: "asking\u2026", models: [] });
		this.render();
		this.probes.set(name, await this.probe({ model: name }));
		this.render();
	}

	async remove(name) {
		const claude = (this.models()[name] || {}).provider === "claude-code";
		const message = "Remove " + name + " from ai.models? A chat on it goes on with the default chain" + (claude ? "; Claude Code's models are not added back by themselves (AI > Claude: Add Claude models)." : ".");
		if (!(await confirmDialog({ title: "Remove model", message, confirm: "Remove", danger: true }))) return;
		const models = this.models();
		delete models[name];
		const error = await this.settings.set("ai.models", models, "app");
		if (error) this.ctx.ied.toast(error, { level: "error" });
	}

	dispose() {
		this.stop();
	}
}
