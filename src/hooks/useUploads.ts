import { useCallback, useEffect, useRef, useState } from 'react';
import { loadUploadPolicy, uploadMedia, validateUploadFile } from '../utils/uploads.js';
import type { MediaKind, UploadedMedia, UploadPolicy, UploadStatus } from '../types/studio';

interface UploadOptions { file: File; kind: MediaKind; key: string; library?: boolean; category?: string; onStatus?: (status: UploadStatus) => void }
interface PendingUpload { controller: AbortController; promise: Promise<UploadedMedia> }

export default function useUploads(authToken: string) {
  const requests = useRef(new Map<string, PendingUpload>());
  const mounted = useRef(true);
  const [policy, setPolicy] = useState<UploadPolicy | null>(null);
  useEffect(() => {
    mounted.current = true;
    const active = requests.current;
    let cancelled = false;
    if (authToken) loadUploadPolicy(authToken).then((value: UploadPolicy) => { if (!cancelled) setPolicy(value); }).catch(() => {});
    return () => { cancelled = true; mounted.current = false; active.forEach(({ controller }) => controller.abort()); active.clear(); };
  }, [authToken]);
  const cancel = useCallback((key: string) => requests.current.get(key)?.controller.abort(), []);
  const cancelAll = useCallback(() => requests.current.forEach(({ controller }) => controller.abort()), []);
  const upload = useCallback((options: UploadOptions): Promise<UploadedMedia> => {
    if (!mounted.current) return Promise.reject(new DOMException('上传已取消', 'AbortError'));
    const existing = requests.current.get(options.key);
    if (existing) return existing.promise;
    const controller = new AbortController();
    const entry: PendingUpload = { controller, promise: Promise.resolve({ id: '', name: '', mediaType: options.kind }) };
    entry.promise = uploadMedia({ ...options, authToken, signal: controller.signal }).finally(() => {
      if (requests.current.get(options.key) === entry) requests.current.delete(options.key);
    });
    requests.current.set(options.key, entry);
    return entry.promise;
  }, [authToken]);
  const validate = useCallback(async (file: File, kind: MediaKind) => validateUploadFile(file, kind, await loadUploadPolicy(authToken)), [authToken]);
  return { upload, validate, cancel, cancelAll, policy };
}
