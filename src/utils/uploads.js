import { apiRequest, apiRequestPolicies } from './api.js';
import { createSubmissionIdempotencyKey } from './queueFormat';

export function createUploadKey() {
  return createSubmissionIdempotencyKey('upload');
}

const cancelled = () => Object.assign(new Error('上传已取消'), { code: 'REQUEST_ABORTED', name: 'AbortError' });

export function createUploadQueue(concurrency = 2) {
  let active = 0;
  const waiting = [];
  function drain() {
    while (active < concurrency && waiting.length) {
      const job = waiting.shift();
      job.signal?.removeEventListener('abort', job.abort);
      if (job.signal?.aborted) { job.reject(cancelled()); continue; }
      active += 1;
      Promise.resolve().then(() => {
        if (job.signal?.aborted) throw cancelled();
        return job.work();
      }).then(job.resolve, job.reject).finally(() => { active -= 1; drain(); });
    }
  }
  return {
    run(work, signal) {
      return new Promise((resolve, reject) => {
        if (signal?.aborted) { reject(cancelled()); return; }
        const job = { work, signal, resolve, reject };
        job.abort = () => {
          const index = waiting.indexOf(job);
          if (index >= 0) { waiting.splice(index, 1); reject(cancelled()); }
        };
        signal?.addEventListener('abort', job.abort, { once: true });
        waiting.push(job);
        drain();
      });
    },
  };
}

// Shared by composer, director and asset library in the same browser page.
const uploadQueue = createUploadQueue(2);
let cachedPolicy = null;
export function loadUploadPolicy(authToken) {
  if (!cachedPolicy || cachedPolicy.token !== authToken || Date.now() >= cachedPolicy.expires) {
    const entry = { token: authToken, expires: Date.now() + 15000 };
    entry.promise = apiRequest('/agent/upload-policy', {
      authToken, cache: 'no-store', requestPolicy: { timeoutMs: 12000, maxRetries: 1, retryDelayMs: 500 },
    }).catch((error) => { if (cachedPolicy === entry) cachedPolicy = null; throw error; });
    cachedPolicy = entry;
  }
  return cachedPolicy.promise;
}

export function validateUploadFile(file, kind, policy) {
  const limit = policy?.maxFileBytes?.[kind];
  if (!Number.isFinite(limit)) return '无法读取上传限制，请稍后重试';
  if (!file?.size) return `「${file?.name || '文件'}」为空`;
  if (file.size > limit) return `「${file.name}」超过${{ image: '图片', video: '视频', audio: '音频' }[kind]}大小限制（${limit / 1048576} MiB）`;
  if (file.size > policy.maxTotalBytes) return `「${file.name}」超过账号素材总容量（${policy.maxTotalBytes / 1048576} MiB）`;
  return '';
}

/** @param {{file: File, kind: import('../types/studio').MediaKind, key: string, authToken: string, library?: boolean, category?: string, signal?: AbortSignal, onStatus?: (status: import('../types/studio').UploadStatus) => void}} options */
export async function uploadMedia({ file, kind, key, authToken, library = false, category = '', signal, onStatus = () => {} }) {
  if (!key) throw new Error('缺少上传重试标识');
  onStatus('queued');
  return uploadQueue.run(async () => {
    const policy = await loadUploadPolicy(authToken);
    if (signal?.aborted) throw cancelled();
    const error = validateUploadFile(file, kind, policy);
    if (error) throw new Error(error);
    const body = new FormData();
    body.append('image', file, file.name);
    if (library && category) body.append('category', category);
    onStatus('uploading');
    const result = await apiRequest(library ? '/agent/assets' : '/agent/uploads', {
      method: 'POST', authToken, signal, body, headers: { 'Idempotency-Key': key },
      requestPolicy: { ...apiRequestPolicies.uploadAgentReference, requestLabel: `上传「${file.name}」` },
    });
    onStatus('ready');
    return result;
  }, signal);
}

/** Duration in seconds of a local video (object URL), or 0 when unknown. */
export function readMediaDuration(url, timeoutMs = 8000) {
  if (typeof document === 'undefined' || !url) return Promise.resolve(0);
  return new Promise((resolve) => {
    const video = document.createElement('video');
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      video.removeAttribute('src');
      video.load();
      resolve(Number.isFinite(value) && value > 0 ? Math.round(value * 1000) / 1000 : 0);
    };
    const timer = setTimeout(() => finish(0), timeoutMs);
    video.preload = 'metadata';
    video.muted = true;
    video.onloadedmetadata = () => finish(video.duration);
    video.onerror = () => finish(0);
    video.src = url;
  });
}
