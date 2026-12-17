"""Session summary builder — Learning.

Reads course and progress content via the SlotResolver port and assembles
the summary shown to the learner at session end. No LLM, no I/O beyond
the resolver call.
"""

import re
from typing import Optional

from app.application.ports import SlotResolver


def parse_module_checklist(progress_content: str) -> Optional[dict]:
    """Parse the "## Module checklist" section into {module_number, items}.

    prompts/progress-wrap-up.md maintains exactly one module's checklist at a
    time (the current module's — see "Within-module progress checklist",
    product/use-cases/courses/session-start.md), as:

        ## Module checklist

        Module 1
        - [x] What AI tools are
        - [ ] Where they're reliable

    Returns None if the section is absent (progress files predating this
    feature, or a module that hasn't been introduced yet) or names no module.
    """
    m = re.search(
        r"## Module checklist\s*\n(.*?)(?:\n##|\Z)",
        progress_content,
        re.DOTALL,
    )
    if not m:
        return None
    section = m.group(1)

    module_match = re.search(r"Module\s+(\d+)", section)
    if not module_match:
        return None
    module_number = int(module_match.group(1))

    items = [
        {"title": title.strip(), "done": mark.lower() == "x"}
        for mark, title in re.findall(r"^[-*]\s+\[([ xX])\]\s+(.+)$", section, re.MULTILINE)
    ]
    if not items:
        return None

    return {"module_number": module_number, "items": items}


def build_session_summary(slot_resolver: SlotResolver) -> dict:  # noqa: C901  # #94
    """Extract session summary from course and progress content.

    Returns: {course_name: str|None, modules: list[{title, status, checklist}],
    next_step: str|None}. `status` is "done" | "current" | "upcoming" | None
    (None when the Progress section names no module, e.g. a brand-new course
    with no session yet). `checklist` is the module's sub-point list (see
    parse_module_checklist) for the one module it's persisted for, else None.
    """
    course_name: Optional[str] = None
    titles: list[str] = []

    course_content = slot_resolver.resolve("course")
    if course_content:
        lines = course_content.splitlines()
        if lines and lines[0].startswith("# "):
            title = lines[0][2:].strip()
            if title.lower().startswith("course: "):
                title = title[8:].strip()
            course_name = title or None
        for line in lines:
            m = re.match(r"^\d+\.\s+(.+)$", line.strip())
            if m:
                titles.append(m.group(1).strip())

    next_step: Optional[str] = None
    current_module: Optional[int] = None
    progress_content = slot_resolver.resolve("progress")
    if progress_content:
        m = re.search(
            r"## Progress - Current state\s*\n(.*?)(?:\n##|\Z)",
            progress_content,
            re.DOTALL,
        )
        if m:
            section = m.group(1).strip()
            stripped_lines = []
            for line in section.splitlines():
                s = line.strip()
                if s.startswith(("* ", "- ")):
                    s = s[2:].strip()
                if s:
                    stripped_lines.append(s)
            next_step = "\n".join(stripped_lines) or None

            # The Progress section is the sole source of truth for module status
            # (same rule the course-session-init prompt follows for the in-chat
            # module list). prompts/progress-wrap-up.md contracts the second
            # sentence to always read "Next, we'll continue Module N ..." or
            # "Next, we'll move on to Module N ..." — that sentence is the
            # authoritative signal for the current module, so match it first.
            # Fall back to the highest "Module N" mention anywhere in the
            # section only when that sentence isn't found (e.g. hand-written
            # progress content in tests). Matching on "Module N" anywhere,
            # unscoped, is unsafe: the same authoritative sentence may also
            # name a *later* module in passing ("... before moving on to
            # Module 2"), and a naive max() then reports that forward
            # reference as current — overstating progress the learner hasn't
            # actually made (regression, 2026-09-29).
            next_sentence = re.search(
                r"Next,\s+we'll\s+(?:continue|move on to)\s+Module\s+(\d+)",
                section,
                re.IGNORECASE,
            )
            if next_sentence:
                current_module = int(next_sentence.group(1))
            else:
                module_nums = [int(n) for n in re.findall(r"Module\s+(\d+)", section)]
                if module_nums:
                    current_module = max(module_nums)

    checklist = parse_module_checklist(progress_content) if progress_content else None

    modules: list[dict] = []
    for i, title in enumerate(titles, start=1):
        if current_module is None:
            status = None
        elif i < current_module:
            status = "done"
        elif i == current_module:
            status = "current"
        else:
            status = "upcoming"
        module_checklist = (
            checklist["items"] if checklist and checklist["module_number"] == i else None
        )
        modules.append({"title": title, "status": status, "checklist": module_checklist})

    return {"course_name": course_name, "modules": modules, "next_step": next_step}
