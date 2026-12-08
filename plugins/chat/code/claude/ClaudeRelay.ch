// The Claude Code CLI this machine runs for the chats of another of the owner's machines (docs/37 "Chats across
// machines"), in the master: a chat on a machine with no CLI signed in runs its CLI here, spoken to through the config
// server's relay. Each CLI is a channel whose output is kept until the asking machine has read past it, so a read whose
// answer was lost is answered again; a channel not read for kRelayIdleMs is stopped (its asker is gone). The chat, its
// tools and its permissions stay on the asking machine: the CLI runs with this machine's own command, environment and
// ClaudeBaseArguments (no built-in tools), and only the session's own flags the asker sends. The methods:
//     ied.chat/claude.start    {arguments, system?}       -> {channel}       refused when Claude is not signed in here
//     ied.chat/claude.write    {channel, seq, text}       -> {}              the CLI's input, in order; a seq taken is skipped
//     ied.chat/claude.read     {channel, after, waitMs}   -> {text, next, ended}
//     ied.chat/claude.stop     {channel}                  -> {}
//     ied.chat/claude.account  {refresh?, force?}         -> this machine's Claude account (ClaudeAccount::StateJson)

include "api/Plugin.ch"
include "ClaudeAccount.ch"

namespace Ai
{
	const int64 c_RelayIdleMs = 120000;
	const int64 c_RelayLongestReadMs = 60000;
	const int32 c_RelayPumpMs = 1000;

	class ClaudeChannel
	{
		public Core::String m_Id;
		public Core::String m_From;          // the machine that started it
		public ClaudeProcess* m_Process;
		public Core::String m_Out;           // the CLI's output from m_OutBase on, not read past yet
		public int64 m_OutBase;
		public int64 m_Written;              // the last input part taken
		public bool m_Ended;
		public bool m_Stopped;
		public int64 m_ReadMs;               // when it was last read
		public Core::String m_SystemFile;
	}

	class ClaudeRelay
	{
		[operator("create")] public void Init() {}
		[operator("create")] public void Init(IED::PluginContext* context, ClaudeAccount* account);

		// The methods served to the other machines; what cannot be served is logged.
		public void Serve();
		// The channels no read came for in kRelayIdleMs stopped and dropped. Any thread of the plugin's.
		public void Sweep();
		// Every channel stopped: the plugin stops.
		public void StopAll();

		private IED::Result Start(Core::StringView from, const Serialization::DomNode& params);
		private IED::Result Write(Core::StringView from, const Serialization::DomNode& params);
		private IED::Result Read(Core::StringView from, const Serialization::DomNode& params);
		private IED::Result Stop(Core::StringView from, const Serialization::DomNode& params);
		private IED::Result Account(const Serialization::DomNode& params);
		// The CLI's lines into the channel's output until it ends, on a thread of the plugin's.
		private void Pump(ClaudeChannel* channel);
		// The channel `id` of machine `from`, or null; m_Lock held.
		private ClaudeChannel* Find(Core::StringView from, Core::StringView id);
		private void Drop(ClaudeChannel* channel);

		private IED::PluginContext* m_Context;
		private ClaudeAccount* m_Account;
		private Threading::Mutex m_Lock;
		private Threading::ConditionVariable m_Arrived;
		private Core::Array<ClaudeChannel*> m_Channels;
		private int64 m_Counter;
	}

	// Whether `arguments` - a session's own, as an asking machine sends them - are what the relay runs: each a flag it
	// knows (a chat session's or a usage check's) with its value; false with `problem` naming the first that is not.
	bool RelayArguments(const Core::Array<Core::String>& arguments, Core::String& problem);
}
