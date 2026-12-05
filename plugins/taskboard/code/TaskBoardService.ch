// The ied.taskboard plugin's server side (docs/36): each workspace's board of tasks, kept in memory, its files written
// when it changes and read again when they change on disk, and the queue that has the AI carry out the tasks marked
// ready (queue/TaskQueue.cf).
//
// Topic ied.taskboard/ws:<wsId> - {columns, views, tasks, queue, pages}; events "task" (one task's summary), "task.gone"
// ({id}), "board" ({columns, views}), "queue" and "pages" ({pages}).
//
// Locks: a board changes inside IED::HostLock, so the topic's snapshot and its events agree. Files are read and written
// under m_SaveLock, taken before the host's lock and never inside it. No binding is called inside either.

include "tickets/TicketBoard.ch"
include "api/Plugin.ch"

namespace TaskBoard
{
	const char* c_Folder = ".ied/tasks/";
	const char* c_LocalFolder = ".ied/local/taskboard/";
	const char* c_FirstPage = "Scratch Pad";

	// What goes with a task's chat (docs/36 "A task and its chat"), done on the queue's thread out of every lock: a chat
	// binding called (`m_Binding` with `m_Args`), a task deleted as its chat `m_ChatId` was (`m_Delete`), or one brought
	// back from the trash with its other chats as `m_ChatId` came back (`m_Restore`).
	class ChatChore
	{
		public Core::String m_WsId;
		public Core::String m_Binding;
		public Core::String m_Args;
		public Core::String m_Delete;
		public DeletedTogether* m_Restore;
		public Core::String m_ChatId;
	}

	class TaskBoardService
	{
		[operator("create")] public void Init(IED::PluginContext* context) { m_Context = context; }

		public void Start();
		public void Stop();
		// A workspace opened: its board read from its files.
		public void Opened(const IED::Workspace& ws);
		public void FilesChanged(const IED::FileChanges& changes);

		// The board of open workspace `wsId`; throws not_found. Inside the host lock, as all that follows until Save.
		public TicketBoard* BoardOf(Core::StringView wsId);
		// Task `id` of the board; throws not_found.
		public Ticket* TicketOf(TicketBoard* board, Core::StringView id);
		// A task changed: its file is to be written, and the clients get its summary.
		public void Changed(TicketBoard* board, Ticket* ticket);
		// The queue or what runs changed: kept, and the clients get it.
		public void QueueChanged(TicketBoard* board);
		// The clients get the queue when it is not what they last got (a task others wait for moved).
		public void ShowQueue(TicketBoard* board);
		// The columns or the views changed: board.json is to be written, and the clients get both.
		public void ColumnsChanged(TicketBoard* board);
		public void PagesChanged(TicketBoard* board);
		// A new task, its fields from `fields`, at the end of the first open column (or `column`). A `draft` is on no column
		// yet: `column` is where Publish puts it.
		public Ticket* Create(TicketBoard* board, const Serialization::DomNode& fields, Core::StringView column, bool draft);
		// A draft goes on the board, at the end of the column it names (queued when that is Ready, or with `ready`).
		public void Publish(TicketBoard* board, Ticket* ticket, bool ready);
		// A draft thrown away: a blank one is deleted for good (its number used again when it was the last), another goes
		// to the trash, or with `ifEmpty` stays. The answer: {gone: true}, {trash: [ids]} or {gone: false}. Outside every lock.
		public Core::String Discard(Core::StringView wsId, Core::StringView id, bool ifEmpty);
		// The task to `column` before task `before` ("": at the end): Ready queues it, any other takes it out of the queue.
		// Throws conflict for a task whose chat is in a turn.
		public void Move(TicketBoard* board, Ticket* ticket, Core::StringView column, Core::StringView before);
		// Marks the task ready: at `before`'s place in the queue, or at its end.
		public void Enqueue(TicketBoard* board, Ticket* ticket, Core::StringView before);
		public Comment* AddComment(TicketBoard* board, Ticket* ticket, Core::StringView text, Core::StringView by, Core::StringView chatId);
		// A run ended: kept with the task. `result`: finished, stopped, gone.
		public void EndRun(TicketBoard* board, ActiveRun* run, const char* result, Core::StringView model, Core::StringView summary);
		// The queue looks again at once.
		public void Poke();

