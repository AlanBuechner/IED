// A turn running on a thread of its own (docs/12 "The loop"): each step sends the conversation to the group's primary
// model and streams the reply into segments; the reply is classified and acted on - tool calls run (permission check,
// approval, result), an answer ends the turn in Ask and Plan mode, finish ends it in Agent mode - and every stop
// reason gets its recovery (docs/12 "Recovery policy"): retries with backoff and the fallback models, continuing after
// a cut, nudges as harness notes, a compaction on a context overflow. Nothing past its bound stops the turn: a model
// that stays stuck climbs a ladder of recoveries (Recover), a server that stays down is tried again until it answers
// (KeepTrying), and a step whose own code failed is tried again (Survive). Only the owner's stop, the step budget the
// owner set, finish and suspend end a turn. The thread holds the server lock only for what it reads and writes of the
// chat.

include "ChatService.ch"
include "Step.ch"
include "Classify.ch"

namespace Ai
{
	const int64 c_RunTransportAttempts = 4;
	const int64 c_RunFallbackAfter = 2;
	const int64 c_RunMostBackoffMs = 60000;
	const int64 c_RunNoProgressBound = 3;
	const int64 c_RunSameErrorBound = 3;
	const int64 c_RunMalformedBound = 3;
	const int64 c_RunRecoverWaitMs = 5000;    // the first wait of the recovery ladder's waiting rungs; it doubles to c_RunMostBackoffMs
	const int64 c_RunLoopErrorBytes = 400;    // of a looping call's error, what the notes quote
	// What Claude's usage limit is waited for when its refusal named no time it frees.
	const int64 c_RunUsageLimitWaitMs = 5 * 60000;
	const int64 c_RunKeptToolResultBytes = 16 * 1024;
	const int64 c_RunProgressEveryMs = 250;   // turn.progress at most this often
	const int64 c_RunEstimateShownMs = 3000;  // a prompt estimated to take this long to read shows the estimate
	const int64 c_RunProbeRetryMs = 60000;    // a model's server that did not answer discovery is asked again after this
	// What a chat's bytes are worth in tokens, for the prompt size an estimate is made of - what the prefill watchdog's
	// budget is built from. Measured with the serving model's tokenizer on this repo's transcripts (31 windows, 2.8 MB:
	// 3.15 bytes per token; a request's JSON of code, paths and escapes 3.0-3.4, prose 4.4), where bytes/4 read a quarter
	// low on the same bytes (docs/12 "Truth about the model's context window").
	const double c_ContextBytesPerToken = 3.15;

	// What making room in the context did (RunCompact.cf): nothing, the mechanical tier only, or a compaction.
	enum class RoomMade { None, Trimmed, Compacted }

	class TurnRun
	{
		[operator("create")] public void Init() {}

		public IED::PluginContext* m_Context;
		public Chats* m_Chats;
		public Chat* m_Chat;
		public ChatRun* m_Run;
		public Turn* m_Turn;
		public IED::Workspace m_Ws;

		public void Execute();

