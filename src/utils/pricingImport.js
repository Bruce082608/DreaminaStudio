const pricingLabels = {
  videoModels: '视频模型', videoResolutionMultipliers: '视频分辨率倍率',
  imageModels: '图片模型', imageUpscale: '图片放大', novelVideoModels: '即梦新版',
  videoUpscale: '视频超分', multiframePer5Seconds: '多帧每 5 秒',
  arkCreditsPerYuan: '方舟每元积分', arkMinimumCredits: '方舟最低积分',
  minimaxCreditsPerYuan: 'MiniMax 每元积分', minimaxMinimumCredits: 'MiniMax 最低积分',
  zexiCreditsPerYuan: '泽西每元积分', zexiMinimumCredits: '泽西最低积分',
  localVideoPerVideo: '本地视频每条', creditYuanHint: '每积分折合人民币',
};

const packageLabels = {
  label: '名称', credits: '积分', priceCny: '售价', originalPriceCny: '原价',
  enabled: '上架状态', badge: '角标', purchaseUrl: '购买链接',
};

function isRecord(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function display(value) {
  if (typeof value === 'boolean') return value ? '已上架' : '已下架';
  return value == null || value === '' ? '无' : String(value);
}

// Diff only fields the server imports. The file can also contain export
// metadata, which must never supply the current revision for confirmation.
export function reviewPricingImport(file, current) {
  if (!isRecord(file) || (file.pricing == null && file.packages == null)) {
    throw new Error('文件中没有模型定价或充值套餐配置。');
  }
  if (file.version !== undefined && file.version !== 1) throw new Error('仅支持版本 1 的定价配置。');
  const changes = [];
  function compare(label, oldValue, value, depth = 0) {
    if (isRecord(value) && depth < 2) {
      const entries = Object.entries(value);
      if (entries.length === 0) throw new Error(`${label} 的配置为空。`);
      for (const [key, next] of entries) compare(`${label} · ${key}`, oldValue?.[key], next, depth + 1);
      return;
    }
    if (value !== null && typeof value === 'object') throw new Error(`${label} 的格式不正确。`);
    if (oldValue !== undefined && display(oldValue) === display(value)) return;
    changes.push({ label, before: current ? display(oldValue) : '未知', after: display(value) });
  }
  if (file.pricing != null) {
    const categories = isRecord(file.pricing) ? Object.keys(file.pricing).filter(key => key !== 'updatedAt') : [];
    if (!categories.length) throw new Error('模型定价配置不能为空。');
    for (const key of categories) {
      if (!Object.hasOwn(pricingLabels, key)) throw new Error(`未识别的定价项目「${key}」，请核对文件。`);
      compare(pricingLabels[key], current?.pricing?.[key], file.pricing[key]);
    }
  }
  if (file.packages != null) {
    const entries = Array.isArray(file.packages)
      ? file.packages.map(item => [item?.id, item])
      : isRecord(file.packages) ? Object.entries(file.packages) : [];
    if (!entries.length) throw new Error('充值套餐配置不能为空。');
    const seen = new Set();
    for (const [id, item] of entries) {
      if (!id || !isRecord(item) || seen.has(id)) throw new Error('充值套餐编号缺失或重复。');
      seen.add(id);
      const existing = current?.packages?.find(entry => entry.id === id);
      if (current?.packages && !existing) throw new Error(`未找到充值套餐「${id}」。`);
      if (!item.credits || !item.priceCny) throw new Error(`套餐「${id}」缺少积分或售价。`);
      for (const [key, label] of Object.entries(packageLabels)) {
        if (!Object.hasOwn(item, key)) continue;
        if (item[key] == null && ['enabled', 'label'].includes(key)) continue;
        compare(`${existing?.label || id} · ${label}`, existing?.[key], item[key], 2);
      }
    }
  }
  return {
    changes,
    payload: { version: 1, pricing: file.pricing, packages: file.packages, expectedRevision: current?.revision },
  };
}
