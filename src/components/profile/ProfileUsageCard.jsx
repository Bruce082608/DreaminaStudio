import { FolderOpen, Loader2 } from 'lucide-react';
import { formatNumber } from '../../utils/formatters';
import { ProfileSection } from './ProfileParts';
import { chinaMonth, formatBytes } from './profileFormat';

function Figure({ label, unit, value }) {
  return (
    <div className="profile-figure">
      <span>{label}</span>
      <strong>{formatNumber(value ?? 0, '0')}{unit ? <small>{unit}</small> : null}</strong>
    </div>
  );
}

/** This month's output and credits, plus how full the asset library is. */
export default function ProfileUsageCard({ error, id, onOpenLibrary, usage }) {
  const storage = usage?.storage;
  const ratio = storage ? Math.min(1, storage.libraryBytes / Math.max(1, storage.libraryLimitBytes)) : 0;
  const tone = ratio >= 0.9 ? 'is-danger' : ratio >= 0.7 ? 'is-warm' : '';
  const month = usage ? chinaMonth(usage.monthStart) : '本月';

  return (
    <ProfileSection
      description={usage ? `${month}的创作与积分消耗，按北京时间统计。` : '本月的创作与积分消耗。'}
      id={id}
      title="创作数据"
    >
      {!usage ? (
        <p className={`profile-loading${error ? ' is-error' : ''}`} role={error ? 'alert' : 'status'}>
          {error || <><Loader2 className="spin" size={15} />正在读取创作数据</>}
        </p>
      ) : (
        <>
          <div className="profile-figures">
            <Figure label={`${month}生成视频`} unit="个" value={usage.month.videos} />
            <Figure label={`${month}生成图片`} unit="张" value={usage.month.images} />
            <Figure label={`${month}消耗积分`} value={usage.month.creditsSpent} />
          </div>
          <p className="profile-total">
            累计生成 {formatNumber(usage.total.videos, '0')} 个视频、{formatNumber(usage.total.images, '0')} 张图片，
            共消耗 {formatNumber(usage.total.creditsSpent, '0')} 积分
          </p>
          <div className="profile-storage">
            <div className="profile-storage-head">
              <div>
                <span>素材库空间</span>
                <strong>
                  {formatBytes(storage.libraryBytes)}
                  <small> / {formatBytes(storage.libraryLimitBytes)}</small>
                </strong>
              </div>
              <button className="profile-link-button" type="button" onClick={onOpenLibrary}>
                <FolderOpen size={15} />
                管理素材库
              </button>
            </div>
            <div
              aria-label="素材库空间用量"
              aria-valuemax={100}
              aria-valuemin={0}
              aria-valuenow={Math.round(ratio * 100)}
              className={`profile-meter ${tone}`}
              role="progressbar"
            >
              <span style={{ width: `${Math.max(ratio * 100, storage.libraryBytes ? 1 : 0)}%` }} />
            </div>
            <p className="profile-storage-note">
              已保存 {storage.libraryCount} / {storage.libraryLimitCount} 张图片
              {ratio >= 0.9 ? '，空间快满了，可删除不再需要的图片' : ''}
            </p>
          </div>
        </>
      )}
    </ProfileSection>
  );
}