		// --- Run.cf: the loop ---
		private bool Prepare();
		// The models the turn tries in order for the chat's model as it is now (m_Chosen: its own, else its use's): that one,
		// the default chain behind it, privacy and pace (docs/04 "Which model a turn uses"), `models` ai.models'. False when
		// privacy leaves none of those it wanted (`wanted`). The lock is held.
		private bool ChooseModels(Core::Array<ModelProfile*>& models, Core::Array<ModelProfile*>& wanted);
		// Before a step: when the chat's model changed since the turn chose its models (chat.set, the AI's chat_set_model, a
		// task's Model), they are chosen again and the step runs on the new first; one the chat cannot run on leaves them as
		// they were, saying so (docs/04 "A new model mid-turn"). The lock is held.
		private void FollowModel();
		private void ResolveMessage();
		// What a message's mentions name, read now, and its attachments, as words added to it (Mentions.ch); its images in
		// `images`. The lock is not held.
		private Core::String MessageExtras(const Core::Array<Mention>& mentions, const Core::Array<Attachment>& attachments, Core::Array<IED::ToolImage>& images);
		private void Discover();
		private void Step();
		private void Handle(StepVerdict verdict, StepResult* result);
		private void Progress();
		// A prefill that ran out its watchdog: its wait, doubled, is the floor under the retries' deadline for the rest of
		// the turn, so a retry is never given the deadline that just failed (docs/12 "Watchdogs").
		private void PrefillRanShort(const StepResult* result);
		// One more recovery of `reason` this step: the note goes to the model; past `bound` the model is stuck, and the
		// ladder takes over (Recover) - or, for a cut, the server is tried again (KeepTrying). The lock is held.
		private void Nudge(const char* reason, int64 bound, Core::StringView note);
		private void NoProgress();
		private void Transport(StepVerdict verdict, StepResult* result);
		private void Overflow(StepResult* result);
		private void Retry(StepVerdict verdict, StepResult* result, int64 bound);
		// Why a step cut with nothing to continue from is tried again: a stalled prefill names the watchdog's own numbers
		// (docs/12 "Watchdogs"), the usual cause being a server that reads the prompt slower than the rate measured on
		// earlier steps.
		private Core::String StallWhy(Core::StringView reason, const StepResult* result);
		// A model stuck past `reason`'s bound (docs/12 "Recovery policy"): never a pause. `what` says what keeps happening.
		// Each time the turn gets stuck it climbs a rung: (1) a note telling the model it is stuck and how to get out;
		// (2) the note and a compacted context, so it no longer reads its own stuck replies; (3) the chain's next model,
		// when there is one; then the note after a wait that doubles from c_RunRecoverWaitMs to a minute, so a model
		// that cannot get out costs a request a minute rather than a hot loop. A call that succeeds starts the ladder
		// again. The lock is held.
		private void Recover(const char* reason, Core::StringView what);
		// The model's server cannot serve the step past the retries (`reason`, `why`; `attempt` how many in a row): the
		// next step waits - Retry-After when the server named one, else a backoff that doubles to a minute - and moves
		// to the chain's next model every c_RunFallbackAfter attempts, back to the first after the last, until a server
		// answers or the owner stops the turn. The owner is told once per outage. The lock is held.
		private void KeepTrying(Core::StringView reason, Core::StringView why, int64 attempt, int64 retryAfterMs);
		// The chain's next model for the rest of the turn, the first again after the last; false when there is no other.
		// The lock is held.
		private bool NextModel(Core::StringView reason);
		// Waits `ms` before the next step: cut short by a stop, or by a message from the owner, which the step then takes.
		// The lock is not held.
		private void WaitToRecover(int64 ms);
		private void Pause(Core::StringView reason, Core::StringView why);
		private void Finish(Core::StringView stop);
		// The turn's code let an exception escape before its steps began (`message`: an RpcError's, else empty; `stack`:
		// where it was thrown): the turn ends with harness_error, saying so, and the server's log has the rest.
		private void Failed(Core::StringView message, Core::StringView stack);
		// A step's own code let an exception escape: logged as Failed logs it, the step's open calls closed with a result
		// saying their effect is unknown, and the step tried again after a wait. The lock is not held.
		private void Survive(Core::StringView message, Core::StringView stack);
		private void End();

