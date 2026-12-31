// Brand marks for the generation channels, keyed by modelProviderGroups[].key.
// The four channel SVGs come from the lobehub icon set (@lobehub/icons-static-svg, MIT);
// the marks themselves belong to their owners and only identify the channel.
import comfyui from '../../assets/providers/comfyui.svg';
import jimeng from '../../assets/providers/jimeng.svg';
import minimax from '../../assets/providers/minimax.svg';
import volcengine from '../../assets/providers/volcengine.svg';
import zexi from '../../assets/providers/zexi.png';
import wan from '../../assets/providers/wan.svg';
import happywan from '../../assets/providers/happywan.svg';
import magi from '../../assets/providers/magi.svg';

export const providerLogos = {
  jimeng,
  // 即梦短剧 CLI 通道仍是即梦，沿用同一标识。
  novel: jimeng,
  minimax,
  ark: volcengine,
  zexi,
  comfyui,
};

// Zexi's API key groups mix several model families. Use the catalogue ID
// for the series filters, keeping the channel icon on the trigger.
export const zexiSeries = [
  { key: 'seedance', label: 'Seedance', logo: jimeng },
  { key: 'minimax', label: 'MiniMax', logo: minimax },
  { key: 'wan', label: '万相', logo: wan },
  { key: 'happywan', label: 'HappyWan', logo: happywan },
  { key: 'magi', label: 'Magi', logo: magi },
];

export function zexiModelSeries(id) {
  const key = id.startsWith('doubao-seedance') || id.startsWith('sd2.5-') ? 'seedance' : id;
  return zexiSeries.find((series) => key.startsWith(series.key));
}
