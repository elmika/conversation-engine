# Learn with AI

A tutor that builds each learner a personalised course, then teaches it one session at a time.

## Layers

**Chat**:
The anonymous conversation engine: conversations, messages, prompts, model calls and spend ceilings. It knows each conversation's owner only as an opaque id, with no personal data.
_Avoid_: Layer 1a, Layer 1b, the generic chat engine

**Identity**:
The layer that puts a person behind Chat's opaque owner id: the User and their Consents.
_Avoid_: auth, accounts (until they exist)

**Learning**:
The learning platform: Learners, Courses, Sessions, Setup and the Tutor Engines.
_Avoid_: Layer 2

**School**:
The layer for teachers, curricula and cohorts. Not built yet.
_Avoid_: Layer 3

**Ring**:
One of the three parts of a layer, inner to outer: domain (pure rules), application (use cases and ports) and infra (adapters).

## People

**Learner**:
The person taking a course.
_Avoid_: student, user (outside Identity)

**User**:
Identity's view of a person: who has given Consents, and later who logs in. A Learner is the same person, seen by Learning. Chat doesn't know Users, only an opaque owner id.
_Avoid_: chatter, account

**Consent**:
A User's acceptance of one version of the consent screen. A User may give several, one per version they accept.

**Tutor**:
The AI that teaches the learner during setup and sessions.
_Avoid_: coach, assistant, the AI, teacher

**Tutor Engine**:
How a Course's Tutor is driven: Scripted or Agent. Fixed per Course and stored with it.

**Scripted Tutor**:
The Tutor Engine where code picks each Phase and the single-purpose prompt that drives it.
_Avoid_: manual tutor, classic, v1

**Agent Tutor**:
The Tutor Engine where an agent harness runs learn-with-claude's teaching files.
_Avoid_: v2, Claude tutor

**Teaching Files**:
learn-with-claude's instructions and commands that the Agent Tutor runs, the same for every Course.
_Avoid_: prompts (those belong to the Scripted Tutor)

**Default Tutor Engine**:
The Tutor Engine a Learner's new Courses start with: the one their invite link preselects, otherwise the platform default (Scripted until the Agent Tutor exists (#51), then Agent). The learner never chooses it.

**Admin**:
The person who runs the pilot and can see every learner's conversations and spend.
_Avoid_: operator, superadmin

## Course

**Setup**:
The onboarding conversation that produces a learner's Learner Profile and Course Outline. It is its own conversation, separate from the first Session. On the Scripted Tutor its phases are Framing, then Outline Proposal.
_Avoid_: profile collection

**Framing**:
The fixed set of questions in Setup about the learner's goal, background and session length.

**Outline Proposal**:
The phase of Setup where the tutor proposes a Course Outline and revises it until the learner accepts.

**Learner Profile**:
What the tutor knows about the learner from Setup: goal, background, preferred session length.
_Avoid_: user profile

**Course**:
The single personalised course a learner follows.

**Course Outline**:
The written form of a Course: a title, a one-sentence goal and an ordered list of Modules.

**Course State**:
The small, engine-independent view of where a learner is in their Course: title, Modules with their Module Objectives, Current Module, completed Modules and next step. Every Tutor Engine exposes it.

**Workspace**:
The files the Agent Tutor keeps for one Course: a copy of the Teaching Files it runs and the learner files it writes.

**Module**:
One numbered unit of a Course Outline, with its own Module Objective. A module can take one or more sessions.
_Avoid_: lesson

**Module Objective**:
What the learner should show in a session for that session to move to Closure. Meeting it ends the session, not the Module.
_Avoid_: lesson objective

**Current Module**:
The Module the next session teaches, as set in Progress. It moves on only at Wrap-up.

**Course Completion**:
The moment a learner finishes the last Module of their Course, marked by the Send-off.
_Avoid_: course wrap-up, graduation

**Send-off**:
The conversation after the last Session's Wrap-up, in which the Tutor looks back on the whole Course and sends the learner off. It is not a Session: it has no Session Length and never lapses.
_Avoid_: closure conversation, graduation

**Side Quest**:
A topic outside the Course Outline that the learner asks for, tracked in Progress until done.

## Session

**Session**:
One sitting of teaching, from its opening until the learner ends it.
_Avoid_: lesson, course session

**Session Length**:
The minutes the learner plans for a session. Set in Framing, and changeable for today from inside a session.

**Phase**:
One of a session's three moments: Intro, Core, Closure.

**Intro**:
The opening phase of a session: where the learner is in the course, then a first question.

**Core**:
The teaching phase of a session.
_Avoid_: teaching

**Closure**:
The last phase of a session: an invitation to wrap up, not a cutoff. It starts when time is over or the Module Objective is met, and the learner may keep going.

**End Session**:
The learner's deliberate act of finishing a session.

**Lapsed Session**:
A Session the learner left without ending it. Once its time is over and the learner has stayed silent for a while, it ends and is wrapped up anyway, and the learner is told why.
_Avoid_: abandoned session, forced End Session

**Wrap-up**:
The update of the Progress document after a session ends.
_Avoid_: closure, progress synthesis

**Progress**:
The document that records what the learner has covered and which Module is current.