		// --- RunStream.cf: requests and streaming ---
		// The request's JSON; `promptTokens` its estimate, images counted as images.
		private Core::String RequestBody(int64& promptTokens);
		private StepRequest Request();
		// Of a request of `promptTokens` whose system message and tools hash to `head`, what its server reads: what the chat
		// added since the last request when nothing in front of it changed, else all of it.
		private int64 ExpectedRead(int64 promptTokens, int64 head) const;
		private void OnEvent(StepEventKind kind, Core::StringView text, int64 call);
		// The prompt read so far (`progress` llama.cpp's object; empty: reading ended), for the clients.
		private void Prefill(Core::StringView progress);
		// For a server that does not report its reading, how long it should take, when that is a while.
		private void EstimatePrefill(const StepRequest& request);
		private Segment* NewSegment(const char* type);
		private Segment* Begin(Segment* segment);
		private void Close(Segment* segment);
		private void CloseStreaming();
		// The step's counts: its prompt's tokens (the server's, else `promptEstimate`, else the calibrated estimate) and its
		// output on turn.stats and the context meter; `estimateBefore` is EstimateTokens() when its request was made.
		private void Account(const StepResult* result, int64 promptEstimate, int64 estimateBefore);
		private void PublishContext(int64 used);
		private int64 Window() const;
		// IED's estimate of the context (its bytes at kContextBytesPerToken), and that estimate corrected by how far it was
		// from the last count the model's server gave.
		private int64 EstimateTokens() const;
		private int64 CalibratedTokens() const;
		private Core::String SentTools() const;
		private bool Compress();
		// A note to the model, shown as a grey harness line; UiNote only shows it.
		private void HarnessNote(Core::StringView kind, Core::StringView text);
		// The notes held while a reply's calls ran, after its last result. The lock is held.
		private void ReleaseHeldNotes();
		private void UiNote(Core::StringView kind, Core::StringView text);
		// Tells the model the chat's mode when the owner changed it since it was last told (docs/04 "Changing the mode"): the
		// new instructions as a note, or, from until stopped to Agent, to wrap up and finish. The lock is held.
		private void TellMode();
		// The context was compacted, which may have left such a note out, while the system message still says the mode the
		// turn started in: the note is due again. The lock is held.
		private void ModeNoteLost();
		// The messages sent while the turn ran, given to the model as plain messages and shown where it got them (docs/12
		// "Messages while a turn runs"); with `inResult` they go with a tool result (Claude mid-query), each saying it is
		// the owner's. The lock is not held.
		private void DeliverMessages(bool inResult);
		private void SaveRunning();

		// --- RunCompact.cf: room in the context (Compaction.ch, docs/04 "Context management") ---
		// Before a step past the model's limit - or, `forced`, after its server refused a prompt of `refusedTokens` as too
		// long - the mechanical tier, then, when that is not enough, a compaction: the model summarizes what comes before a
		// cut, and the summary is sent in its place. A summarizer that fails leaves IED's digest instead, so a compaction
		// always makes room. The lock is not held.
		private RoomMade MakeRoom(bool forced, int64 refusedTokens);
		// `chunks` folded one at a time into `summary` by the turn's model, a chunk its server refuses as too long split in
		// two; `words` the summary's length. How many chunks it folded; `failed` why it stopped before the last (empty when
		// it did not). The lock is not held.
		private int64 Summarize(Core::Array<Core::String>& chunks, Core::Array<int64>& starts, Core::String& summary, int64 window, int64 words, Core::String& failed);
		// One summarizer request of `body`, its prompt estimated at `promptTokens`, under the profile's watchdogs. The lock
		// is not held.
		private StepRequest SummaryRequest(Core::StringView body, int64 promptTokens);