		// Writes what changed. Outside every lock, as what follows.
		public void Save(TicketBoard* board);
		// Moves the task, its files and its place in the queue to the trash: the trash entries, for an Undo. Its chats are
		// deleted with it, but `chatGone`, which is already.
		public Core::Array<Core::String> Delete(Core::StringView wsId, Core::StringView id);
		public Core::Array<Core::String> Delete(Core::StringView wsId, Core::StringView id, Core::StringView chatGone);

		// A task and its chat go together (docs/36 "A task and its chat"). A turn started in chat `chatId`: its task, when
		// the queue does not run it, runs again. On the plugin's thread, as the two that follow.
		public void TurnStarted(Core::StringView chatId);
		// Chat `chatId` of workspace `wsId` was archived, or deleted: so is its task.
		public void ChatSetAside(Core::StringView wsId, Core::StringView chatId, bool archived);
		// It came back (restored or unarchived): so does its task.
		public void ChatBack(Core::StringView wsId, Core::StringView chatId);
		// Its model or effort changed (chat.modelChanged): its task's are these, and its task's other chats are told.
		public void ChatModelChanged(Core::StringView wsId, Core::StringView chatId, Core::StringView model, Core::StringView effort);
		// The task's model or effort changed from `model` / `effort`: each of its chats but `except` gets them (chat.set).
		// Inside the host lock.
		public void ModelChanged(TicketBoard* board, const Ticket& ticket, Core::StringView model, Core::StringView effort, Core::StringView except);
		// Each chat of `ticket` but `except` gets `binding` ({chatId}) once out of every lock. Inside the host lock.
		public void TellChats(TicketBoard* board, const Ticket& ticket, const char* binding, Core::StringView except);
		// `binding` with `args` once out of every lock. Inside the host lock.
		public void Chore(TicketBoard* board, const char* binding, Core::StringView args);
		// Does what was put off. On the queue's thread.
		public void DoChores();
		// Attachments.cf. One part of an upload; with `done` the file is whole: kept, and said in the answer.
		public Core::String Attach(const IED::Params& params);
		public Core::Array<Core::String> Detach(Core::StringView wsId, Core::StringView id, Core::StringView fileId);
		// Pages.cf. A scratch page made, renamed or deleted; the answer.
		public Core::String Page(const IED::Params& params);

		public bool Flag(Core::StringView key, Core::StringView wsId) const;
		public int64 Number(Core::StringView key, Core::StringView wsId, int64 otherwise) const;
		public Core::String Text(Core::StringView key, Core::StringView wsId) const;

		public IED::PluginContext* m_Context;
		public Core::HashMap<Core::String, TicketBoard*> m_Boards;   // by workspace
		public Threading::Mutex m_SaveLock;
		public Threading::ConditionVariable m_Wake;
		public Core::Array<ChatChore*> m_Chores;   // under the host lock
		public bool m_Poked;
		public bool m_Stopping;

		private void Load(const IED::Workspace& ws, TicketBoard* board);
		private void SaveHeld(TicketBoard* board);
		private void ReloadTicket(const IED::Workspace& ws, TicketBoard* board, Core::StringView id);
		private void ReloadBoard(const IED::Workspace& ws, TicketBoard* board);
		private Core::String Snapshot(Core::StringView wsId);
	}

	IED::Workspace WorkspaceOrThrow(Core::StringView wsId);
	// Throws conflict for a draft: what only a task on the board can do.
	void NotDraft(const Ticket& ticket, const char* doing);
	Core::String TicketPath(Core::StringView id);
	Core::String Topic(Core::StringView wsId);
	int64 NowMs();
	// The scratch pad's pages, by name.
	Core::Array<Core::String> PagesOf(const IED::Workspace& ws);
	// A task's whole state as a method answers it: {task, column}.
	Core::String WholeAnswer(TicketBoard* board, const Ticket& ticket);
	// `name` as a file's name: its last path part, without what file systems refuse.
	Core::String FileNameOf(Core::StringView name, Core::StringView otherwise);

	void RegisterMethods(TaskBoardService* service);
	void ProvideQuery(TaskBoardService* service);
	// The queue's thread (queue/TaskQueue.cf).
	void RunQueue(TaskBoardService* service);
	// {chatId}, as a chat binding takes it.
	Core::String ChatIdArgs(Core::StringView chatId);
	// chat.set's for chat `chatId` to run on `ticket`'s model and effort ("" its default).
	Core::String ModelArgs(const Ticket& ticket, Core::StringView chatId);
	// chat.message's arguments for the changes `entry` holds for `ticket`: its words and its comment's files.
	Core::String ChangesArgs(const Ticket& ticket, const QueueEntry& entry, Core::StringView chatId);
}
