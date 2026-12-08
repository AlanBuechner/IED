// A chat as the server keeps it (docs/04, docs/10 "Chats", docs/12): its settings, its turns - each the segments the
// clients show and the messages the model is sent - its task list, the messages queued for the next turn, and what it
// waits on: approvals and a question. Everything here is written to JSON the way docs/10 shows it.

include "api/Plugin.ch"

namespace Ai
{
	enum class ChatMode { Ask, Plan, Agent }
	enum class PermissionMode { Plan, Ask, AcceptEdits, Auto }
	// Suspended: its AI ended the turn with suspend to wait for a reply or a background task (docs/04 "Chats waiting on
	// each other"); it goes on by itself when one comes.
	enum class ChatState { Idle, Running, AwaitingApproval, AwaitingAnswer, Paused, Suspended }

	const char* ChatModeName(ChatMode mode);
	bool ReadChatMode(Core::StringView text, ChatMode& mode);
	// The instructions a chat in `mode` works under (prompts/mode-<name>.md): the mode's name, or "agent-endless" for an
	// Agent chat that runs until stopped.
	const char* ModeInstructionsName(ChatMode mode, bool endless);
	// Those instructions as the Mode menu names them: "Agent, until stopped".
	const char* ModeLabel(Core::StringView instructions);
	const char* PermissionModeName(PermissionMode mode);
	bool ReadPermissionMode(Core::StringView text, PermissionMode& mode);
	const char* ChatStateName(ChatState state);
	// The permission a mode starts with (docs/11): Plan's is plan (read only), the others auto.
	PermissionMode DefaultPermission(ChatMode mode);

	// What an owner's message names besides its words (docs/04 "Attachments and @-mentions").
	class Mention
	{
		public Core::String m_Kind;    // file, folder, symbol, terminal, output, problems, diff, chat
		public Core::String m_Ref;     // the path, symbol, terminal or output source id, or chat id; empty for problems, diff
		public Core::String m_Label;   // as the message writes it, after its @
	}

	// A chat's privacy (docs/04 "Three settings, each its own"; Privacy.ch): its own, or a solution's ai.privacy.* for
	// every chat of it - each its own setting.
	struct ChatPrivacy
	{
		public bool m_NoCloudModels;   // its turns run on local and lan models only
		public bool m_Hidden;          // no other chat's AI sees it, but the chats it is linked to
		public bool m_NoWeb;           // no tool that reaches the web is offered

		public bool Any() const { return m_NoCloudModels || m_Hidden || m_NoWeb; }
	}

	// What the owner typed in a chat's box and has not sent (docs/04 "Unsent messages", Drafts.ch).
	class Draft
	{
		public Core::String m_Text;
		public Core::Array<Mention> m_Mentions;
	}

	// A file sent with a message, kept in the chat's media folder.
	class Attachment
	{
		public Core::String m_Name;
		public Core::String m_Path;    // workspace-relative
		public Core::String m_Mime;
		public int64 m_Bytes;
	}

	// One piece of a turn the clients show: "text", "thinking", "tool", "harness" or "message" (a message sent while the
	// turn ran, where the model got it; "steering" in chats from before 2026-10-23).
	class Segment
	{
		public Core::String m_SegId;
		public Core::String m_Type;
		public Core::String m_Text;          // text, thinking, harness and message segments
		public bool m_Done;
		public Core::String m_Model;
		public Core::String m_Kind;          // a harness note's kind ("continue_after_max_tokens")
		// A tool segment:
		public Core::String m_Tool;
		public Core::String m_CallId;
		public Core::String m_ArgsText;
		public Core::String m_State;         // streaming, running, awaiting_approval, awaiting_answer, ok, error, denied, interrupted
		public Core::String m_Preview;       // the result as the card shows it
		public bool m_IsError;
		public int64 m_Ms;
		public int64 m_Plus;                 // lines a write added and removed
		public int64 m_Minus;
		public Core::String m_Source;        // where the tool ran ("built-in", "Output: AI")
		public Core::Array<IED::ToolImage> m_Images;   // what the result showed the model, for the card
		public int64 m_Tokens;
		// A message segment:
		public Core::Array<Mention> m_Mentions;
		public Core::Array<Attachment> m_Attachments;
		public Core::String m_FromChatId;    // another chat sent it; empty: the owner
		public Core::String m_FromTitle;
		public Core::String m_Reply;         // "required": it requires a reply; "answer": it is one this chat required
		public int64 m_AtMs;                 // when the model was given it