		// --- RunTools.cf: tool calls ---
		private void RecordAssistant(const StepResult* result, bool withCalls);
		private void ExecuteCalls(StepResult* result);
		// `last`: the step's last call, whose result to Claude carries what came for the turn meanwhile.
		private void ExecuteCall(ToolCallDraft* call, Segment* segment, Core::StringView modelId, bool last);
		// The workspace as it is now, for the next call: a project the solution linked since the turn began (a package a
		// manifest added, which nuke made a project) is one its tools reach. The lock is not held.
		private void RefreshWorkspace();
		// The chat's clips pasted into `args` (Clipboard.ch); false with `missing` a name it has no clip of.
		private bool Pasted(Serialization::DomNode& args, Core::String& missing);
		// What the model is told when a call pastes a clip there is not.
		private ToolOutcome UnknownClip(Core::StringView tool, Core::StringView missing);
		private ToolOutcome RunCall(ToolSpec* spec, ToolCallDraft* call, Segment* segment, const Serialization::DomNode& args);
		private ToolOutcome RunMeta(ToolSpec* spec, Segment* segment, const Serialization::DomNode& args);
		// The call run again in each of the chat's roots (ied:/) until one answers: false when none does.
		private bool RunInRoots(ToolSpec* spec, ToolInvocation& invocation, ToolOutcome& found);
		private bool AwaitApproval(ToolSpec* spec, Segment* segment, const ToolPlan& plan, Core::StringView why, const Serialization::DomNode& args, ToolOutcome& refused);
		private ToolOutcome AskUser(Segment* segment, const Serialization::DomNode& args);
		private ToolOutcome SetTasks(const Serialization::DomNode& args);
		private ToolOutcome UpdateTask(const Serialization::DomNode& args);
		private ToolOutcome FinishCall(const Serialization::DomNode& args);
		// suspend: the turn ends with the tasks as they are, the chat suspended until a reply, a background task's end or
		// the owner's message wakes it (docs/04 "Chats waiting on each other"); refused while that could leave it asleep.
		private ToolOutcome SuspendCall(const Serialization::DomNode& args);
		// tool_search: the deferred tools the query names loaded for the chat, their definitions told the model.
		private ToolOutcome SearchTools(const Serialization::DomNode& args);
		// The deferred tool loaded for the chat, inside the host lock.
		private void LoadTool(const ToolSpec* spec);
		private void ToolState(Segment* segment, const char* state);
		private void Resolve(Segment* segment, const ToolOutcome& outcome, int64 ms);
		private void InterruptUnrunCalls(Core::StringView note);
		// The call `key` (its name and arguments) and how it came out: the same call failing the same way
		// c_RunSameErrorBound times in a row is a loop (loop_detected), recovered by the ladder (Recover) and refused
		// from then on while the model repeats it (`refused`); a call that succeeds ends it and starts the ladder again.
		// The lock is held.
		private void TrackLoop(ToolCallDraft* call, Core::StringView key, const ToolOutcome& outcome, bool refused);
		private void TrackModified(Core::StringView path, int64 plus, int64 minus);

