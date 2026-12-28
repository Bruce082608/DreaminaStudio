// A plan summary can start with delivery history and provider settings. Keep
// the entire source in 制作详情 and only surface a short creative line here.
const productionText = /重试|重提|重拍|拒绝|审核|过审|原方案|替换方案|参考图|参考素材|(?:生|补)图|出图|上传|模型|分辨率|积分|扣费|报价|预算|提交|生成(?:中|失败|成功|完成|视频|图片)|提示词|全能参考|首尾帧|全托管|[0-9]\s*[:：×]\s*[0-9]|[0-9]镜|[0-9]\s*个?镜头|[0-9]{3,4}p\b|(?:seedance|seedream|novel_|image_file_|asset:|https?:\/\/)/i;

export function planHeading(view) {
  const title = view.title?.trim() || '制作方案';
  const quoted = title.match(/^《([^》]+)》\s*(.*)$/u);
  const name = quoted?.[1] || title;
  const descriptor = (quoted?.[2] || '').replace(/^[\s·｜|—-]*(?:\d+\s*(?:分钟|秒钟?))?\s*/, '')
    .replace(/[（(][^（）()]*版[）)]$/, '').trim();
  const category = descriptor && descriptor.length <= 18 && !productionText.test(descriptor) ? descriptor : '';
  const lines = (view.summary || '').match(/[^。！？\n]+[。！？]?/gu) || [];
  const pitch = lines.map(line => line.trim()).find(line => line.length >= 6 && line.length <= 76
    && !productionText.test(line) && !title.includes(line) && !line.startsWith('《' + name + '》'));
  return { name, category, pitch };
}

export function timecode(seconds) {
  const value = Math.round(seconds);
  return [Math.floor(value / 60), value % 60].map(part => String(part).padStart(2, '0')).join(':');
}

export function shotRanges(shots) {
  if (!shots.every(shot => shot.mediaType === 'video' && shot.duration > 0)) return [];
  let elapsed = 0;
  return shots.map(shot => {
    const start = timecode(elapsed);
    elapsed += Number(shot.duration);
    return start + ' – ' + timecode(elapsed);
  });
}

// The run that finished most recently can differ from the take the user picked.
// A frame preview or a rejected take is never a substitute for a finished shot.
export function planClips(shots) {
  return shots.flatMap((shot, position) => {
    if (shot.mediaType !== 'video') return [];
    const accepted = shot.state ? shot.state === 'succeeded' : shot.run?.status === 'completed';
    const id = shot.preferredRunId || (accepted && shot.run?.id);
    if (!id) return [];
    const take = shot.takes?.find(item => item.id === id && item.kind === 'video');
    return [{
      id, number: position + 1, index: shot.index, title: shot.title || '镜头 ' + (position + 1),
      duration: Number(shot.duration) || 0,
      url: take?.url || (shot.run?.id === id && shot.run.finalVideoUrl) || '',
    }];
  });
}

// Metadata may report a different duration than the requested generation length.
export function clipTimeline(clips, measured = {}) {
  let total = 0;
  const starts = clips.map(clip => {
    const start = total;
    total += measured[clip.id] || clip.duration;
    return start;
  });
  return { starts, total };
}

// The same asset can be used in several shots, in different roles. A frame
// created as part of this plan already has its own editable row.
export function planReferences(shots, generated) {
  const produced = new Set(generated.map(shot => shot.generatedReferenceId).filter(Boolean));
  const refs = new Map();
  for (const shot of [...shots, ...generated]) {
    for (const ref of shot.references || []) {
      if (!ref.id || ref.pending || produced.has(ref.id)) continue;
      if (!refs.has(ref.id)) refs.set(ref.id, { ...ref, roles: [] });
      const { roles } = refs.get(ref.id);
      if (ref.role && !roles.includes(ref.role)) roles.push(ref.role);
    }
  }
  return [...refs.values()];
}
