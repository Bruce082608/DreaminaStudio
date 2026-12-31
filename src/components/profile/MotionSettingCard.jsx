import { useId, useSyncExternalStore } from 'react';
import { getMotionSnapshot, setMotionSetting, subscribeMotion } from '../../utils/motionPreference';
import { ProfileSection, SettingRow } from './ProfileParts';

const OPTIONS = [
  { value: 'system', label: '跟随系统' },
  { value: 'reduce', label: '减少动态效果' },
  { value: 'full', label: '完整动效' },
];

function describe({ setting, systemReduced, reduced }) {
  const effect = reduced ? '只保留简短的淡入淡出，不做位移、缩放和循环动画' : '页面、结果和菜单使用完整的过渡动画';
  if (setting !== 'system') return `${effect}。`;
  return `${systemReduced ? '系统已开启「减弱动态效果」' : '系统使用标准动效'}，当前${effect}。`;
}

/** Device-local choice between the system setting, reduced motion and full motion. */
export default function MotionSettingCard({ id }) {
  const motion = useSyncExternalStore(subscribeMotion, getMotionSnapshot);
  const selectId = useId();
  return (
    <ProfileSection
      description="控制页面切换、生成结果出现和菜单开合时的动画。只保存在这台设备的浏览器里。"
      id={id}
      title="界面动效"
    >
      <SettingRow hint={describe(motion)} htmlFor={selectId} label="动态效果">
        <select id={selectId} onChange={(event) => setMotionSetting(event.target.value)} value={motion.setting}>
          {OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      </SettingRow>
    </ProfileSection>
  );
}