		public void WriteJson(IED::JsonWriter& json) const;
		// The members WriteJson writes, without the braces.
		public void WriteFields(IED::JsonWriter& json) const;
		public void Read(const Serialization::DomNode& node);
	}

	// Whether a tool card's state is a final one (ok, error, denied, interrupted); any other is still under way.
	bool IsSettledCall(Core::StringView state);

	// `images` as the chat keeps them and the card gets them: [{mime, path}].
	void WriteToolImages(IED::JsonWriter& json, const Core::Array<IED::ToolImage>& images);

	// One message as the model is sent it: role "user", "assistant" or "tool".
	class ModelMessage
	{
		public Core::String m_Role;
		public Core::String m_Content;
		public Core::String m_ToolCalls;     // an assistant's calls, the JSON array of the request format; empty for none
		public Core::String m_ToolCallId;    // a tool result's call
		public Core::Array<IED::ToolImage> m_Images;   // a tool result's images (Images.ch)
		public Core::String m_Reasoning;     // an assistant's thinking in its step: sent back where the server keeps it
		// What compression sends in its place (docs/04 "Context management"), kept apart in the chat's context.json:
		// the content itself never changes. Empty: the content is sent.
		public Core::String m_Shown;
		public bool m_ImagesOut;             // compression left its images out of requests; the chat keeps them
		// IED's word to the model with this message, sent after it: not the message's own, so what retells the chat leaves
		// it out (docs/04 "Chat names").
		public Core::String m_Note;

		// The text a request sends: what compression shows, else the content.
		public Core::StringView SentText() const;
		// `text` with the note after it.
		public Core::String WithNote(Core::StringView text) const;
		// Whether a request sends its images.
		public bool SendsImages() const;
		// As the chat keeps it: the content whole, whatever compression shows of it.
		public void WriteJson(IED::JsonWriter& json) const;
		// As a request sends it; with `unsent` (why its images are not sent, Images.ch), the images named in its text.
		// With `withReasoning`, its thinking as reasoning_content.
		public void WriteRequest(IED::JsonWriter& json, Core::StringView unsent, bool withReasoning = false) const;
		public void Read(const Serialization::DomNode& node);
	}

	// A message as it waits for a turn - in the queue, or for the running turn's next step: the owner's, or another
	// chat's (ChatTools.ch).
	class OwnerMessage
	{
		public Core::String m_Text;
		public Core::Array<Mention> m_Mentions;
		public Core::Array<Attachment> m_Attachments;
		public Core::String m_FromChatId;    // the chat that sent it; empty: the owner
		public Core::String m_FromTitle;
		public int64 m_Hops;                 // another chat's: chats in a row that messaged each other with it
		// Another chat's: "required" - the receiver owes it a reply now; "answer" - it is the reply the receiver required
		// (docs/04 "Chats waiting on each other"); empty for neither.
		public Core::String m_Reply;

		// {text, from?: {chatId, title, reply?}, hops?, mentions?, attachments?}, as the chat's header keeps it.
		public void WriteJson(IED::JsonWriter& json) const;
		// From that, or from the plain text an older header kept.
		public void Read(const Serialization::DomNode& node);
	}

