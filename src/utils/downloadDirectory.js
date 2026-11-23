const DATABASE = 'dreamina-download-settings';
const STORE = 'directories';
const PERMISSION = { mode: 'readwrite' };

export function canChooseDownloadDirectory() {
  return typeof window !== 'undefined' && typeof window.showDirectoryPicker === 'function';
}

async function directoryTransaction(mode, operation) {
  const database = await new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  try {
    return await new Promise((resolve, reject) => {
      const transaction = database.transaction(STORE, mode);
      const request = operation(transaction.objectStore(STORE));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(transaction.error || new Error('下载设置未能保存'));
    });
  } finally {
    database.close();
  }
}

export async function readDownloadDirectory(userId) {
  if (!userId || !canChooseDownloadDirectory()) return null;
  return (await directoryTransaction('readonly', (store) => store.get(userId))) || null;
}

export async function chooseDownloadDirectory(userId) {
  const directory = await window.showDirectoryPicker({
    ...PERMISSION, id: 'dreamina-downloads', startIn: 'downloads',
  });
  await directoryTransaction('readwrite', (store) => store.put(directory, userId));
  return directory;
}

export function clearDownloadDirectory(userId) {
  return directoryTransaction('readwrite', (store) => store.delete(userId));
}

export async function writableDownloadDirectory(userId) {
  const directory = await readDownloadDirectory(userId).catch(() => null);
  if (!directory) return null;
  try {
    if (await directory.queryPermission(PERMISSION) === 'granted'
      || await directory.requestPermission(PERMISSION) === 'granted') return directory;
  } catch { /* The browser may require a fresh selection. */ }
  throw new Error(`无法写入「${directory.name}」。请在个人中心的下载位置重新选择文件夹。`);
}

export async function reserveDownloadFile(directory, filename) {
  // Windows reserves these names even when a file extension is present.
  const reservedName = /^(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?=\.|$)/i;
  const safeFilename = reservedName.test(filename) ? '_' + filename : filename;
  const dot = safeFilename.lastIndexOf('.');
  const base = dot > 0 ? safeFilename.slice(0, dot) : safeFilename;
  const extension = dot > 0 ? safeFilename.slice(dot) : '';

  async function allocate() {
    for (let number = 1; ; number += 1) {
      const name = number === 1 ? safeFilename : `${base} (${number})${extension}`;
      try {
        await directory.getFileHandle(name);
      } catch (error) {
        if (error.name === 'NotFoundError') return directory.getFileHandle(name, { create: true });
        // A directory with this name also occupies the filename.
        if (error.name !== 'TypeMismatchError') throw error;
      }
    }
  }

  // A reserved file is visible to other tabs before they choose a name.
  return navigator.locks ? navigator.locks.request('dreamina-download-filename', allocate) : allocate();
}

export async function discardEmptyDownload(directory, handle) {
  try {
    const current = await directory.getFileHandle(handle.name);
    if (await current.isSameEntry(handle) && (await current.getFile()).size === 0) {
      await directory.removeEntry(handle.name);
    }
  } catch { /* Access may have been revoked during the failed download. */ }
}
