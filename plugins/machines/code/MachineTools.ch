// The AI's machine_* tools (docs/37 "Projects on other machines"), in a workspace server: machine_list, and
// machine_run - this workspace sent to another machine (only what it lacks) and a command run there, or a command run
// in a project that machine exposes - followed to its end with short calls, a chat's stop stopping it there.

include "MachineFiles.ch"
include "api/Machines.ch"

namespace Machines
{
	// The plugin's context in this server, for the tools (set by Activate, null once it stops).
	void SetToolContext(IED::PluginContext* context);

	IED::ToolResult ListTool(const IED::ToolCall& call);
	IED::ToolResult RunTool(const IED::ToolCall& call);
	IED::ToolPlan RunPlan(const IED::ToolCall& call);

	// The list machines.state gives ({name, machines: [...]}) as the AI reads it.
	Core::String MachinesText(const Serialization::DomNode& state);
	// The key a workspace's copy is sent under: its name made plain, and the first digits of its folder's SHA-256.
	Core::String CopyKey(Core::StringView name, Core::StringView root);
	// The last `lines` lines of `text`, at most `bytes` of them.
	Core::String TailText(Core::StringView text, int64 lines, int64 bytes);
}
