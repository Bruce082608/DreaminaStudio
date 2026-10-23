// Must match ATTACHMENT_MARKER in backend/routes/studio_agent_routes.py.
export const ATTACHMENT_MARKER = '〔参考素材〕';

export const ATTACHMENT_ACCEPT = [
  'image/jpeg', 'image/png', 'image/webp',
  'video/mp4', 'video/quicktime', 'video/webm',
  'audio/mpeg', 'audio/mp4', 'audio/wav', 'audio/x-wav', 'audio/ogg', 'audio/flac',
  '.jpg', '.jpeg', '.png', '.webp', '.mp4', '.mov', '.webm', '.mkv', '.mp3', '.m4a', '.wav', '.ogg', '.flac',
].join(',');

export function mediaKindOfFile(file) {
  const type = (file.type || '').toLowerCase();
  if (type.startsWith('image/')) return 'image';
  if (type.startsWith('video/')) return 'video';
  if (type.startsWith('audio/')) return 'audio';
  const extension = (file.name.split('.').pop() || '').toLowerCase();
  if (['jpg', 'jpeg', 'png', 'webp'].includes(extension)) return 'image';
  if (['mp4', 'mov', 'webm', 'mkv'].includes(extension)) return 'video';
  if (['mp3', 'm4a', 'wav', 'ogg', 'flac'].includes(extension)) return 'audio';
  return null;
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
