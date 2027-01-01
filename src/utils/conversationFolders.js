export const UNFILED_FOLDER = { key: 'folder:unfiled', name: '未归档', system: true };

/** The first few characters of a title, for lists that show many of them. Latin letters count as half a character. */
export function shortTitle(title, limit = 10) {
  const text = String(title || '').replace(/\s+/g, ' ').trim();
  let width = 0;
  let kept = '';
  for (const character of text) {
    width += character.charCodeAt(0) < 0x250 ? 0.5 : 1;
    if (width > limit) return `${kept.trimEnd()}…`;
    kept += character;
  }
  return text;
}

/**
 * Conversations under their folders, in folder order with 未归档 last. Without
 * a folder list the conversations' own folder names are used. One whose folder
 * is gone still has to be reachable, so it falls back to 未归档.
 */
export function groupConversations(conversations, folders = null) {
  const groups = new Map((folders || []).map((folder) => [folder.key, { ...folder, conversations: [] }]));
  const unfiled = groups.get(UNFILED_FOLDER.key) || { ...UNFILED_FOLDER, conversations: [] };
  groups.delete(UNFILED_FOLDER.key);
  for (const conversation of conversations) {
    const { folderKey, folderName } = conversation;
    if (!folders && folderName && folderKey !== UNFILED_FOLDER.key && !groups.has(folderKey)) {
      groups.set(folderKey, { key: folderKey, name: folderName, conversations: [] });
    }
    (groups.get(folderKey) || unfiled).conversations.push(conversation);
  }
  return [...groups.values(), ...(unfiled.conversations.length ? [unfiled] : [])];
}
