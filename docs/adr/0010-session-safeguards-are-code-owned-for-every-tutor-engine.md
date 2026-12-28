# Session safeguards are code-owned for every Tutor Engine

[ADR 0002](0002-code-owns-session-state.md) applies to the Agent Tutor as well as the Scripted Tutor. Code owns everything it can know about a Session: the clock, which Phase runs, End Session and when the Wrap-up runs. The agent only teaches inside those moments. learn-with-claude's teaching files expect the model to check the time with Bash and to close the session on its own with a hard cutoff. We don't let it: an unreliable clock and a hidden state change are the bugs ADR 0002 was written to stop, and the safeguards are hard requirements for the pilot.

The teaching files stay as written. Code reaches the agent through two channels of its own:
- **A session frame:** a seeded prompt, `prompts/agent-session-frame.md`, appended to the agent's system prompt. It tells the agent that code keeps the clock and starts Closure and the Wrap-up.
- **A turn note:** a short note in the agent's input on the turn where code moves the Phase on. The learner never sees it.

## Consequences

- **Intro:** when a Session opens (empty history), code runs the agent's `/start`, so the Tutor opens the conversation. Learners never type or see slash commands.
- **Closure** means the same on both engines: an invitation to wrap up, not a cutoff, starting at time-over or when the Module Objective is met. The learner may keep going under the same continue rule. This overrides the hard cutoff in learn-with-claude's `/session-close`.
- **End Session** is the same control for both engines. For an Agent Course, code then has the agent run its own `/session-close` as the Wrap-up. `progress-wrap-up.md` doesn't run.
- **The Module Objective check** keeps the same cheap single-purpose guard and the same timing. For an Agent Course, its input is the Current Module's objective, taken from the Course State, plus the recent transcript. The Agent Tutor must therefore give every Module an objective in its Course State.
- **ADR 0005 covers the Scripted Tutor's section files only.** An Agent Course has no `sections/` files, so nothing about it may render `{{course}}`, `{{user}}` or `{{progress}}`.
- **Session Length** changes inside a session work as they do today, because the clock is code's.
- **A Lapsed Session is wrapped up by code (Agent Tutor only).** Once a Session's time is over and the learner has sent nothing for a grace period (a setting, 15 minutes by default), a periodic check ends it, has the agent run `/session-close`, and frees its agent slot, so the learner's progress is kept. The Session records why it ended. The frontend shows the Wrap-up's result, as after End Session, with a frozen input, a line saying the Session ended because it went idle and that progress is saved, and a way to start a new Session. The Scripted Tutor has the same gap and stays untouched for now.
- **The Agent Tutor reports its Course State through a typed tool**, which code checks against a schema and stores with the Course. The agent calls it when the outline is confirmed and at every `/session-close`. We don't parse its markdown, because in real use the model drifts from its own formats. So the Current Module moves only at Wrap-up on both engines, and code reads Course Completion from the stored state and the Module Objective guard, never from the agent's say-so.
