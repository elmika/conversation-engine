import { useRef, useState } from "react";
import { useRenameConversation } from "@/hooks/useRenameConversation";
import type { ConversationSummary } from "@/lib/types";

/** Inline-rename state shared by the history table row and the conversation list item. */
export function useInlineRename(userId: string, conversation: ConversationSummary) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const { mutateAsync: rename, isPending: isRenaming } = useRenameConversation(userId);

  function startEditing(e: React.MouseEvent) {
    e.preventDefault();
    e.stopPropagation();
    setDraft(conversation.name || "");
    setEditing(true);
    setTimeout(() => inputRef.current?.select(), 0);
  }

  async function commit() {
    const trimmed = draft.trim();
    if (trimmed && trimmed !== conversation.name) {
      try {
        await rename({ id: conversation.id, name: trimmed });
      } catch {
        // Rename failed: keep the input open with the draft so the user can retry or press Escape.
        return;
      }
    }
    setEditing(false);
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Enter") void commit();
    if (e.key === "Escape") setEditing(false);
  }

  return { editing, draft, setDraft, inputRef, isRenaming, startEditing, commit, onKeyDown };
}