		// --- RunClaude.cf: Claude through the owner's CLI (docs/04 "The Claude Code provider") ---
		// The candidates in the order the plan's pace leaves them (docs/04 "Pacing"): a Claude model over its place's pace
		// after the rest. None is left out for usage IED reads as used up: Claude's own refusal moves a turn on
		// (ClaudeBlocked). The lock is held.
		private void ChooseClaude();
		// The model the candidate in use runs on Claude.
		private Core::String ClaudeModel() const;
		// One step: what the session has not seen sent, the CLI's stream read to the response's end.
		private StepResult* ClaudeStep(const StepEvents& events);
		private bool StartClaude(Core::String& problem);
		// The tools the chat's mode offers now, to the CLI: a list that changed is announced to it.
		private void SetClaudeTools();
		private void SendToClaude();
		// The turn's messages the session has not seen, set aside for the next tool result while a query runs. The lock is
		// held.
		private void SetAside();
		// One of the step's lines; true when the step is over.
		private bool TakeClaudeLine(ClaudeLine* line, ClaudeResponse* response, StepResult* result, const StepEvents& events, int64 startedMs);
		// A line beside a step's: a rate limit event, the session's id, a query's result.
		private void ClaudeAside(ClaudeLine* line);
		private void ClaudeErrorOf(ClaudeLine* line, StepResult* result);
		// The query's result: the context window the CLI reports.
		private void ClaudeResult(ClaudeLine* line);
		// The CLI's own count of the session's context and its window (get_context_usage) as the chat's meter, split into
		// IED's parts; the window learned.
		private void ClaudeContext(const Serialization::DomNode& usage);
		// Reads the query to its result.
		private void DrainClaude();
		// Claude cannot serve the turn (`claudeBlocked`): after the CLI refused it for a usage limit, the chain's next
		// candidate, Claude or not; after no subscription sign-in or no CLI, the next that is not Claude. With none, the
		// turn waits and asks Claude again - a usage limit until it frees, a sign-in every minute - saying so once. The
		// next turn asks Claude again. The lock is held.
		private void ClaudeBlocked();
		// The call's result to the CLI's tools/call for it; the step's `last` call's carries the messages that came meanwhile.
		private void AnswerClaude(Core::StringView toolUseId, const ToolOutcome& outcome, bool last);
		// The turn is over: the query settled, the usage asked, the session kept for the chat's next turn.
		private void EndClaude();
		private ClaudeSession* m_Claude;                               // the chat's session once a Claude step used it
		private int64 m_ClaudeSent;                                    // the turn's messages before this the session has
		private Core::String m_ClaudeAside;                            // messages that came mid-query, for the next tool result
		private Core::Array<IED::ToolImage> m_ClaudeAsideImages;       // and their images
		private Core::String m_ClaudeBlocked;                          // why Claude cannot serve this turn; empty while it can
		private Core::String m_ClaudeBlockedStop;                      // why, as a reason: usage_limit, not_subscription, no_claude_cli
		private int64 m_ClaudeFreesMs;                                 // when a usage limit Claude named frees; 0 when it named none
		private bool m_ClaudeCompacted;                                // the CLI compacted the conversation since the last step
		// Steps ran on another model since Claude last saw the turn (a new model, a fallback): from the turn's message
		// m_OffClaudeFrom on, Claude is told them before it goes on (docs/04 "A new model mid-turn").
		private bool m_OffClaude;
		private int64 m_OffClaudeFrom;
		// Why the session was started again mid-query, for the note that tells Claude to go on; empty when it was not.
		private Core::String m_ClaudeRestarted;
		// After the CLI compacted the conversation - its summary may leave the task list out - the tasks told again while
		// any is open (tasks_after_compaction). The lock is held.
		private void TellTasksAfterCompaction();

		// The models to try in order, the one in use, and the attempts on it.
		private Core::Array<ModelProfile*> m_Candidates;
		private int64 m_Candidate;
		private RoleModel m_Role;
		private Core::String m_Chosen;        // the model the chat names first: its own, else its use's (Uses.ch)
		private Core::String m_System;
		private Core::String m_SystemMode;    // the instructions m_System holds (ModeInstructionsName)
		// The core tools and the workspace's plugins' tools, as the turn started.
		private ToolRegistry* m_Tools;
		private PermissionRules m_Rules;
		// ai.maxSteps; 0 is no limit.
		private int64 m_MaxSteps;
		private int64 m_Steps;
		private int64 m_Attempts;
		// Recovery counts of the step in progress, by stop reason; reset when a step makes progress.
		private Core::HashMap<Core::String, int64> m_Counts;
		private int64 m_NoProgress;
		private Core::String m_LoopCall;    // the call failing the same way in a row: its name and arguments
		private Core::String m_LoopError;   // and its error, as its card shows it
		private int64 m_SameErrors;         // how many times in a row
		private int64 m_Malformed;
		private int64 m_Rung;               // the recovery ladder's rung the turn last climbed to (Recover); 0 when not stuck
		private int64 m_RungStep;           // the step it climbed in: one rung a step
		private bool m_RungMoved;           // a rung moved the turn to the chain's next model: once until a call succeeds
		private int64 m_RungWaits;          // the waits the ladder made since a call last succeeded: each doubles the last
		private bool m_CompactNext;         // the next step compacts the context first: a rung of the ladder
		private int64 m_WaitNextMs;         // and waits this long first: a rung, or a server tried again
		private bool m_Retrying;            // the owner was told the turn keeps trying a server (KeepTrying)
		private int64 m_HarnessErrors;      // steps in a row whose own code failed (Survive)
		private int64 m_ClaudeWaits;        // tries in a row while Claude could not serve the turn and nothing took over
		// While a reply's calls run, the notes for the model wait for its last result: a user message between a reply's
		// tool results breaks the strict chat templates.
		private bool m_InCalls;
		private Core::Array<ModelMessage*> m_HeldNotes;
		private int64 m_PrefillFloorMs;   // the least a prefill watchdog allows this turn, after one ran short
		private int64 m_RequestHead;      // the step's request's system message and tools, hashed (ExpectedRead)
		private int64 m_RequestRead;      // what its server was expected to read of it
		private bool m_FinishNudged;
		private Core::String m_SuspendReason;   // suspend's reason: the chat's stateReason once the turn ends
		// How the turn ends: set once, then the loop stops.
		private bool m_Ending;
		private Core::String m_Stop;
		private bool m_Pausing;
		private Core::String m_PauseWhy;
		// The step's streaming segments: the open thinking and text segments, and one tool segment per native call.
		private Segment* m_Thinking;
		private Segment* m_Text;
		private Core::Array<Segment*> m_CallSegments;
		private int64 m_OpenedMs;
		private int64 m_ProgressMs;   // when turn.progress last went out
	}

