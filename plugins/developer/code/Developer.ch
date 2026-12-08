// Developer mode (docs/28): IED's own source checkout, when the server runs from one - a root chats reach as "ied:/"
// (the ai.roots binding), the system-message section that tells them to fix a bug of IED or the C4 toolchain there, and
// the tools that rebuild it, run its gates, install and relaunch it (ied.developer.install, IED::RelaunchServer) and
// list its known bugs.

include "Source.ch"
include "Builds.ch"

namespace Developer
{
	// The open entries of a known-bugs.md: each "### BUG-NNN" heading with the line after it.
	Core::String OpenBugs(Core::StringView knownBugs);
	// The end of a command's output that fits `most` bytes, starting at a line.
	Core::String OutputTail(Core::StringView output, int64 most);

	void Activate(IED::PluginContext& context);

	IED::ToolResult RebuildTool(const IED::ToolCall& call);
	IED::ToolResult GatesTool(const IED::ToolCall& call);
	// nuke install-ied, then IED relaunched onto it; the chat goes on after the restart (IED::ToolResult::restarts).
	IED::ToolResult RelaunchTool(const IED::ToolCall& call);
	IED::ToolResult KnownBugsTool(const IED::ToolCall& call);
	// The plugin's tools as ai.tools lists them, each with the timeout it declares.
	Core::String ToolEntries();

	const int64 c_TailBytes = 6000;
	const int64 c_TurnWaitSeconds = 1800;   // the longest a tool waits for the checkout's nuke turn (another window's run)
	const int64 c_BuildSeconds = 1800;      // one nuke build
	const int64 c_GatesSeconds = 3600;      // nuke gates: every C4 suite, slower while other builds share the machine
	const int64 c_SaidWaitMs = 1000;   // a wait for the checkout's nuke turn this long is said in the tool's result
	const int64 c_QuickSeconds = 30;
	const int64 c_SectionTokens = 600;   // the system message section, its source path included
	const int64 c_TailLines = 60;   // of a failed install's log, for ied_relaunch
}
