// The chat tools on another of the owner's machines (docs/37 "Chats across machines"): chat_list, chat_read, chat_send,
// chat_create and chat_wait with `machine` ask that machine's chats (chats/MachineChats.ch), keeping this chat's debts
// and hop count as a send here does; chat_move moves this chat there once its turn ends. Each runs on the turn's thread
// and takes the host lock only for what it reads and changes here - never while another machine answers.

include "ChatService.ch"
include "Tool.ch"

namespace Ai
{
	const int64 c_RemoteWaitPollNs = 2000000000;

	ToolOutcome RemoteListRun(const ToolInvocation& call, Core::StringView machine);
	ToolOutcome RemoteReadRun(Chat* self, const ToolInvocation& call, Core::StringView machine, Core::StringView chatId);
	ToolOutcome RemoteSendRun(Chats* chats, Chat* self, const ToolInvocation& call, Core::StringView machine, Core::StringView chatId);
	ToolOutcome RemoteCreateRun(Chats* chats, Chat* self, const ToolInvocation& call, Core::StringView machine);
	ToolOutcome RemoteWaitRun(Chat* self, const ToolInvocation& call, Core::StringView machine, Core::StringView chatId);
	ToolOutcome MoveRun(Chats* chats, Chat* self, const ToolInvocation& call);
	// The chat a call names on another machine: `machine`, or a chat named "<id>@<machine>"; false for one of this machine.
	bool RemoteTarget(const ToolInvocation& call, Core::String& machine, Core::String& chatId);
}