	void WriteMentions(IED::JsonWriter& json, const Core::Array<Mention>& mentions);
	void WriteAttachments(IED::JsonWriter& json, const Core::Array<Attachment>& attachments);
	void ReadMentions(const Serialization::DomNode& list, Core::Array<Mention>& mentions);
	void ReadAttachments(const Serialization::DomNode& list, Core::Array<Attachment>& attachments);

	class Turn
	{
		public Core::String m_TurnId;
		public Core::String m_UserText;
		public Core::Array<Mention> m_Mentions;         // what the message names, read when the turn starts
		public Core::Array<Attachment> m_Attachments;   // what was sent with it
		public Core::String m_FromChatId;               // another chat sent the message (ChatTools.ch); empty: the owner
		public Core::String m_FromTitle;
		public Core::String m_Reply;                    // its message's: "required" or "answer" (OwnerMessage)
		public int64 m_Hops;                            // chats in a row that messaged each other up to this turn
		public Core::String m_Resumed;                  // IED started it after a restart (Resume.ch): "relaunch" or "interrupted"
		public Core::String m_Origin;                   // "background": IED started it to tell of background tasks that ended
		public ChatMode m_Mode;
		public Core::String m_Model;
		public Core::String m_Group;
		public Core::String m_Effort;                   // the last request's (docs/04 "Effort"); empty: none was sent
		public Core::Array<Segment*> m_Segments;
		public Core::String m_Stop;                     // empty while it runs
		public Core::Array<Core::String> m_Recoveries;  // what the harness did, in order ("continued after max_tokens")
		public int64 m_TokensIn;                        // the last request's prompt
		public int64 m_TokensOut;                       // every request's completion, summed
		public int64 m_TtftMs;                          // the last request's time to first token
		public int64 m_GenMs;                           // time spent generating after the first token, summed
		public int64 m_StartedMs;
		public int64 m_EndedMs;
		public Core::String m_Prefill;                  // while a request's prompt is read: its server's progress, JSON
		public Core::Array<ModelMessage*> m_Messages;   // what the model is sent of this turn, in order
		public bool m_Compressed;                       // left out of requests to fit the context (kept on disk)
		// A compaction cut it (docs/04 "Context management"): requests send its messages from this one on, the chat's
		// summary standing for the ones before. Kept in context.json; 0 sends them all.
		public int64 m_SentFrom;
		// Shed (docs/04 "What stays in memory"): a turn that ended keeps its segments in turns.jsonl only - clients read
		// them in pages (Pages.ch) - with their count and its answer's first line.
		public bool m_Shed;
		public int64 m_ShedSegments;
		public Core::String m_AnswerLine;

		public Segment* FindSegment(Core::StringView segId) const;
		public Segment* ToolSegment(Core::StringView callId) const;
		// Its answer: its text segments, a line break between ("" once shed).
		public Core::String Answer() const;
		// The first line of its answer, shed or not.
		public Core::String AnswerLine() const;
		public int64 SegmentCount() const { return m_Shed ? m_ShedSegments : m_Segments.Count(); }
		// Lets its segments go (it ended and turns.jsonl has it).
		public void Shed();
		// The owner's message as the clients get it: {text, from?, resumed?, mentions?, attachments?}.
		public void WriteUser(IED::JsonWriter& json) const;
		// The clients' view; with `messages` the stored form, the model's messages too.
		public void WriteJson(IED::JsonWriter& json, bool withMessages) const;
		// The clients' view of segments [from, to) only; a part of the turn says which (`firstSeg`, `segmentCount`).
		public void WritePage(IED::JsonWriter& json, int64 from, int64 to) const;
		public void Read(const Serialization::DomNode& node);
	}

	// Where each turn of turns.jsonl is, so a page of a chat is read from its own lines (Pages.ch), and the turn a page
	// read last, kept while pages are asked of it.
	class TurnLines
	{
		public int64 m_FileBytes;                   // turns.jsonl's size when it was indexed
		public Core::Array<int64> m_Starts;         // each turn's line: where it starts and its bytes, without the break
		public Core::Array<int64> m_Lengths;
		public Core::Array<Core::String> m_TurnIds;
		public int64 m_CachedLine;                  // the line `cached` was read from; -1: none
		public Turn* m_Cached;
		public int64 m_CachedMs;
	}

