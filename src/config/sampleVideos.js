// Official sample videos shown to users whose history is still empty. They
// were generated on the site with the prompts below (Seedance 2.5 · 新版,
// 1080p, 5 seconds) and are served as static files from /samples.
export const SAMPLE_VIDEOS = [
  {
    id: 'water-town',
    title: '江南水乡 · 晨雾推镜',
    src: '/samples/water-town.mp4',
    poster: '/samples/water-town.jpg',
    model: 'Seedance 2.5 · 新版',
    resolution: '1080p',
    ratio: '16:9',
    duration: 5,
    prompt: '清晨的江南水乡，薄雾笼罩着古石拱桥和白墙黛瓦，一叶乌篷船缓缓划过平静的水面，荡起细碎的波纹。'
      + '镜头贴着水面缓慢向前推进，暖金色的晨光穿透薄雾，水面倒映着粉墙与天光，几片落叶随水漂动。'
      + '电影级画面，浅景深，光影细腻，色彩柔和通透，无人物，无字幕。',
  },
  {
    id: 'iced-coffee',
    title: '冰美式 · 微距广告',
    src: '/samples/iced-coffee.mp4',
    poster: '/samples/iced-coffee.jpg',
    model: 'Seedance 2.5 · 新版',
    resolution: '1080p',
    ratio: '16:9',
    duration: 5,
    prompt: '一杯冰美式咖啡放在深色大理石台面上，晶莹的冰块缓缓下沉，细密的气泡持续上升，杯壁凝结的水珠缓慢滑落。'
      + '微距特写，镜头缓慢环绕杯身，侧逆光勾勒出玻璃杯的轮廓与咖啡的琥珀色层次，背景柔和虚化。'
      + '高级商业广告质感，慢动作，无文字，无品牌标识。',
  },
];
