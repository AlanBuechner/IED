// The texts the runtime sends that are not the conversation (docs/14): the base prompt, the style rules and each
// mode's instructions, assembled with the workspace's AGENTS.md, its plugins' sections, a summary and its skills into
// the system message in a fixed order (so the prefix stays byte-identical across steps); and the harness notes of
// docs/12, by name, with {placeholders}. They are read from src/ai/prompts in the install.

include "chats/Chat.ch"

namespace Ai
{
	const int64 c_AgentsMdMostBytes = 10000;   // about 2,500 tokens (docs/14 item 4)

	// What the system message holds of the workspace, each part empty when there is none.
	class SystemContext
	{
		public Core::String m_AgentsMd;    // its AGENTS.md (docs/14 item 4)
		public Core::String m_Sections;    // its plugins' sections (item 5)
		public Core::String m_Workspace;   // the summary (item 6)
		public Core::String m_Skills;      // the list of its skills (item 8)
		public Core::String m_Docs;        // its plugins' reference docs, one line each
		public bool m_Deferred;            // some tools are sent as stubs tool_search shows whole (item 7, docs/13)
		public Core::String m_Agents;      // the sub-agents it may run and when delegating pays (docs/04); "" for none
		public bool m_Endless;             // the chat runs until the owner stops it: Agent mode's instructions without finish
		public Core::String m_Privacy;     // the chat's privacy settings that are on, a line each (Privacy.ch); "" for none
	}

	class Prompts
	{
		[operator("create")] public void Init() {}

		// Reads the folder; what is missing is named in `problems` and left empty.
		public void Load(const FS::Path& folder, Core::Array<Core::String>& problems);
		// The system message for a chat in `mode` in the workspace `context` describes.
		public Core::String System(ChatMode mode, const SystemContext& context) const;
		// The harness note `name` with each {key} replaced by its value in `values` ("key", "value", "key", ...).
		public Core::String Note(const char* name, const Core::Array<Core::String>& values) const;
		public Core::String Note(const char* name) const;
		// What tells the model the owner changed the chat's mode (docs/04 "Changing the mode"): `from` and `to` instructions
		// names. A turn's first message says only that it changed, since that turn's system message has the new
		// instructions; while a turn runs (`midTurn`) the note carries them. With `wrapsUp`, from until stopped to Agent, it
		// asks the model to wrap up and finish instead.
		public Core::String ModeChanged(Core::StringView from, Core::StringView to, bool midTurn, bool wrapsUp) const;
		// `text`, a message `sent` while a turn ran, as that turn reads it: the owner's under the note "steering", another
		// chat's under "steering_chat" - it is not the owner's, and `chain` says where the count of chats messaging each other
		// stands now (TurnChainNote).
		public Core::String Steering(const OwnerMessage& sent, const Core::String& text, const Core::String& chain) const;
		// The section `name` of compaction.md (Compaction.ch: the summarizer's system message, its request, the block
		// requests send for a summary) with each {key} replaced in one pass, so a value that holds a {key} of its own -
		// a summary quoting a placeholder - stays as it is.
		public Core::String Compaction(const char* name, const Core::Array<Core::String>& values) const;

		private Core::String m_Base;
		private Core::String m_Style;
		private Core::HashMap<Core::String, Core::String> m_Modes;   // "ask" -> its instructions; "agent-endless" Agent's until stopped
		private Core::HashMap<Core::String, Core::String> m_Notes;   // "continue_after_max_tokens" -> its text
		private Core::HashMap<Core::String, Core::String> m_Compaction;   // "system", "request", "block" -> its text
	}

	// The "## name" sections of a Markdown file: name -> the text under it, trimmed.
	Core::HashMap<Core::String, Core::String> MarkdownSections(Core::StringView text);
	// `text` with each {key} of `values` ("key", "value", ...) replaced in one pass; an unknown {word} is left as it is.
	Core::String FillPlaceholders(Core::StringView text, const Core::Array<Core::String>& values);
}
