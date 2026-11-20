// Brand marks for the generation channels, keyed by modelProviderGroups[].key.
// The SVGs come from the lobehub icon set (@lobehub/icons-static-svg, MIT);
// the marks themselves belong to their owners and only identify the channel.
import comfyui from '../../assets/providers/comfyui.svg';
import jimeng from '../../assets/providers/jimeng.svg';
import minimax from '../../assets/providers/minimax.svg';
import volcengine from '../../assets/providers/volcengine.svg';

export const providerLogos = {
  jimeng,
  // 即梦短剧 CLI 通道仍是即梦，沿用同一标识。
  novel: jimeng,
  minimax,
  ark: volcengine,
  comfyui,
};
