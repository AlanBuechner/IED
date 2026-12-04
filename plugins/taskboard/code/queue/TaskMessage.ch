// A task as text for an AI (docs/36 "The queue"): what ticket_read answers, and the message a task's chat starts with.

include "tickets/TicketBoard.ch"

namespace TaskBoard
{
	// The whole task: where it stands, its description, checklist, links with the tools that read them, files, comments
	// and earlier runs.
	Core::String TicketText(const TicketBoard& board, const Ticket& ticket);
	// The message that has an AI carry the task out.
	Core::String TaskMessage(const TicketBoard& board, const Ticket& ticket);
	// The one that brings the changes its owner asked for.
	Core::String ChangesMessage(const Ticket& ticket, Core::StringView text);
	// The board as a list: each column's tasks, a line each. `column` "" for every one.
	Core::String BoardText(const TicketBoard& board, Core::StringView column, bool archived);
	// "2026-12-03", in UTC.
	Core::String DateOf(int64 timeMs);
}