	// A page of a chat's transcript (docs/10 "Chats"): its turns as the clients get them - the first and the last may be
	// parts - and whether there is more before and after it.
	class TurnPage
	{
		public Core::String m_Turns;   // a JSON array
		public bool m_HasMore;
		public bool m_HasNewer;
	}

	class ModifiedFile
	{
		public Core::String m_Path;
		public int64 m_Plus;
		public int64 m_Minus;
	}

	// A tab a chat uses that another plugin opened for it (docs/04 "What a chat has open"): a page the AI drives, ...
	class ChatResource
	{
		public Core::String m_Ref;      // the tab ("browser:pg-3")
		public Core::String m_Title;
		public Core::String m_Kind;     // "page", ...: the side panel's icon
		public Core::String m_Close;    // the UI command that closes it for good (the side panel's Force close); "" for none
	}

	const int64 c_ClipShownBytes = 2048;   // of a clip's text, what the clients get

	// A task a chat's AI started in the background (docs/04 "Background tasks"): a command, a project's task, or a
	// sub-agent's chat. Its fields change under the server lock; its thread is the one that ends it.
	class BackgroundTask
	{
		public Core::String m_TaskId;       // "bg-3"
		public Core::String m_Kind;         // command, task, agent
		public Core::String m_Title;        // "npm test", "build of Game", "agent reviewer"
		public Core::String m_State;        // running, done, failed, stopped, lost
		public int64 m_StartedMs;
		public int64 m_EndedMs;
		public int64 m_ExitCode;
		public Core::String m_Summary;      // how it ended, one line ("exit 0", "build succeeded in 40 s (0 errors)")
		public Core::String m_Output;       // its output's end, or the agent's answer
		public Core::String m_AgentChatId;  // an agent's chat
		public bool m_Told;                 // its chat heard it ended
		public bool m_StopAsked;

		public bool Running() const { return m_State == "running"; }
		// {taskId, kind, title, state, startedMs, endedMs?, exitCode?, summary, chatId?, output?}; the output with `withOutput`.
		public void WriteJson(IED::JsonWriter& json, bool withOutput) const;
		public void Read(const Serialization::DomNode& node);
	}

	// A clip on the AI's clipboard (Clipboard.ch): text it copied, pasted into later calls as {{clip:<name>}}.
	class Clip
	{
		public Core::String m_Name;
		public Core::String m_Text;
		public Core::String m_Source;   // where it came from ("src/ring.cf lines 40-62", "the shell_run result")

		// Its lines; a final line break starts no line.
		public int64 Lines() const;
	}

	class ChatTask
	{
		public Core::String m_Id;
		public Core::String m_Title;
		public Core::String m_Status;        // pending, in_progress, done, skipped
		public Core::String m_Note;

		// Pending or in progress: finish refuses while one is.
		public bool IsOpen() const { return m_Status == "pending" || m_Status == "in_progress"; }
	}

	// A reply one chat owes another (docs/04 "Chats waiting on each other"): chat_send or chat_create with require_reply.
	// The debtor keeps it, naming its creditor; the creditor's `awaits` holds the same, naming the debtor.
	class ReplyOwed
	{
		public Core::String m_ChatId;        // the other chat: the creditor in a debtor's list, the debtor in a creditor's
		public Core::String m_Title;
		public int64 m_SinceMs;              // when it was asked for: the newest debt acts (Replies.ch)
		public int64 m_Hops;                 // the request's hops: the reply carries them, outside the chain's cut
		// A question back: the creditor owed the debtor a reply when it asked, so answering it puts the creditor back in
		// that debt (Chats::Pay).
		public bool m_Question;

