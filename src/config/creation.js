export const singleClipDurationOptions = Array.from({ length: 11 }, (_, index) => index + 5);

export const ratioOptions = ['16:9', '9:16', '1:1'];

export const jimengModelOptions = [
  {
    value: 'seedance2.0fast',
    label: 'Seedance 2.0 Fast',
    shortLabel: 'Seedance 2.0 Fast',
    pricePer5: 10,
    priceLabel: '10积分 / 5秒',
    speed: '更快',
    quality: '标准',
    cost: '10积分 / 5秒',
  },
  {
    value: 'seedance2.0',
    label: 'Seedance 2.0',
    shortLabel: 'Seedance 2.0',
    pricePer5: 15,
    priceLabel: '15积分 / 5秒',
    speed: '均衡',
    quality: '高',
    cost: '15积分 / 5秒',
  },
  {
    value: 'seedance2.0_vip',
    label: 'Seedance 2.0 VIP',
    shortLabel: 'Seedance 2.0 VIP',
    pricePer5: 70,
    priceLabel: '70积分 / 5秒',
    speed: '较慢',
    quality: '最高',
    cost: '70积分 / 5秒',
  },
  {
    value: 'seedance2.0fast_vip',
    label: 'Seedance 2.0 Fast VIP',
    shortLabel: 'Seedance 2.0 Fast VIP',
    pricePer5: 45,
    priceLabel: '45积分 / 5秒',
    speed: '快',
    quality: '高',
    cost: '45积分 / 5秒',
  },
  {
    value: 'seedance2.5',
    label: 'Seedance 2.5',
    shortLabel: 'Seedance 2.5',
    pricePer5: 130,
    priceLabel: '130积分 / 5秒',
    speed: '旗舰',
    quality: '最高',
    cost: '130积分 / 5秒',
  },
  {
    value: 'seedance2.0mini',
    label: 'Seedance 2.0 Mini',
    shortLabel: 'Seedance 2.0 Mini',
    pricePer5: 30,
    priceLabel: '30积分 / 5秒',
    speed: '最快',
    quality: '轻量',
    cost: '30积分 / 5秒',
  },
];

export const jimengCliDocs = [
  {
    title: '登录与账号',
    points: [
      '首次使用先运行 dreamina login；本地会保存 OAuth 登录态。',
      'headless 登录会输出 verification_uri、user_code、device_code，需要再用 checklogin 完成登录。',
      'dreamina user_credit 可读取账号剩余积分，dreamina list_task 可查看最近任务。',
    ],
  },
  {
    title: '视频生成命令',
    points: [
      'prompt-only 视频使用 dreamina text2video。',
      '带参考图、视频或音频时使用 dreamina multimodal2video；本地文件会自动上传。',
      '异步任务可用 --poll 短暂等待；后续用 dreamina query_result --submit_id 查询。',
    ],
  },
  {
    title: '模型与限制',
    points: [
      '平台支持 Seedance 2.5，以及 Seedance 2.0 的普通、VIP、Fast、Fast VIP 和 Mini 通道。',
      '单片视频 duration 支持 5-15 秒，每次提交生成一个完整视频。',
      'ratio 支持 1:1、3:4、16:9、4:3、9:16、21:9；当前创作台开放常用画幅。',
    ],
  },
  {
    title: '素材与分辨率',
    points: [
      'multimodal2video 至少需要一个 image 或 video 输入。',
      '参考素材限制：image<=9、video<=3、audio<=3；audio 需为 2-15 秒。',
      '当前创作台统一输出 720p；Seedance 2.0 Mini 支持参考图生成。',
    ],
  },
  {
    title: '计费与风险',
    points: [
      '所有真实生成都会消耗积分，测试前应先确认账号余额。',
      'CLI 帮助不直接给出固定积分单价，实际消耗以 list_task 返回的 credit_count 为准。',
      '部分高内容安全风险模型首次使用前可能需要在 Web 端授权；遇到 AigcComplianceConfirmationRequired 后先完成网页确认再重试。',
    ],
  },
];

export function getJimengModelOption(value) {
  return jimengModelOptions.find((option) => option.value === value) || jimengModelOptions[0];
}

export function calculateCreditCost(model, durations) {
  const option = getJimengModelOption(model);
  return durations.reduce((sum, duration) => (
    sum + Math.max(Math.ceil(Number(duration || 0) / 5), 1) * option.pricePer5
  ), 0);
}
