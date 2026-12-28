// Must match ATTACHMENT_MARKER in backend/routes/studio_agent_routes.py.
export const ATTACHMENT_MARKER = '〔参考素材〕';
export const MAX_DIRECTOR_ATTACHMENTS = 9;

export const ATTACHMENT_ACCEPT = [
  'image/jpeg', 'image/png', 'image/webp', 'image/heic', 'image/heif', 'image/avif',
  'video/mp4', 'video/quicktime', 'video/webm',
  'audio/mpeg', 'audio/mp4', 'audio/wav', 'audio/x-wav', 'audio/ogg', 'audio/flac',
  '.jpg', '.jpeg', '.png', '.webp', '.heic', '.heif', '.avif', '.mp4', '.mov', '.webm', '.mkv', '.mp3', '.m4a', '.wav', '.ogg', '.flac',
].join(',');

export function mediaKindOfFile(file) {
  const type = (file.type || '').toLowerCase();
  if (type.startsWith('image/')) return 'image';
  if (type.startsWith('video/')) return 'video';
  if (type.startsWith('audio/')) return 'audio';
  const extension = (file.name.split('.').pop() || '').toLowerCase();
  if (['jpg', 'jpeg', 'png', 'webp', 'heic', 'heif', 'avif'].includes(extension)) return 'image';
  if (['mp4', 'mov', 'webm', 'mkv'].includes(extension)) return 'video';
  if (['mp3', 'm4a', 'wav', 'ogg', 'flac'].includes(extension)) return 'audio';
  return null;
}

// Must match NOTICE_MARKER / NOTICE_DETAILS_MARKER in backend/studio_actions.py.
// Messages starting with the marker are written by the system to wake the AI
// 导演 on new results; the part after the details marker is meant for the model.
export const NOTICE_MARKER = '〔生成进度〕';
export const NOTICE_DETAILS_MARKER = '〔处理要求〕';

/** The readable lines of a system progress notice, or null for a normal message. */
export function parseNotice(text) {
  const raw = (text || '').trimStart();
  if (!raw.startsWith(NOTICE_MARKER)) return null;
  const [summary] = raw.slice(NOTICE_MARKER.length).split(NOTICE_DETAILS_MARKER);
  const lines = summary.split('\n').map((line) => line.trim()).filter(Boolean);
  return { title: lines[0] || '生成进度', lines: lines.slice(1) };
}

/** Split a stored user message into the typed text and its attachment lines. */
export function splitAttachments(text) {
  const references = [];
  const lines = [];
  for (const line of (text || '').split('\n')) {
    const trimmed = line.trim();
    if (trimmed.startsWith(ATTACHMENT_MARKER)) {
      const [id, mediaType, ...nameParts] = trimmed
        .slice(ATTACHMENT_MARKER.length)
        .split('|')
        .map((part) => part.trim());
      if (id) references.push({ id, mediaType: mediaType || 'image', name: nameParts.join(' ') || id });
    } else {
      lines.push(line);
    }
  }
  return { text: lines.join('\n').trim(), references };
}
