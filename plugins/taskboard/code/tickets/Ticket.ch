// A task of the task board (docs/36) as the server keeps it: one file each, .ied/tasks/T-<n>.json, written one field and
// one list entry to a line so a diff shows what changed. Here a task is a Ticket, to keep it apart from a project's build
// tasks (IED::RunTask) and a chat's own task list.

include "bedrock.ch"
include "math.ch"
include "api/Protocol.ch"
include "api/Workspace.ch"

namespace TaskBoard
{
	class ChecklistItem
	{
		public Core::String m_Id;       // "k3"
		public Core::String m_Text;
		public bool m_Done;
	}

	class TicketFile
	{
		public Core::String m_Id;       // "f2"
		public Core::String m_Name;     // as it was added
		public Core::String m_Path;     // workspace-relative
		public Core::String m_Mime;
		public int64 m_Bytes;
		// A video's stills, in order: image files the client took from it when it was added, which a model can see.
		public Core::Array<Core::String> m_Frames;

		public bool IsImage() const { return m_Mime.View().StartsWith(Core::StringView("image/")); }
		public bool IsVideo() const { return m_Mime.View().StartsWith(Core::StringView("video/")); }
	}

	class TicketLink
	{
		public Core::String m_Kind;     // board, file, folder, chat, task, url
		public Core::String m_Ref;      // the path, chat id, task id or address
		public Core::String m_Title;
	}

	class Comment
	{
		public Core::String m_Id;       // "c4"
		public Core::String m_By;       // "owner" or "ai"
		public Core::String m_Text;
		public Core::String m_ChatId;   // the chat whose AI wrote it
		public int64 m_TimeMs;
		// The owner's files sent with it (Request Changes): the task's loose files, with no ids (docs/36 "A task and its chat").
		public Core::Array<TicketFile*> m_Files;
	}

	// One time the AI carried the task out.
	class TicketRun
	{
		public Core::String m_ChatId;
		public Core::String m_Model;    // what its last turn ran on
		public Core::String m_Result;   // finished, stopped, gone (its chat was deleted or archived)
		public Core::String m_Summary;  // what the AI said at its end
		public int64 m_StartedMs;
		public int64 m_EndedMs;
	}

	class Ticket
	{
		public Core::String m_Id;       // "T-12"
		public Core::String m_Title;
		public Core::String m_Description;
		public Core::String m_Column;   // the column its file says; the queue and what runs stand over it (TicketBoard.ch)
		public int64 m_Rank;            // its place in the column, smallest first
		public Core::String m_Priority; // none, low, medium, high, urgent
		public Core::Array<Core::String> m_Labels;
		public Core::String m_Due;      // "2026-12-20", or ""
		public Core::String m_Model;    // what the AI runs it on; "" the default
		public Core::String m_Effort;
		public Core::String m_Mode;     // agent, plan, ask
		public Core::Array<Core::String> m_After;   // the tasks that come first
		public Core::Array<ChecklistItem*> m_Checklist;
		public Core::Array<TicketFile*> m_Files;
		public Core::Array<TicketLink*> m_Links;
		public Core::Array<Comment*> m_Comments;
		public Core::Array<TicketRun*> m_Runs;
		public bool m_Archived;
		public bool m_Draft;            // New Task's: on no view, in no queue and not seen by the AI until Create
		public int64 m_CreatedMs;
		public int64 m_UpdatedMs;
		public Core::String m_Saved;    // its file's text as last read or written
		public bool m_Dirty;            // changed since

		[operator("create")] public void Init() {
			m_Priority = Core::String("none");
			m_Mode = Core::String("agent");
		}

		public ChecklistItem* FindItem(Core::StringView id) const;
		public TicketFile* FindFile(Core::StringView id) const;
		// An id no entry of the task has: "k4" after "k3".
		public Core::String NextId(const char* prefix) const;
		// The first image among its files (a video's first still), shown on its card; "" for none.
		public Core::String Cover() const;
		// Nothing was put in it: no title, description, checklist, file or link (a draft closed so is deleted).
		public bool IsBlank() const;
		// The chats its runs name, each once, the latest first.
		public Core::Array<Core::String> Chats() const;
		// Whether a run of it was in chat `chatId`.
		public bool HasChat(Core::StringView chatId) const;
	}

	// A follow-up's files ([{name, path, mime, bytes, frames?}], what attach answered for loose files of task `id`): those
	// in the task's own files folders; throws bad_request for another path.
	Core::Array<TicketFile*> LooseFiles(const Serialization::DomNode& list, Core::StringView id);
	// `files` as chat.message takes them: each, and a video's stills as pictures.
	void WriteMessageFiles(IED::JsonWriter& json, const Core::Array<TicketFile*>& files);

	// The number in "T-12"; 0 when it is not a task's id.
	int64 TicketNumber(Core::StringView id);
	bool IsPriority(Core::StringView priority);
	bool IsMode(Core::StringView mode);
	bool IsLinkKind(Core::StringView kind);
	// "2026-12-20", or "" for no date.
	bool IsDate(Core::StringView date);

	Core::String WriteTicket(const Ticket& ticket);
	// False with `problem` when `text` is not a task file.
	bool ReadTicket(Core::StringView text, Ticket& ticket, Core::String& problem);

	// Fields set from a client's or an AI's object - title, description, priority, labels, due, model, effort, mode, after,
	// checklist, links - each only when there; throws bad_request, with the task unchanged. Only a draft's title may be
	// empty. The list fields are replaced
	// whole; a checklist entry without an id gets a new one.
	void SetFields(Ticket& ticket, const Serialization::DomNode& fields);

	// What the board's cards show of it: the fields, with its lists counted.
	void WriteSummary(IED::JsonWriter& json, const Ticket& ticket);
	// The whole task, as its own view shows it.
	void WriteWhole(IED::JsonWriter& json, const Ticket& ticket);

	const int64 c_TitleMostBytes = 300;
	const int64 c_TextMostBytes = 200000;
	const int64 c_ListMost = 500;
	const int64 c_MostFollowUpFiles = 16;   // as many as a chat message takes
}
