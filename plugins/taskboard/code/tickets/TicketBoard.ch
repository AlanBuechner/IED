// A workspace's board (docs/36): its columns and tasks, and - this machine's alone - the queue and what runs. Plain data,
// changed under the host lock by the service; a task's place on the board is its file's column unless this machine's queue
// holds it (Ready) or runs it (In Progress).

include "Ticket.ch"

namespace TaskBoard
{
	enum class ColumnKind { Open, Ready, Active, Review, Done }

	const char* ColumnKindName(ColumnKind kind);
	bool ReadColumnKind(Core::StringView text, ColumnKind& kind);

	class Column
	{
		public Core::String m_Id;
		public Core::String m_Title;
		public ColumnKind m_Kind;
	}

	// A saved way of looking at the tasks (docs/36 "In the UI"): a board, a list or a calendar, with its own filter.
	class SavedView
	{
		public Core::String m_Id;
		public Core::String m_Name;
		public Core::String m_Kind;     // board, list, calendar
		public Core::String m_Filter;   // as the filter box has it: "menu label:ui priority:high"
		public Core::String m_Sort;     // a field, "-" before it for the other way; "" the board's order
		public Core::String m_Group;    // "", column, priority, label, due
	}

	// A place in the queue.
	class QueueEntry
	{
		public Core::String m_Id;       // the task
		public Core::String m_ChatId;   // a task sent back with changes: its chat goes on, with `text`
		public Core::String m_Text;
		public Core::String m_CommentId;   // the comment the changes are kept as: its files go with them
		public bool m_Now;              // Run Now: it starts though the queue is paused, and waits for no other task
	}

	// A task deleted with its chats (docs/36 "A task and its chat"): either one brought back brings the others.
	class DeletedTogether
	{
		public Core::String m_Id;                     // the task
		public Core::Array<Core::String> m_Chats;
		public Core::Array<Core::String> m_Trash;     // the task's trash entries
	}

	const int64 c_DeletedTogetherKept = 200;

	// A task being run.
	class ActiveRun
	{
		public Core::String m_Id;
		public Core::String m_ChatId;   // "" until its chat is made
		public int64 m_StartedMs;
		public Core::String m_State;    // starting, running, waiting (for another chat), needs (the owner)
		public Core::String m_Detail;   // what it needs: "approval", "answer", why it paused, "stopped", "interrupted"
		public bool m_Loaded;           // read from the state of a server that stopped, and not looked at since
		public int64 m_CutOffMs;        // since when a restart's interruption has gone on; 0 for none

		public bool NeedsOwner() const { return m_State == "needs"; }
	}

	// The chat of a task that was stopped, whose turn may not have ended yet.
	class EndingChat
	{
		public Core::String m_ChatId;
		public int64 m_SinceMs;
	}

	class TicketBoard
	{
		public Core::String m_WsId;
		public Core::Array<Column*> m_Columns;
		public Core::Array<SavedView*> m_Views;
		public int64 m_NextId;
		public Core::Array<Ticket*> m_Tickets;
		public Core::Array<QueueEntry*> m_Queue;
		public Core::Array<ActiveRun*> m_Runs;
		public Core::Array<EndingChat*> m_Ending;   // each takes a place until its turn has ended
		public Core::Array<DeletedTogether*> m_Deleted;   // the latest last, at most c_DeletedTogetherKept
		public bool m_Paused;
		public Core::String m_Problem;  // why the queue cannot go on ("no model fast in ai.models")
		public Core::Array<Core::String> m_Pages;
		public Core::String m_SavedBoard;   // board.json's text as last read or written
		public bool m_BoardDirty;           // board.json is to be written
		public bool m_StateDirty;           // this machine's state is
		public Core::String m_QueueShown;   // the queue as the clients last got it
		public int64 m_RetryNs;             // a task that could not start is tried again then

