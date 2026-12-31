import { LockKeyhole } from 'lucide-react';
import { browserKey } from '../utils/localAgent';
import {
  ClaudeBrandIcon, ComputerDeviceIcon, DeepSeekBrandIcon, DirectorNormalModelIcon,
  DirectorUncensoredModelIcon, OpenAiBrandIcon,
} from './LocalAgentIcons';
import { SingleDropdownControl } from './workspace/WorkspaceControls';

const icons = { claude: ClaudeBrandIcon, codex: OpenAiBrandIcon, dsh: DeepSeekBrandIcon };
const localKey = (bridge, agent) => `local:${bridge.id}:${agent.id}`;

/** One model menu for both transports. Only a cloud choice ever goes to /studio-agent/chat. */
export default function DirectorModelPicker({
  access, userId, bridges, bridge, agent, authorised, onLocal, onCloud, value, disabled, describedBy, localRunning,
}) {
  const computers = (bridges || []).filter(pc => browserKey(userId, pc.id));
  const local = computers.flatMap(pc => pc.online ? (pc.agents || []).map(engine => ({
    value: localKey(pc, engine),
    label: engine.name,
    icon: icons[engine.id] ?? ComputerDeviceIcon,
    description: engine.problem || `本机 · ${pc.name}`, status: 'local-model',
    disabled: localRunning && (bridge?.id !== pc.id || agent?.id !== engine.id),
    pc, engine,
  })) : []);
  if (!local.length || (!value && (!authorised || !agent))) {
    local.push({ value: 'local', label: '本机 Agent', icon: ComputerDeviceIcon, status: 'local-model',
      description: computers.length ? '重新连接已配对的电脑' : '首次使用需连接电脑 · 支持 Codex、Claude Code 和 DeepSeek Harness' });
  }
  let status;
  if (access === null) status = '检查中';
  else if (access.uncensoredSetupRequired) status = '待配置';
  else if (!access.uncensoredEnabled) status = '未开放';
  else if (!access.uncensoredEligible) status = '需充值';
  const selected = value || (authorised && bridge?.online && agent ? localKey(bridge, agent) : 'local');
  return (
    <SingleDropdownControl compact type="director" label="导演模型" icon={DirectorNormalModelIcon}
      value={selected} disabled={disabled} describedBy={describedBy}
      options={[
        { value: 'normal', label: '正常', description: '默认模型，适合日常创作', icon: DirectorNormalModelIcon },
        { value: 'uncensored', label: '无审查', description: '对话限制更少', icon: DirectorUncensoredModelIcon,
          meta: status, metaIcon: access ? LockKeyhole : undefined },
        ...local,
      ]}
      onChange={(choice) => {
        const option = local.find(item => item.value === choice);
        if (option) onLocal(option.pc, option.engine);
        else onCloud(choice);
      }} />
  );
}
