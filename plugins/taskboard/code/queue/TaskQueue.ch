// What the queue makes of a task's chat (docs/36 "The queue").

include "TaskBoardService.ch"
include "queue/TaskMessage.ch"

namespace TaskBoard
{
	// Running and Waiting (for another chat, a background job) go on by themselves; Needs the owner; CutOff by a restart,
	// which a chat goes on from by itself; Gone: deleted or archived.
	enum class Progress { Running, Waiting, Needs, Finished, CutOff, Gone }

	class ChatLook
	{
		public Progress m_Progress;
		public Core::String m_Detail;   // what it needs: "approval", "answer", "stopped", why it paused
		public Core::String m_Model;    // once finished
		public Core::String m_Answer;
	}

	// A chat.state answer.
	ChatLook ReadLook(const Serialization::DomNode& state);
	// The task's run as its chat stands at `nowMs`; whether anything changed. Inside the host lock. `review`: a finished
	// task waits in Review, else it is done.
	bool ApplyLook(TaskBoardService* service, TicketBoard* board, ActiveRun* run, const ChatLook& look, int64 nowMs, bool review);
}