		// {chatId, title, sinceMs, hops?, question?}
		public void WriteJson(IED::JsonWriter& json) const;
		public void Read(const Serialization::DomNode& node);
	}

	// A list of them as the summary and chat.json have them: [{chatId, title, sinceMs, hops?}].
	void WriteReplies(IED::JsonWriter& json, const Core::Array<ReplyOwed*>& replies);
	// A chat's privacy as the summary, chat.json and chat.set have it: {noCloudModels?, hidden?, noWeb?}, each only when on.
	void WritePrivacy(IED::JsonWriter& json, const ChatPrivacy& privacy);
	// The same read back; a member that is not true is off.
	ChatPrivacy ReadPrivacy(const Serialization::DomNode& node);

	// The tasks a line each, as the model is shown them: "t2 Port Log.h (in_progress)".
	Core::String TaskLines(const Core::Array<ChatTask*>& tasks);
	// What task_update adds while more than one task is in progress: which, and to keep one (a task left in progress as the next
	// one starts is still open when finish is called); empty while at most one is.
	Core::String InProgressNote(const Core::Array<ChatTask*>& tasks);

	class Approval
	{
		public Core::String m_ApprovalId;
		public Core::String m_CallId;
		public Core::String m_Tool;
		public Core::String m_Args;          // JSON
		public Core::String m_Summary;       // what the card says it does
		public Core::String m_Why;           // the mode and rule that made it ask
		public Core::String m_Subject;       // the rule "allow for this chat" adds: "fs.write(src/**)"
		public Core::String m_Diff;          // a write's change, unified
		public int64 m_Plus;
		public int64 m_Minus;
		public Core::String m_Decision;      // empty until answered: allow, deny, always, withdrawn
		public Core::String m_Message;       // a denial's reason
		public Core::String m_By;

		public void WriteJson(IED::JsonWriter& json) const;
	}

	class Question
	{
		public Core::String m_QuestionId;
		public Core::String m_CallId;
		public Core::String m_Question;
		public Core::Array<Core::String> m_Options;
		public bool m_AllowText;
		public bool m_Answered;
		public Core::String m_Answer;

		public void WriteJson(IED::JsonWriter& json) const;
	}

	// A turn that runs: what its thread and the chat.* methods share under the server lock. `cancelled` is also read
	// by the step's reads without it.
	class ChatRun
	{
		public Turn* m_Turn;
		public bool m_Cancelled;
		public Threading::ConditionVariable m_Wake;   // an approval or answer came, or the run was stopped
	}