	// `what` with its `count` in `turn`'s recoveries, a long run of the same one named once: "retried after
	// connect_failed (57x)".
	void Recovered(Turn* turn, Core::StringView what, int64 count);

	// Starts `chat`'s current turn on a thread of its own; inside the host lock.
	void StartRun(Chats* chats, Chat* chat, const IED::Workspace& ws);
	// The tools a turn of `chat` gets: the core set, the workspace's plugins' (their problems in `contributed`) and the
	// chat's own - chats, clipboard, models, background tasks, agents. Inside the host lock.
	ToolRegistry* TurnTools(Chats* chats, Chat* chat, const IED::Workspace& ws, Core::Array<Core::String>& contributed);
	// The system message a turn of `chat` whose message is `userText` is sent (docs/14). Inside the host lock.
	Core::String TurnSystem(Chats* chats, Chat* chat, const IED::Workspace& ws, ToolRegistry* tools, Core::StringView userText, const Core::Array<ModelProfile*>& models,
		Core::Array<Core::String>& contributed);
	// The tool definitions a request sends: every tool whole when `whole` (Chats::SendsWholeTools), else a deferred tool
	// the chat has not loaded as its stub.
	Core::String ToolsSent(const ToolRegistry* tools, const Chat* chat, bool whole);
	// Bytes of a chat's text as tokens, at c_ContextBytesPerToken; a message as a request counts it: its text, calls and
	// thinking at that rate, an image as an image.
	int64 BytesToTokens(int64 bytes);
	int64 MessageTokens(const ModelMessage* message);
	// What fills a chat's context, estimated (bytes / 4): the system message and tool definitions of `systemBytes` and
	// `toolsBytes`, its messages and its tool results, the turns compression left out not counted.
	Core::Array<ContextPart> ContextParts(const Chat* chat, int64 systemBytes, int64 toolsBytes);
	// The context meter of a chat with turns but none kept - an older server ran it, or its count was lost: its last
	// turn's prompt as its model's server counted it (`tokensIn`), split like what its next turn would send; that send
	// estimated when no turn kept a count. For the model its next turn starts on. Inside the host lock.
	Core::String MeterFromTurns(Chats* chats, Chat* chat, const IED::Workspace& ws);
	// The chat's meter with its count, window and model kept and its parts made IED's four again, split across the
	// count (a meter a build kept with the Claude CLI's own rows). Inside the host lock.
	Core::String ResplitContext(Chats* chats, Chat* chat, const IED::Workspace& ws);
}
