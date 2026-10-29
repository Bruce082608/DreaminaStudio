import { useEffect, useState } from 'react';
import {
  ArrowRight,
  Check,
  ChevronDown,
  CircleDollarSign,
  Crown,
  Film,
  Gauge,
  ImagePlus,
  Play,
  Sparkles,
  TrendingDown,
  Upload,
  Workflow,
  Zap,
} from 'lucide-react';
import { videoModelCreditPrices, videoModelDisplayNames } from '../config/creation';
import { apiRequest } from '../utils/api';
import '../styles/homepage.css';

const homeAssets = {
  hero: new URL('../assets/home-hero.webp', import.meta.url).href,
  reference: new URL('../assets/home-continuity.webp', import.meta.url).href,
  model: new URL('../assets/home-fragments.webp', import.meta.url).href,
  delivery: new URL('../assets/home-orchestration.webp', import.meta.url).href,
};

const capabilities = [
  {
    icon: ImagePlus,
    number: '01',
    label: '参考图生成',
    title: '用参考图锁定主体，再描述你想要的动作。',
    text: '上传人物、商品或场景参考图并填写名称，提示词中的引用会被准确映射到即梦素材槽位。',
    meta: ['最多 6 张', '名称绑定', '主体一致'],
    image: homeAssets.reference,
    imageAlt: '以参考图生成视频的画面示例',
  },
  {
    icon: Zap,
    number: '02',
    label: '模型选择',
    title: '从轻量快速到旗舰画质，按任务选择。',
    text: 'Seedance 多款模型、常用画幅和 5 至 15 秒时长集中在同一个创作面板，提交前即可看到积分预算。',
    meta: ['Seedance', '5-15 秒', '多种画幅'],
    image: homeAssets.model,
    imageAlt: 'AI 视频模型生成的多个画面示例',
  },
  {
    icon: Workflow,
    number: '03',
    label: '任务交付',
    title: '排队、生成、退款与结果，都有明确状态。',
    text: '任务进入账号池后持续跟踪即梦官方状态；未交付时自动退回本站积分，完成后可直接预览和下载。',
    meta: ['实时排队', '失败退款', '结果下载'],
    image: homeAssets.delivery,
    imageAlt: '视频生成任务状态工作台',
  },
];

const creationSteps = [
  { title: '上传参考', text: '添加主体图片并填写清晰名称。' },
  { title: '描述画面', text: '写下动作、环境、镜头和声音。' },
  { title: '选择参数', text: '确认模型、时长与画幅。' },
  { title: '提交生成', text: '跟踪进度并预览最终视频。' },
];

const premiumPackage = { label: '尊享包', credits: 3000, priceCny: 218 };
const premiumCreditRate = premiumPackage.priceCny / premiumPackage.credits;
const pricingComparisonSpecs = [
  { value: 'seedance2.5', officialPrice: null },
  { value: 'seedance2.0', officialPrice: 4.5 },
  { value: 'seedance2.0fast', officialPrice: 3, featured: true },
  { value: 'seedance2.0_vip', officialPrice: 21 },
  { value: 'seedance2.0fast_vip', officialPrice: 13.5 },
  { value: 'seedance2.0mini', officialPrice: 9 },
];

function buildPricingComparisons(pricing, availability) {
  const activePrices = pricing?.videoModels || videoModelCreditPrices;
  return pricingComparisonSpecs.filter((item) => availability?.enabled?.[item.value] !== false).map((item) => {
    const pricePer5 = Number(activePrices[item.value] ?? videoModelCreditPrices[item.value]);
    const creditsPer15Seconds = pricePer5 * 3;
    const studioPrice = creditsPer15Seconds * premiumCreditRate;
    const hasOfficialPrice = Number.isFinite(item.officialPrice);
    return {
      ...item,
      label: videoModelDisplayNames[item.value] || item.value,
      creditsPer15Seconds,
      studioPrice,
      savings: hasOfficialPrice ? item.officialPrice - studioPrice : null,
      savingsRate: hasOfficialPrice ? Math.round((1 - studioPrice / item.officialPrice) * 100) : null,
    };
  });
}