	class Chat
	{
		public Core::String m_ChatId;
		public Core::String m_WsId;
		public Core::String m_Title;
		public bool m_TitledByAi;                       // chat_title named it, and it may again (docs/04 "Chat names")
		public Core::String m_Section;                  // the Chats list's section it is kept in (docs/04 "Chat sections"); empty: the owner's own
		public Core::String m_Use;                      // what it is for, a use a plugin contributes (Uses.ch): its defaults; empty: chat
		public Core::String m_Meta;                     // what the plugin that made it keeps on it, a JSON object (docs/04 "A plugin's data on a chat"); empty: none
		public Draft m_Draft;                           // the owner's unsent message (docs/04 "Unsent messages")
		public ChatMode m_Mode;
		public PermissionMode m_Permission;
		public Core::String m_Group;
		public Core::String m_Effort;                   // low, medium, high, xhigh or max; empty: its role's
		public Core::String m_PinnedModel;              // a model of ai.models over its group's primary; empty: the group's
		public bool m_Endless;                          // Agent, until stopped (docs/04 "Until stopped"): no finish, the turn goes on until the owner stops it
		// The instructions its model was last told it works under (ModeInstructionsName), by a system message or a note;
		// empty before its first turn. Kept in chat.json (docs/04 "Changing the mode").
		public Core::String m_ToldMode;
		public ChatPrivacy m_Privacy;                   // its own; a solution's ai.privacy.* adds to it (Privacy.ch)
		public Core::String m_StartedBy;                // the chat whose chat_create or agent_run started it; "" for the owner's
		public Core::String m_ClaudeSession;            // the Claude Code session holding its conversation (docs/04)
		public Core::Array<Core::String> m_ClaudeTurns; // the turns that session has
		public ChatState m_State;
		public Core::String m_StateReason;              // why it paused
		public int64 m_CreatedMs;
		public int64 m_UpdatedMs;
		public Core::Array<Turn*> m_Turns;
		public Core::Array<ChatTask*> m_Tasks;
		public Core::Array<OwnerMessage*> m_Queued;     // sent while a turn ran, for the next turn
		public Core::Array<OwnerMessage*> m_Pending;    // sent while a turn ran, for its next step
		public Core::Array<Approval*> m_Approvals;       // waiting for a decision
		public Question* m_Question;                    // the ask_user question waiting, or null
		public Core::Array<Core::String> m_Allowed;     // rules the owner allowed for this chat ("Allow for this chat")
		public Core::Array<ModifiedFile*> m_Modified;   // what the AI wrote, with its lines added and removed
		public Core::Array<Core::String> m_LoadedTools; // deferred tools tool_search or a call loaded (docs/13)
		public Core::Array<ChatResource*> m_Resources;  // tabs it uses that plugins reported (chat.resource), this run only
		public Core::Array<Clip*> m_Clips;              // the AI's clipboard, oldest first (Clipboard.ch)
		public Core::Array<BackgroundTask*> m_Background;   // its AI's background tasks, oldest first (Background.ch)
		public Core::Array<ReplyOwed*> m_Owes;          // the replies it owes other chats, oldest first (kept in chat.json)
		public Core::Array<ReplyOwed*> m_Awaits;        // the replies other chats owe it: their m_Owes seen from here (Replies.cf); another machine's chat's kept in chat.json
		// Another machine (docs/37 "Chats across machines"): chat_move asked it to move once its turn ends -
		// {machine, project, text} - and where it went, "<chatId>@<machine>" (kept in chat.json); empty: here.
		public Core::String m_MoveTo;
		public Core::String m_MovedTo;
		public Core::String m_Agent;                    // the group's sub-agent this chat runs as; "" for an orchestrator
		public Core::String m_ParentChatId;             // the chat that ran it as a sub-agent; ""
		public Core::String m_Context;                  // the context meter (ContextMeter.ch); empty before a request
		public int64 m_EstimateOffset;                  // the last count a model's server gave less IED's estimate of that request
		public Core::String m_EstimateModel;            // the model that count came from; "" before any (kept in chat.json)
		// What a model server's prefix cache holds of this chat (docs/12 "What makes a server read the whole prompt
		// again"), so a step's read is estimated as what was added rather than the whole prompt: the last request's count
		// (model `estimateModel`), its system message and tools as a hash, and whether a compression changed what
		// requests send since. Kept in chat.json.
		public int64 m_LastPromptTokens;
		public int64 m_PromptHead;
		public bool m_PromptRewritten;
		// The last compaction (docs/04 "Context management"; Compaction.ch), kept in context.json: what the model wrote of
		// everything before its cut (`summary`), the user message requests send for it right after the system message,
		// fixed when it was made so the prefix stays the same (`block`), the last turn it covers (a revert that drops that
		// turn drops the compaction), how many there have been and when the last was made. Empty: none.
		public Core::String m_Summary;
		public Core::String m_SummaryBlock;
		public Core::String m_SummaryLastTurn;
		public int64 m_Compactions;
		public int64 m_CompactedMs;
		public bool m_ClaudeAsked;                      // Claude was asked to count its context this server run (ClaudeCount.cf)
		public Core::String m_Resume;                   // a call of this tool restarts the server: the chat goes on once it is back (Resume.ch)
		public ChatRun* m_Run;                          // the running turn, or null
		public int64 m_Counter;
		// Offloaded (docs/04 "Offloading idle chats"): its turns are on disk only - m_Turns is empty until Chats::Loaded
		// reads them back - and what its summary and chat_list need of them is kept here. Kept in chat.json too, so a
		// chat starts offloaded.
		public bool m_Offloaded;
		public int64 m_OffloadedTurns;                  // how many turns it has
		public Core::String m_OffloadedStop;            // its last turn's stop
		public Core::String m_OffloadedAnswer;          // the first line of its last turn's answer
		public Core::Array<Core::String> m_OffloadedCompressed;   // its compressed turns
		public int64 m_UsedMs;                          // when a turn last ran or its turns were read
		public TurnLines* m_Lines;                      // its turns.jsonl indexed for pages; null until a page is read

