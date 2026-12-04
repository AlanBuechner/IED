// Chats another plugin runs (docs/36 "The queue"): the chat plugin's server bindings a plugin starts a chat, writes in one,
// stops one's turn and follows one with - the task board's queue runs each task in a chat of its own so.
//     chat.start {wsId, title, text, section?, use?, model?, effort?, mode?, meta?, files?} -> {chatId}
//     chat.message {chatId, text} -> {started}
//     chat.stopTurn {chatId} -> {state}
//     chat.state {chatId, answer?} -> {state, running, reason?, stop?, background, model?, answer?}

include "ChatService.ch"

namespace Ai
{
	void ProvidePluginChats(IED::PluginContext& context, Chats* chats);

	// What a turn came to, in its own words: its finish call's summary, else its last text ("" for none).
	Core::String TurnOutcome(const Turn& turn);
}
