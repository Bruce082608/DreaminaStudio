import { apiRequest, apiRequestPolicies } from './api.js';
import { backendFetch } from './desktopSession';
import { discardEmptyDownload, reserveDownloadFile, writableDownloadDirectory } from './downloadDirectory.js';
import { buildFolderItem, buildHistoryItems } from './historyGroups.js';
import { isNativeAndroid, isNativeDesktop, isRealDesktopHost, saveNativeMedia, shareNativeMedia, showNativeToast } from './nativeBridge.js';

function mediaKind(run) {
  const task = run.taskType || '';
  return run.mediaType || (task.includes('image') && !task.includes('video') ? 'image' : 'video');
}

function safeName(value, fallback) {
  // Keep names portable across Windows, macOS and ZIP extractors.
  // eslint-disable-next-line no-control-regex -- Strip control characters from user-provided filenames.
  return String(value || '').replace(/[\x00-\x1f\x7f<>:"/\\|?*]/g, '_')
    .replace(/^[. ]+|[. ]+$/g, '').slice(0, 64).trim() || fallback;
}

function extension(url, kind) {
  try {
    const path = new URL(url, 'https://local.invalid').pathname;
    const suffix = /\.(mp4|webm|mov|m4v|png|jpe?g|webp|gif|avif)$/i.exec(path)?.[1];
    if (suffix) return suffix.toLowerCase();
  } catch { /* Use the media kind for legacy URLs without a file suffix. */ }
  return kind === 'image' ? 'png' : 'mp4';
}

export function getRunDownloadFiles(run, title = run.idea || '生成结果') {
  if (run.status !== 'completed') return [];
  const kind = mediaKind(run);
  const scenes = (run.scenes || []).filter((scene) => scene.status === 'completed');
  const urls = kind === 'video' && run.finalVideoUrl
    ? [run.finalVideoUrl]
    : scenes.flatMap((scene) => scene.mediaUrls?.length ? scene.mediaUrls : [scene.videoUrl])
      .concat(kind === 'image' ? [run.finalVideoUrl] : []);
  const unique = [...new Set(urls.filter(Boolean))];
  const name = safeName(title, '生成结果');
  return unique.map((url, index) => ({
    url,
    runId: run.id,
    filename: `${name}${unique.length > 1 ? `_${String(index + 1).padStart(2, '0')}` : ''}.${extension(url, kind)}`,
  }));
}

function archiveShots(plan) {
  // Keep the attempt cards in submission order. A selected trial might not
  // have a regular attempt card at all, as it lives in a different folder.
  const shots = new Map(plan.shots.map(shot => [shot.index, shot]));
  for (const selection of plan.selections || []) {
    const shot = shots.get(selection.index);
    if (!shot && !selection.preferredTake && !selection.reselectTake) continue;
    shots.set(selection.index, {
      ...shot, ...selection,
      title: selection.title || shot?.title || `镜头 ${selection.index + 1}`,
    });
  }
  return [...shots.values()].sort((a, b) => (a.videoPosition ?? a.index + 1) - (b.videoPosition ?? b.index + 1));
}

export function getHistoryDownloadFiles(item, { requireSelected = false } = {}) {
  if (item.kind === 'run') return getRunDownloadFiles(item.run);
  if (item.kind === 'folder') {
    // Number the files so two records with the same prompt never collide in the ZIP.
    return (item.runs || []).flatMap((run, index) => (
      getRunDownloadFiles(run, `${String(index + 1).padStart(2, '0')}_${run.idea || '生成结果'}`)
    ));
  }
  return item.plans.flatMap((plan, planIndex) => archiveShots(plan).flatMap((shot) => {
    // Only fall back to an earlier success when no particular version was chosen.
    const run = !shot.reselectTake && [shot.run, ...(shot.olderRuns || []), shot.preferredTake].find(
      (candidate) => candidate && (!shot.preferredRunId || candidate.id === shot.preferredRunId)
        && mediaKind(candidate) === 'video' && getRunDownloadFiles(candidate).length,
    );
    if (requireSelected && !run && (shot.reselectTake || shot.preferredRunId)) {
      throw new Error(`「${shot.title}」已采用的视频不可用，请在 AI 导演中重新选择版本后再下载。`);
    }
    if (!run) return [];
    const prefix = item.plans.length > 1 ? `方案${String(planIndex + 1).padStart(2, '0')}_` : '';
    return getRunDownloadFiles(run, `${prefix}镜头${String(shot.videoPosition ?? shot.index + 1).padStart(2, '0')}_${shot.title}`);
  }));
}

async function refreshItem(item, authToken, signal) {
  if (!authToken) return item;
  if (item.kind === 'folder') {
    // A folder downloads everything in it, not only the records loaded on screen.
    const runs = [];
    for (;;) {
      const page = await apiRequest('/agent/history/group?' + new URLSearchParams({
        key: item.id, limit: '200', offset: String(runs.length),
      }), { authToken, signal });
      runs.push(...(page.runs || []));
      if (!page.runs?.length || runs.length >= Number(page.total || 0)) break;
    }
    return { ...item, ...buildFolderItem(item.id, { ...item, runs }), summaryOnly: false };
  }
  if (item.kind === 'director') {
    // Another tab may have changed the selected versions since this folder
    // opened. Fetch the choices and renewed URLs in the same group request.
    const group = await apiRequest('/agent/history/group?' + new URLSearchParams({ key: item.id }), { authToken, signal });
    const fresh = buildHistoryItems(group.runs, group.plans).find(entry => entry.kind === 'director' && entry.id === item.id);
    if (!fresh) throw new Error('历史记录已删除或发生变化，请刷新后重试。');
    return { ...fresh, title: group.title || fresh.title };
  }
  // History can stay open longer than a signed output URL is valid.
  const run = await apiRequest(`/agent/runs/${encodeURIComponent(item.run.id)}`, {
    authToken, signal, requestPolicy: apiRequestPolicies.agentRunStatus,
  });
  return { ...item, run };
}

async function fetchMedia(url, signal) {
  const response = await backendFetch(url, { signal });
  if (!response.ok) {
    throw new Error(response.status === 403
      ? '下载链接已过期，请刷新历史记录后重试。'
      : `视频或图片下载失败（HTTP ${response.status}），请稍后重试。`);
  }
  const type = (response.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
  if (type.startsWith('text/') || type === 'application/json' || type.endsWith('+json') || type === 'multipart/byteranges') {
    throw new Error('下载地址未返回媒体文件，请刷新历史记录后重试。');
  }
  return response;
}

// A proxy can return 200 and still forward a partial Content-Range.
function checkMediaRange(response, size) {
  const value = response.headers.get('content-range');
  if (response.status !== 206 && value == null) return;
  const range = value?.trim().match(/^bytes\s+0-(\d+)\/(\d+)$/i);
  if (!range || Number(range[1]) !== size - 1 || Number(range[2]) !== size) {
    throw new Error('媒体文件不完整，请刷新历史记录后重试。');
  }
}

export async function createDownloadBlob(files, { archive = false, signal, onProgress = () => {}, sink = null } = {}) {
  if (!files.length) throw new Error('暂无可下载的文件，请等待生成完成。');
  if (!archive && files.length === 1) {
    const response = await fetchMedia(files[0].url, signal);
    const blob = await response.blob();
    if (!blob.size) throw new Error('媒体文件为空，请稍后重试。');
    checkMediaRange(response, blob.size);
    onProgress(1, 1);
    return blob;
  }

  const { Zip, ZipPassThrough } = await import('fflate');
  const chunks = [];
  const pending = [];
  async function flush() {
    if (!sink) return;
    while (pending.length) {
      if (signal?.aborted) throw new DOMException('下载已取消', 'AbortError');
      await sink.write(pending.shift());
    }
  }
  let zipError;
  // Video and image outputs are already compressed; store them without recompression.
  const zip = new Zip((error, data) => {
    if (error) zipError = error;
    else if (sink) pending.push(data);
    else chunks.push(new Blob([data]));
  });
  try {
    for (const [index, file] of files.entries()) {
      const response = await fetchMedia(file.url, signal);
      const entry = new ZipPassThrough(file.filename);
      zip.add(entry);
      let size = 0;
      if (response.body) {
        const reader = response.body.getReader();
        try {
          while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            size += value.byteLength;
            entry.push(value);
            if (zipError) throw zipError;
            await flush();
          }
        } finally {
          await reader.cancel().catch(() => {});
          reader.releaseLock();
        }
      } else {
        const data = new Uint8Array(await response.arrayBuffer());
        size = data.byteLength;
        entry.push(data);
        await flush();
      }
      if (!size) throw new Error(`「${file.filename}」文件为空，请稍后重试。`);
      checkMediaRange(response, size);
      entry.push(new Uint8Array(), true);
      if (zipError) throw zipError;
      await flush();
      onProgress(index + 1, files.length);
    }
    zip.end();
    if (zipError) throw zipError;
    await flush();
    if (sink) return null;
    return new Blob(chunks, { type: 'application/zip' });
  } catch (error) {
    zip.terminate();
    throw error;
  }
}

export function saveDownloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  // Give the browser time to take ownership of the download before releasing it.
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

const SHARE_TYPES = { mp4: 'video/mp4', mov: 'video/quicktime', webm: 'video/webm', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp' };

/** A File with a media type the system share sheet recognises (保存视频 / 存储图像). */
export function toShareFile(blob, filename) {
  const suffix = String(filename).split('.').pop().toLowerCase();
  return new File([blob], filename, { type: SHARE_TYPES[suffix] || blob.type || 'application/octet-stream' });
}

/** Whether this browser can hand ``file`` to the system share sheet. */
export function canShareFile(file) {
  return typeof navigator !== 'undefined'
    && typeof navigator.share === 'function'
    && Boolean(navigator.canShare?.({ files: [file] }));
}

/**
 * Opens the share sheet for ``file``. Resolves to 'shared', 'cancelled' or
 * 'needs-tap' (the download took long enough that the browser no longer
 * counts the original tap; the caller shows a button that calls this again).
 */
export async function shareFile(file) {
  if (isNativeAndroid()) {
    await shareNativeMedia({
      blob: file,
      filename: file.name || 'dreamina_output',
      mimeType: file.type || '',
    });
    return 'shared';
  }
  try {
    await navigator.share({ files: [file] });
    return 'shared';
  } catch (error) {
    if (error?.name === 'AbortError') return 'cancelled';
    if (error?.name === 'NotAllowedError') return 'needs-tap';
    throw error;
  }
}

export function downloadLocationMessage(result) {
  if (result?.outcome !== 'saved') return '';
  if (result.locationLabel) return `已保存到「${result.locationLabel}」`;
  if (result.directoryName) return `已保存到「${result.directoryName}」`;
  if (result.destination === 'picker') return '已保存到所选位置';
  return '已开始下载，可在浏览器下载记录中查看位置';
}

export async function downloadHistoryItem(item, options = {}) {
  const singleFile = Number.isInteger(options.fileIndex);
  const archiveRequested = !singleFile && (item.kind !== 'run' || getHistoryDownloadFiles(item).length > 1);
  const nativeAndroid = isNativeAndroid();
  const nativeDesktop = isNativeDesktop() && isRealDesktopHost();
  const nativeFileBridge = nativeAndroid || nativeDesktop;
  const directory = nativeFileBridge ? null : await writableDownloadDirectory(options.userId);
  if (options.signal?.aborted) throw new DOMException('下载已取消', 'AbortError');
  // Invoke the picker while the click still has user activation. Buffered ZIP
  // remains the compatible fallback for browsers without a writable file API.
  let fileHandle = null;
  if (!nativeFileBridge && !directory && archiveRequested && typeof window !== 'undefined' && typeof window.showSaveFilePicker === 'function') {
    try {
      fileHandle = await window.showSaveFilePicker({ suggestedName: safeName(item.title || item.run?.idea, '生成结果') + '.zip',
        types: [{ description: 'ZIP 归档', accept: { 'application/zip': ['.zip'] } }] });
    } catch (error) {
      if (error.name === 'AbortError') return;
      if (error.name !== 'SecurityError') throw error;
    }
  }
  let sink = null;
  try {
    const fresh = await refreshItem(item, options.authToken, options.signal);
    if (options.signal?.aborted) throw new DOMException('下载已取消', 'AbortError');
    const available = getHistoryDownloadFiles(fresh, { requireSelected: true });
    const files = singleFile ? available.slice(options.fileIndex, options.fileIndex + 1) : available;
    if (!files.length) throw new Error('暂无可下载的文件，请等待生成完成。');
    const archive = archiveRequested || fresh.kind !== 'run' || files.length > 1;
    const filename = archive
      ? `${safeName(fresh.title || fresh.run?.idea, '生成结果')}.zip`
      : files[0].filename;

    // Native Android / Windows Desktop: stream single media or ZIP directly via host bridge.
    if (nativeFileBridge) {
      if (!archive) {
        const saved = await saveNativeMedia({
          url: files[0].url,
          filename,
          authToken: options.authToken || '',
        });
        if (saved?.cancelled) return { outcome: 'cancelled' };
        options.onProgress?.(1, 1);
        const label = saved?.locationLabel || (nativeDesktop ? '本地下载目录' : '系统相册');
        if (nativeAndroid) void showNativeToast(`已保存到 ${label}`);
        return {
          outcome: 'saved',
          locationLabel: label,
          filePath: saved?.filePath || '',
          filename: saved?.filename || filename,
        };
      }
      const blob = await createDownloadBlob(files, { ...options, archive: true, sink: null });
      if (options.signal?.aborted) throw new DOMException('下载已取消', 'AbortError');
      const saved = await saveNativeMedia({
        blob,
        filename,
        mimeType: 'application/zip',
        signal: options.signal,
      });
      if (saved?.cancelled) return { outcome: 'cancelled' };
      const label = saved?.locationLabel || (nativeDesktop ? '本地下载目录' : '系统下载目录');
      if (nativeAndroid) void showNativeToast(`已保存到 ${label}`);
      return {
        outcome: 'saved',
        locationLabel: label,
        filePath: saved?.filePath || '',
        filename: saved?.filename || filename,
      };
    }

    if (directory) fileHandle = await reserveDownloadFile(directory, filename);
    if (fileHandle) sink = await fileHandle.createWritable();
    const blob = await createDownloadBlob(files, { ...options, archive, sink });
    if (sink && !archive) await sink.write(blob);
    if (options.signal?.aborted) throw new DOMException('下载已取消', 'AbortError');
    if (sink) {
      await sink.close();
      return directory
        ? { outcome: 'saved', directoryName: directory.name, filename: fileHandle.name }
        : { outcome: 'saved', destination: 'picker' };
    }
    // Phones: one video or image goes to the share sheet, which can save it
    // to the photo library; a plain download would land in Files instead.
    if (options.preferShare && !archive) {
      const file = toShareFile(blob, filename);
      if (canShareFile(file)) {
        const outcome = await shareFile(file);
        return outcome === 'needs-tap' ? { outcome, file } : { outcome };
      }
    }
    saveDownloadBlob(blob, filename);
    return { outcome: 'saved', destination: 'browser' };
  } catch (error) {
    if (sink) await sink.abort().catch(() => {});
    if (directory && fileHandle) await discardEmptyDownload(directory, fileHandle);
    if (directory && ['NotAllowedError', 'NotFoundError', 'NoModificationAllowedError', 'QuotaExceededError'].includes(error.name)) {
      throw new Error(`无法保存到「${directory.name}」，请检查文件夹权限和磁盘空间后重试。`, { cause: error });
    }
    throw error;
  }
}