		public Turn* Current() const { return m_Turns.IsEmpty() ? nullptr : m_Turns[m_Turns.Count() - 1]; }
		// The instructions its mode gives now, and whether its model has yet to hear they changed.
		public const char* InstructionsName() const { return ModeInstructionsName(m_Mode, m_Endless); }
		public bool ModeUntold() const { return !m_ToldMode.IsEmpty() && m_ToldMode.View() != Core::StringView(InstructionsName()); }
		// Whether the change its model has yet to hear is the one that asks it to wrap up: from until stopped to Agent.
		public bool ModeWrapsUp() const { return m_ToldMode == "agent-endless" && m_Mode == ChatMode::Agent && !m_Endless; }
		// What the summary says of its turns, offloaded or not.
		public int64 TurnCount() const { return m_Offloaded ? m_OffloadedTurns : m_Turns.Count(); }
		public Core::String LastStop() const;
		public Core::String LastAnswerLine() const;
		// It runs on a single model of its own, not a group (docs/04 "One choice per chat"): no group's effort applies.
		public bool RunsAlone() const { return !m_PinnedModel.IsEmpty() && m_Group.IsEmpty() && m_Agent.IsEmpty(); }
		public Core::String NextId(const char* prefix);
		public Core::String Topic() const { return Core::String("chat:") + m_ChatId.View(); }
		public Core::String SummaryJson() const;
		public int64 WaitingApprovals() const;
		public void WriteSummary(IED::JsonWriter& json) const;
		public void WriteTasks(IED::JsonWriter& json) const;
		// The queued and the pending messages as the clients show them: their texts.
		public void WriteQueued(IED::JsonWriter& json) const;
		public void WritePending(IED::JsonWriter& json) const;
		public void WriteModified(IED::JsonWriter& json) const;
		public void WriteResources(IED::JsonWriter& json) const;
		// The background tasks as the clients show them: [{taskId, ..., output}].
		public void WriteBackground(IED::JsonWriter& json) const;
		public BackgroundTask* FindBackground(Core::StringView taskId) const;
		// The clips as the clients show them: [{name, source, lines, bytes, text}], each text cut to kClipShownBytes.
		public void WriteClips(IED::JsonWriter& json) const;
		// The chat:<chatId> snapshot: the summary, the model and group in use and the effort a turn gets when the chat names
		// none (its sub-agent's, else its use's; empty: the model's own), tasks, queued messages, the clips, `page` (its
		// last, Pages.ch) and what it waits on.
		public Core::String SnapshotJson(Core::StringView model, Core::StringView groupInUse, Core::StringView defaultEffort, const TurnPage& page) const;
		// The chat topic's chat.changed: the summary, the model and group in use and the default effort.
		public Core::String ChangedJson(Core::StringView model, Core::StringView groupInUse, Core::StringView defaultEffort) const;
	}

	int64 ChatNowMs();
	// A workspace's id as the API's calls take it.
	Core::StringView WsId(const IED::Workspace& ws);
}
