import { useEffect, useState } from 'react';
import { FolderOpen } from 'lucide-react';
import {
  canChooseDownloadDirectory,
  chooseDownloadDirectory,
  clearDownloadDirectory,
  readDownloadDirectory,
} from '../../utils/downloadDirectory';
import { isNativeAndroid, isNativeDesktop, isRealDesktopHost } from '../../utils/nativeBridge';
import {
  desktopChooseDownloadDir,
  desktopGetDownloadDir,
  desktopResetDownloadDir,
  desktopRevealFile,
} from '../../utils/desktopBridge';
import { ProfileSection, SettingRow, StatusLine } from './ProfileParts';

export default function DownloadLocationCard({ id, userId }) {
  const nativeAndroid = isNativeAndroid();
  const realDesktop = isNativeDesktop() && isRealDesktopHost();
  const supported = !nativeAndroid && !realDesktop && canChooseDownloadDirectory();
  const [directory, setDirectory] = useState(undefined);
  const [desktopDir, setDesktopDir] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);

  useEffect(() => {
    if (!realDesktop) return undefined;
    let active = true;
    desktopGetDownloadDir()
      .then((res) => {
        if (active && res?.path) setDesktopDir(res.path);
      })
      .catch(() => {
        if (active) setStatus({ tone: 'error', text: '无法读取桌面客户端默认下载位置。' });
      });
    return () => { active = false; };
  }, [realDesktop]);

  useEffect(() => {
    if (!supported || !userId) return undefined;
    let active = true;
    readDownloadDirectory(userId).then((saved) => {
      if (active) setDirectory(saved);
    }).catch(() => {
      if (active) {
        setDirectory(null);
        setStatus({ tone: 'error', text: '无法读取浏览器中的下载设置。' });
      }
    });
    return () => { active = false; };
  }, [supported, userId]);

  async function choose() {
    setBusy(true);
    setStatus(null);
    try {
      if (realDesktop) {
        const res = await desktopChooseDownloadDir();
        if (!res?.cancelled && res?.path) {
          setDesktopDir(res.path);
          setStatus({ tone: 'success', text: '下载文件夹已更新。' });
        }
      } else {
        setDirectory(await chooseDownloadDirectory(userId));
      }
    } catch (error) {
      if (error.name !== 'AbortError') {
        setStatus({ tone: 'error', text: realDesktop ? '无法设置下载文件夹。' : '无法设置下载文件夹，请确认浏览器权限后重试。' });
      }
    } finally {
      setBusy(false);
    }
  }

  async function reset() {
    setBusy(true);
    setStatus(null);
    try {
      if (realDesktop) {
        const res = await desktopResetDownloadDir();
        if (res?.path) setDesktopDir(res.path);
        setStatus({ tone: 'success', text: '已恢复默认下载位置。' });
      } else {
        await clearDownloadDirectory(userId);
        setDirectory(null);
      }
    } catch {
      setStatus({ tone: 'error', text: '无法恢复默认下载位置，请重试。' });
    } finally {
      setBusy(false);
    }
  }

  const loading = supported && directory === undefined && Boolean(userId);
  const location = nativeAndroid
    ? '相册「Dreamina Studio」'
    : realDesktop
      ? (desktopDir || '正在读取…')
      : loading
        ? '正在读取…'
        : directory?.name || '浏览器默认';

  return (
    <ProfileSection
      id={id}
      title="下载位置"
      description={nativeAndroid
        ? '视频和图片保存到系统相册，多文件 ZIP 保存到「下载/Dreamina Studio」。'
        : realDesktop
          ? '桌面端生成的图片、视频及 ZIP 归档将直接保存到此文件夹。'
          : supported
            ? '适用于当前浏览器中的图片、视频和 ZIP 下载。'
            : '此浏览器的保存位置由浏览器下载设置管理，可在下载记录中查看文件位置。'}
    >
      <SettingRow label="默认下载文件夹">
        <div className="profile-download-location">
          <span className="profile-readonly" title={realDesktop ? desktopDir : directory?.name} role="status">
            <FolderOpen size={16} aria-hidden="true" />
            {location}
          </span>
          {realDesktop ? (
            <div className="profile-download-location-actions">
              <button className="profile-secondary" type="button" disabled={busy} onClick={choose}>
                更换文件夹
              </button>
              {desktopDir ? (
                <button
                  className="profile-secondary"
                  type="button"
                  disabled={busy}
                  onClick={() => void desktopRevealFile(desktopDir)}
                >
                  打开文件夹
                </button>
              ) : null}
              <button className="profile-link-button" type="button" disabled={busy} onClick={reset}>
                恢复默认
              </button>
            </div>
          ) : supported ? (
            <div className="profile-download-location-actions">
              <button className="profile-secondary" type="button" disabled={loading || busy || !userId} onClick={choose}>
                {directory ? '更换文件夹' : '选择文件夹'}
              </button>
              {directory ? (
                <button className="profile-link-button" type="button" disabled={busy} onClick={reset}>恢复默认</button>
              ) : null}
            </div>
          ) : null}
        </div>
        <StatusLine status={status} />
      </SettingRow>
    </ProfileSection>
  );
}