function formatCny(value) {
  return `¥${Number(value).toFixed(2)}`;
}

function ProductLogo() {
  return <img className="landing-logo-image" src="/dreamina-logo-192.png" alt="" />;
}

export default function HomePage({ onStart }) {
  const [pricing, setPricing] = useState(null);
  const [availability, setAvailability] = useState(null);

  useEffect(() => {
    const revealItems = document.querySelectorAll('.landing-reveal');
    if (!('IntersectionObserver' in window)) {
      revealItems.forEach((item) => item.classList.add('is-visible'));
      return undefined;
    }
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('is-visible');
        observer.unobserve(entry.target);
      });
    }, { threshold: 0.14 });
    revealItems.forEach((item) => observer.observe(item));
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    let isMounted = true;
    apiRequest('/models/availability').then((value) => { if (isMounted) setAvailability(value); }).catch(() => {});
    apiRequest('/pricing')
      .then((nextPricing) => {
        if (isMounted) setPricing(nextPricing);
      })
      .catch(() => {
        // Keep the bundled defaults when the public pricing endpoint is unavailable.
      });
    return () => {
      isMounted = false;
    };
  }, []);

  const pricingComparisons = buildPricingComparisons(pricing, availability);
  const maximumSavingsRate = Math.max(
    0,
    ...pricingComparisons.map((item) => item.savingsRate).filter(Number.isFinite),
  );

  return (
    <main className="landing-page" id="top">
      <section className="landing-hero" aria-labelledby="landing-title">
        <img className="landing-hero-image" src={homeAssets.hero} alt="雨夜未来城中的电影画面" />
        <div className="landing-hero-shade" aria-hidden="true" />
        <header className="landing-nav">
          <a className="landing-brand" href="#top" aria-label="Dreamina Studio 首页">
            <ProductLogo />
            <span>Dreamina Studio</span>
          </a>
          <nav className="landing-nav-links" aria-label="官网导航">
            <a href="#product">产品</a>
            <a href="#capabilities">能力</a>
            <a href="#pricing">价格</a>
            <a href="#workflow">流程</a>
          </nav>
          <button className="landing-nav-cta" type="button" onClick={onStart}>
            进入创作台 <ArrowRight size={16} />
          </button>
        </header>

        <div className="landing-hero-content">
          <div className="landing-eyebrow"><Sparkles size={15} /> AI 单片视频创作台</div>
          <h1 id="landing-title"><span>Dreamina</span><span>Studio</span></h1>
          <p className="landing-hero-line">从一张参考图，生成一个完整镜头。</p>
          <p className="landing-hero-copy">
            上传参考图，选择 Seedance 模型与时长，
            <br />
            在一个工作台完成提交、排队、预览与下载。
          </p>
          <div className="landing-hero-actions">
            <button className="landing-primary-button" type="button" onClick={onStart}>
              开始创作 <ArrowRight size={18} />
            </button>
            <a className="landing-text-link" href="#product"><Play size={16} fill="currentColor" /> 查看工作台</a>
          </div>
        </div>

        <div className="landing-hero-track" aria-label="单片视频创作流程">
          <div><span>01</span><strong>添加参考</strong></div>
          <div><span>02</span><strong>描述画面</strong></div>
          <div><span>03</span><strong>提交生成</strong></div>
          <div><span>04</span><strong>预览下载</strong></div>
        </div>
        <a className="landing-scroll-cue" href="#product" aria-label="向下了解产品"><ChevronDown size={18} /></a>
      </section>

      <section className="landing-facts" aria-label="产品能力概览">
        <div><strong>5-15 s</strong><span>单片视频时长</span></div>
        <div><strong>6</strong><span>可用参考图片</span></div>
        <div><strong>1 flow</strong><span>从创意到交付</span></div>
        <p>一次提交，一个清晰可追踪的视频结果。</p>
      </section>

      <section className="landing-product-band" id="product">
        <div className="landing-section-heading landing-reveal">
          <span>产品工作台 / 01</span>
          <h2>创作参数集中处理，<br />生成状态清楚可见。</h2>
          <p>参考图、提示词、模型、画幅和时长都在同一面板；任务提交后持续显示站内与即梦官方排队状态。</p>
        </div>
        <div className="landing-studio landing-reveal" aria-label="Dreamina Studio 单片视频创作界面预览">
          <div className="landing-studio-topbar">
            <div className="landing-studio-project"><ProductLogo /><span><small>当前任务</small><strong>雨夜重逢 / 00:05</strong></span></div>
            <div className="landing-studio-state"><span /> 正在生成</div>
          </div>
          <div className="landing-studio-body">
            <div className="landing-monitor">
              <img src={homeAssets.hero} alt="雨夜重逢视频预览" />
              <div className="landing-monitor-vignette" aria-hidden="true" />
              <span className="landing-monitor-label">SEEDANCE 2.0 MINI</span>
              <div className="landing-monitor-play" aria-hidden="true"><Play size={24} fill="currentColor" /></div>
              <div className="landing-monitor-caption"><span>00:00:05</span><strong>参考图主体穿过雨夜街道</strong></div>
            </div>
            <aside className="landing-agent-panel">
              <div className="landing-agent-head"><span><Zap size={17} /> 任务状态</span><strong>68%</strong></div>
              <div className="landing-agent-progress"><span /></div>
              <div className="landing-agent-task is-done"><span><Check size={14} /></span><div><strong>素材上传</strong><small>参考图已就绪</small></div></div>
              <div className="landing-agent-task is-done"><span><Check size={14} /></span><div><strong>任务提交</strong><small>即梦已接收</small></div></div>
              <div className="landing-agent-task is-active"><span><Zap size={14} /></span><div><strong>视频生成</strong><small>正在查询官方状态</small></div></div>
              <div className="landing-agent-note"><Sparkles size={16} /><p>生成完成后可直接预览与下载；未交付任务自动退款。</p></div>
            </aside>
          </div>
          <div className="landing-reference-strip">
            <div className="landing-reference-meta"><span><Upload size={16} /> 参考素材</span><small>1 张图片 / 角色：女孩</small></div>
            <div className="landing-reference-track">
              <div className="landing-scene-thumb is-current"><img src={homeAssets.reference} alt="女孩参考图" /><span>REF</span></div>
            </div>
          </div>
        </div>
      </section>

      <section className="landing-capability-band" id="capabilities">
        <div className="landing-section-heading landing-section-heading-dark landing-reveal">
          <span>核心能力 / 02</span>
          <h2>生成一个镜头，<br />每一步都应当可靠。</h2>
          <p>从素材绑定、模型参数到官方状态回收，所有信息都围绕当前单片任务组织。</p>
        </div>
        <div className="landing-capability-list">
          {capabilities.map((item, index) => {
            const Icon = item.icon;
            return (
              <article className={`landing-capability landing-reveal ${index % 2 ? 'is-reversed' : ''}`} key={item.number}>
                <figure><img src={item.image} alt={item.imageAlt} loading="lazy" /><figcaption>{item.number} / {item.label}</figcaption></figure>
                <div className="landing-capability-copy">
                  <span className="landing-capability-icon"><Icon size={21} /></span><small>{item.label}</small>
                  <h3>{item.title}</h3><p>{item.text}</p><ul>{item.meta.map((meta) => <li key={meta}>{meta}</li>)}</ul>
                </div>
              </article>
            );
          })}
        </div>
      </section>

      <section className="landing-pricing-band" id="pricing" aria-labelledby="pricing-title">
        <div className="landing-pricing-heading landing-reveal">
          <span>价格优势 / 03</span>
          <div><h2 id="pricing-title">生成前确认积分，<br />每次创作最高省 {maximumSavingsRate}%。</h2><p>已上架 Seedance 模型统一展示每 15 秒积分与本站低至价，提交前即可确认预算。</p></div>
          <div className="landing-pricing-stat"><TrendingDown size={22} /><strong>{maximumSavingsRate}%</strong><small>每次生成最高节省</small></div>
        </div>
        <div className="landing-membership-advantage landing-reveal">
          <div className="landing-membership-icon"><Crown size={27} /></div>
          <div className="landing-membership-copy"><span>全站默认权益</span><h3>高级会员账号池调度，任务状态持续追踪。</h3><p>每个任务自动分配可用账号；高峰期仍受官方队列影响，但站内会持续显示最新状态。</p></div>
          <div className="landing-membership-facts"><div><Crown size={17} /><span><small>生成权限</small><strong>高级会员</strong></span></div><div><Gauge size={17} /><span><small>排队策略</small><strong>账号池</strong></span></div><div><Workflow size={17} /><span><small>任务状态</small><strong>实时追踪</strong></span></div></div>
        </div>
        <div className="landing-price-table-wrap landing-reveal">
          <div className="landing-price-table-head"><div><CircleDollarSign size={20} /><span><strong>每 15 秒价格对比</strong><small>人民币 / 含账号池调度</small></span></div><span className="landing-price-rate">本站积分低至 ¥{premiumCreditRate.toFixed(3)} / 个</span></div>
          <div className="landing-price-table-scroll"><table className="landing-price-table"><thead><tr><th>模型</th><th>消耗积分</th><th>即梦官网参考价</th><th>本站低至</th><th>单次节省</th></tr></thead><tbody>
            {pricingComparisons.map((item) => <tr className={item.featured ? 'is-featured' : ''} key={item.value}><th><span>{item.label}</span>{item.featured ? <em>默认模型</em> : null}</th><td>{item.creditsPer15Seconds}<small>积分 / 15秒</small></td><td>{Number.isFinite(item.officialPrice) ? <del>{formatCny(item.officialPrice)}</del> : <span>以官网为准</span>}<small>/ 15秒</small></td><td><strong>{formatCny(item.studioPrice)}</strong><small>/ 15秒</small></td><td>{Number.isFinite(item.savingsRate) ? <b>省 {formatCny(item.savings)}</b> : <b>新模型</b>}<small>{Number.isFinite(item.savingsRate) ? `${item.savingsRate}% OFF` : '130积分 / 5秒'}</small></td></tr>)}
          </tbody></table></div>
          <div className="landing-price-notes"><p><Check size={14} />本站低至价按当前{premiumPackage.label}折算；实际扣费以提交参数为准。</p><p><Check size={14} />即梦参考价与规则变化时以<a href="https://jimeng.jianying.com/" target="_blank" rel="noreferrer">即梦官网</a>为准。</p></div>
        </div>
        <div className="landing-pricing-cta landing-reveal"><p><strong>参数透明，结果可追踪。</strong><span>从一个 5 秒镜头开始创作。</span></p><button className="landing-primary-button" type="button" onClick={onStart}>进入创作台 <ArrowRight size={18} /></button></div>
      </section>

      <section className="landing-workflow-band" id="workflow">
        <div className="landing-workflow-header landing-reveal"><span>创作路径 / 04</span><h2>四步生成一个镜头。</h2><p>减少配置与状态查询，让注意力回到画面本身。</p></div>
        <div className="landing-workflow-steps landing-reveal">{creationSteps.map((step, index) => <article key={step.title}><span>{String(index + 1).padStart(2, '0')}</span><h3>{step.title}</h3><p>{step.text}</p></article>)}</div>
      </section>

      <footer className="landing-footer">
        <div className="landing-footer-brand"><ProductLogo /><span>Dreamina Studio</span></div>
        <p><Film size={15} /> AI 单片视频创作工作台</p>
        <nav><a href="#product">产品</a><a href="#pricing">价格</a><a href="#workflow">流程</a></nav>
      </footer>
    </main>
  );
}
