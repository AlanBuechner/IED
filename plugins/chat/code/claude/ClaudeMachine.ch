// Which machine runs a chat's Claude Code CLI (docs/37 "Chats across machines"): this one's, or - where it has no CLI
// signed in to the subscription - another of the owner's machines whose card says Claude is signed in there, through
// the config server's relay (ai.claude.machine). And the chat plugin's part of this machine's card that says so.

include "api/Plugin.ch"
include "ClaudeCli.ch"

namespace Ai
{
	const char* c_ClaudeMachineSetting = "ai.claude.machine";
	const char* c_ClaudeMachineAuto = "auto";

	// ai.claude.machine's value: "auto" (its default), "" (never another machine) or a machine's name.
	Core::String ClaudeMachineSetting(const IED::PluginContext* context);
	// The machine a chat's CLI runs on by `setting` (ai.claude.machine) and the machines `machinesJson` lists
	// (IED::Machines::StateJson: {name, machines: [{name, online, card}]}); "" for this machine's own. A named machine as it
	// is (this one's name: this one); "auto", when this machine's own CLI is not `usableHere`, the first online machine
	// but this one, by name, whose card says Claude is signed in to the subscription there; "" never another.
	Core::String PickClaudeMachine(Core::StringView setting, bool usableHere, Core::StringView machinesJson);
	// The chat plugin's part of this machine's card: {claude: {installed, version, signedIn, subscription}}.
	Core::String ClaudeCardJson(bool installed, Core::StringView version, bool signedIn, Core::StringView method);

	// What choosing where a chat's CLI runs learned of this machine's own (asked only when the choice needed it).
	class ClaudeHere
	{
		public bool m_Asked;
		public bool m_SignedIn;
		public Core::String m_Method;   // `claude auth status`'s authMethod; empty: it did not answer
	}

	// Where a chat's CLI runs now (ai.claude.machine): true with `host` - this machine's CLI, signed in to the subscription,
	// or another machine's; false with `problem` and `stop` (no_claude_cli, not_subscription) when neither can run it.
	// `folder` is where this machine's CLI is asked whether it is signed in; `here` what it said. Outside the host lock.
	bool ChooseClaudeHost(IED::PluginContext* context, Core::StringView folder, ClaudeHost& host, ClaudeHere& here, Core::String& problem, Core::String& stop);
}
