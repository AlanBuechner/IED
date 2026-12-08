// Chats across the owner's machines (docs/37 "Chats across machines"): a chat here messages a chat on another machine,
// starts one there in a project that machine exposes, reads one there, and moves there whole. A chat of another machine is
// named "<chatId>@<machine>" here - in the messages it sends, the replies owed it and those it owes - so what chats talking
// to each other keep (Replies.ch: the debts, the hop count) holds across machines. The master serves the other machines'
// requests and hands each to the workspace server of the chat's project (IED::CallInWorkspace, the binding chat.machine):
//     ied.chat/chat.create   {project, title?, text, mode?, model, effort, hops, requireReply, privacy, from}  -> {chatId, said}
//     ied.chat/chat.send     {chat, text, hops, reply, owe, question, paid, paidQuestion, from}         -> {started, said}
//     ied.chat/chat.read     {chat, turns}                                                              -> {text, title}
//     ied.chat/chat.state    {chat}                                                                     -> {running, said, stop?, answer?}
//     ied.chat/chat.list     {project?}                                                                 -> {text, project}
//     ied.chat/chat.receive  {project, chat, files: [{path, parts: [hash]}], awaits, text, from}         -> {chatId, project}
// `from` is the sending chat ({chat, title}); its machine is the one the config server says called. A chat is reached by
// its id only where this machine's master knows its workspace (chat-routes.json): a chat of this machine that messaged
// another machine (the binding chat.route), or one another machine created or moved here - nothing else of this machine
// is reachable, but the projects it exposes (machines.projects).

include "api/Plugin.ch"
include "ChatService.ch"

namespace Ai
{
	const int64 c_MachineChatWaitMs = 60000;          // a request to another machine's chats
	const int64 c_MachineChatReceiveMs = 120000;      // a chat moving in: its files fetched, then loaded
	const int64 c_MachineChatPartBytes = 15728640;    // a moving chat's file is sent in parts of at most this
	const int64 c_MachineChatWorkspaceWaitMs = 20000; // how long a workspace server's chats wait for a workspace that just opened

	// A chat of another machine as this one names it: "<chatId>@<machine>".
	Core::String RemoteChatId(Core::StringView chatId, Core::StringView machine);
	// Whether `id` names a chat of another machine; its id there and the machine.
	bool SplitRemoteChatId(Core::StringView id, Core::String& chatId, Core::String& machine);
	// A chat id as the machine `from` sent it, as the machine `self` names it: one of `from` gets "@from", one of `self`
	// loses its "@self", one of a third machine stays as it is.
	Core::String LocalizedChatId(Core::StringView id, Core::StringView from, Core::StringView self);
	// The project `name` exposes among machines.projects' entries (`settingJson`, [{path, name?}] - a name from the folder's
	// when none is given, a solution file's folder's): its path. `name` empty: the only one there is. Empty with `problem`.
	Core::String ExposedProjectPath(Core::StringView settingJson, Core::StringView name, Core::String& problem);
	// What another machine's request says of the chat it comes from: a chat that stands for it in Owe and Deliver.
	Chat* RemoteSender(Core::StringView remoteId, Core::StringView title);

	// The master's: the requests above served to the other machines, and the binding chat.route.
	void ServeMachineChats(IED::PluginContext& context);
	// A workspace server's: the binding chat.machine the master hands each request to.
	void ProvideMachineChats(IED::PluginContext& context, Chats* chats);

	// Asks `machine`'s chats (`method`: chat.create, chat.send, ...) with `params`, outside the host lock: its answer, or
	// false with `problem`.
	bool AskMachineChats(Core::StringView machine, const char* method, Core::StringView params, Core::String& result, Core::String& problem);
	// This machine's master knows the workspace of `chatId` from now on (chat.route), so another machine's reply to it finds
	// it; outside the host lock.
	bool RouteChat(Core::StringView chatId, Core::StringView workspaceRoot, Core::String& problem);
	// A message IED sends for a chat of this machine to one of another (`remoteId`): its turn ended without the reply it owed
	// it, or it was deleted - on a thread of the plugin's, so it may be called inside the host lock; a failure is logged.
	void SendAcross(IED::PluginContext* context, Core::StringView remoteId, Core::StringView text, const Chat* from, int64 hops, Core::StringView reply, bool paid);
	// `chat` moves to another machine once its turn has ended (chat_move asked it): its folder through the blobs, a turn
	// there to go on, and here it says where it went. On a thread of the plugin's.
	void MoveChat(Chats* chats, Chat* chat);
}
