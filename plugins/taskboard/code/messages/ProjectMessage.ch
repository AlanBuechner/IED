// project_message (docs/36 "A message to another project"): a task filed on the board of a project this workspace uses -
// a linked project or a package clone with a repository of its own - written as a task file into that project's
// .ied/tasks, where its owner finds it whether or not it is open now. A workspace server that has it open reads the new
// file through its watcher, as it reads a task a pull brought.

include "tickets/TicketBoard.ch"
include "api/Workspace.ch"

namespace TaskBoard
{
	// A project of the workspace whose board is not the workspace's own.
	class MessageTarget
	{
		public Core::String m_Project;   // its name
		public Core::String m_Folder;    // the folder on disk whose .ied/tasks is its board
	}

	// The folder whose .ied/tasks is the board of the project rooted at `projectRoot`: the nearest one at or above it
	// holding .ied, or else the top of its repository (holding .git); `projectRoot` itself when there is neither.
	Core::String BoardFolderOf(Core::StringView projectRoot);

	// The project of `ws` named `want` ("Engine" or "@Engine") whose board is not `ws`'s own. Throws IED::RpcError
	// bad_request when `ws` is not trusted, no project has that name (saying which have boards of their own), or the
	// project's board is `ws`'s own.
	MessageTarget FindMessageTarget(const IED::Workspace& ws, Core::StringView want);

	// The board at `folder` as its files say: board.json and every task file (the usual columns without board.json);
	// `nextId` past every task file there. Throws IED::RpcError when board.json is there but cannot be read.
	TicketBoard* ReadBoardAt(Core::StringView folder);

	// A new task on `board` from `fields` (ticket_create's), in `column` (empty: the first open one), its description
	// headed by where it came from (`from`). Returns the tasks whose files change, the new one first.
	Core::Array<Ticket*> AddMessage(TicketBoard& board, const Serialization::DomNode& fields, Core::StringView column, const IED::Workspace& from, int64 nowMs);

	// Files the message on the board at `target`: reads it, adds the task and writes the files that changed. Returns
	// what the tool says.
	Core::String FileMessage(const MessageTarget& target, const Serialization::DomNode& fields, const IED::Workspace& from, int64 nowMs);
}