		public Ticket* Find(Core::StringView id) const;
		// Why `id` is on no task: deleted (its number was given, and numbers are never given again), or not made yet.
		public Core::String MissingTaskText(Core::StringView id) const;
		public Column* FindColumn(Core::StringView id) const;
		public SavedView* FindView(Core::StringView id) const;
		public Column* ColumnOf(ColumnKind kind) const;
		// The first open column: where a task goes back to when its own column is gone or not one to rest in.
		public Column* FirstOpen() const;
		public int64 QueueIndex(Core::StringView id) const;
		public ActiveRun* RunOf(Core::StringView id) const;
		// The column the board shows the task in.
		public Column* Shown(const Ticket& ticket) const;
		// Its file's column, mended: one that exists and is not Ready; the first open one otherwise.
		public Column* Resting(const Ticket& ticket) const;
		// The tasks its `after` names that are not finished (in Review or Done, archived or gone).
		public Core::Array<Core::String> Waits(const Ticket& ticket) const;
		// The tasks resting in `column`, in order (drafts are in none).
		public Core::Array<Ticket*> InColumn(Core::StringView column) const;
		// Puts a task into `column` before task `before` ("": at the end); the tasks whose rank changed, it among them.
		public Core::Array<Ticket*> Place(Ticket* ticket, Core::StringView column, Core::StringView before);
		// Puts a task at the top of `column`.
		public Core::Array<Ticket*> PlaceFirst(Ticket* ticket, Core::StringView column);
		// Puts an entry into the queue before task `before` ("": at the end), out of where it was.
		public void Enqueue(QueueEntry* entry, Core::StringView before);
		public bool Dequeue(Core::StringView id);
		// The queued task that starts next: the first that waits for none (while the queue is paused, a Run Now); null for
		// none.
		public QueueEntry* NextReady() const;
		// How many places of the queue's `parallel` are taken: every run, or - `pastProblems` - those not needing the owner,
		// and the chats still stopping.
		public int64 Taken(bool pastProblems) const;
		// The chat was told to stop: the next task waits until its turn has ended, so that two never work at once.
		public void Ending(Core::StringView chatId, int64 nowMs);
		// The task on the board (no draft) a run of which was in chat `chatId`; null for none.
		public Ticket* OfChat(Core::StringView chatId) const;
		// What was deleted with chat `chatId`, or with task `id`; null for none.
		public DeletedTogether* DeletedWithChat(Core::StringView chatId) const;
		public DeletedTogether* DeletedWithTask(Core::StringView id) const;
		// Takes the record off; whether it was there.
		public bool Forget(DeletedTogether* record);
	}

	void DefaultColumns(Core::Array<Column*>& columns);
	// A Board, a List and a Calendar.
	void DefaultViews(Core::Array<SavedView*>& views);
	// Sets what `set` has of a view - name, filter, sort, group, and its kind when it is `made` - each checked first;
	// throws bad_request, with the view unchanged.
	void SetView(SavedView& view, const Serialization::DomNode& set, bool made);
	void WriteViews(IED::JsonWriter& json, const TicketBoard& board);
	// The columns `list` ([{id, title, kind}]) names; throws bad_request when a kind is missing or there twice, or an id or
	// title is.
	Core::Array<Column*> ColumnsFrom(const Serialization::DomNode& list);
	// board.json. Views a file has that cannot be used are left out; with none left, the default ones are shown.
	Core::String WriteBoardFile(const TicketBoard& board);
	// False when `text` is none; the board keeps its columns then.
	bool ReadBoardFile(Core::StringView text, TicketBoard& board);
	// .ied/local/taskboard/state.json.
	Core::String WriteState(const TicketBoard& board);
	void ReadState(Core::StringView text, TicketBoard& board);
	void WriteColumns(IED::JsonWriter& json, const TicketBoard& board);
	// The queue as the clients get it: {paused, problem?, order: [{id, waits?}], running: [{id, chatId, state, detail, startedMs}]}.
	void WriteQueue(IED::JsonWriter& json, const TicketBoard& board);

	const int64 c_RankStep = 1024;
}
