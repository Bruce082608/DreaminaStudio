import { useEffect } from 'react';
import {
  ArrowRight,
  Bot,
  Check,
  ChevronDown,
  CircleDollarSign,
  Clapperboard,
  Crown,
  Film,
  Gauge,
  Link2,
  Play,
  Sparkles,
  TrendingDown,
  Workflow,
  Zap,
} from 'lucide-react';
import { jimengModelOptions } from '../config/creation';
import '../styles/homepage.css';

const homeAssets = {
  hero: new URL('../assets/home-hero.webp', import.meta.url).href,
  fragments: new URL('../assets/home-fragments.webp', import.meta.url).href,
  continuity: new URL('../assets/home-continuity.webp', import.meta.url).href,
  orchestration: new URL('../assets/home-orchestration.webp', import.meta.url).href,
};

const capabilities = [
  {
    icon: Workflow,
    number: '01',
    label: '叙事编排',
    title: '把 40 个片段，写进同一条叙事。',
    text: '从一句创意扩写出完整结构，再按生成边界拆成连续分镜。每个镜头知道自己从哪里来，也知道下一幕要去哪里。',
    meta: ['结构扩写', '节奏控制', '连续分镜'],
    image: homeAssets.fragments,
    imageAlt: '由大量连续镜头组成的长视频时间线',
  },
  {
    icon: Link2,
    number: '02',
    label: '上下文连续',
    title: '角色、场景与情绪，跨镜头保持一致。',
    text: '系统持续维护人物设定、视觉风格、光线与镜头语言，把关键上下文交给下一段生成，减少每次重新开始造成的断裂。',
    meta: ['角色锚点', '视觉延续', '语境传递'],
    image: homeAssets.continuity,
    imageAlt: '同一角色在多个连续电影镜头中的视觉状态',
  },
  {
    icon: Bot,
    number: '03',
    label: 'Agent 调度',
    title: '让 Agent 接管执行，而不是替你做审美判断。',
    text: '生成、排队、状态追踪与失败重试在后台持续运行。你只需要判断故事是否成立、画面是否准确，以及作品何时可以交付。',
    meta: ['自动排队', '失败重试', '统一交付'],
    image: homeAssets.orchestration,
    imageAlt: 'Agent 自动调度视频生成任务的工作台',
  },
];

const creationSteps = [
  { title: '写下创意', text: '描述人物、主题、情绪与目标时长。' },
  { title: '生成分镜', text: '把想法扩展成可编辑的连续镜头。' },
  { title: '确认执行', text: '选择模型与画幅，确认后进入队列。' },
  { title: '收取成片', text: '追踪每段进度，汇总并交付完整作品。' },
];

const premiumPackage = { label: '尊享包', credits: 3000, priceCny: 218 };
const premiumCreditRate = premiumPackage.priceCny / premiumPackage.credits;
const pricingComparisons = [
  { value: 'seedance2.0', officialPrice: 4.5 },
  { value: 'seedance2.0fast', officialPrice: 3, featured: true },
  { value: 'seedance2.0_vip', officialPrice: 21 },
  { value: 'seedance2.0fast_vip', officialPrice: 13.5 },
  { value: 'seedance2.0mini', officialPrice: 9 },
].map((item) => {
  const model = jimengModelOptions.find((option) => option.value === item.value);
  const creditsPer15Seconds = model.pricePer5 * 3;
  const studioPrice = creditsPer15Seconds * premiumCreditRate;

  return {
    ...item,
    label: model.label,
    creditsPer15Seconds,
    studioPrice,
    savings: item.officialPrice - studioPrice,
    savingsRate: Math.round((1 - studioPrice / item.officialPrice) * 100),
  };
});
const maximumSavingsRate = Math.max(...pricingComparisons.map((item) => item.savingsRate));

function formatCny(value) {
  return `¥${Number(value).toFixed(2)}`;
}

const partnerRoles = [
  ['前端 / 全栈', '把创作台从可用原型推进到成熟产品'],
  ['AI 工程', '完善分镜、提示词、任务调度与合成 Agent'],
  ['增长 / 商业', '找到愿意为长视频工作流付费的真实用户'],
];

function ProductLogo() {
  return <img className="landing-logo-image" src="/dreamina-logo-192.png" alt="" />;
}

export default function HomePage({ onStart }) {
  useEffect(() => {
    const revealItems = document.querySelectorAll('.landing-reveal');

    if (!('IntersectionObserver' in window)) {
      revealItems.forEach((item) => item.classList.add('is-visible'));
      return undefined;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          entry.target.classList.add('is-visible');
          observer.unobserve(entry.target);
        });
      },
      { threshold: 0.14 },
    );

    revealItems.forEach((item) => observer.observe(item));
    return () => observer.disconnect();
  }, []);

  return (
    <main className="landing-page" id="top">
      <section className="landing-hero" aria-labelledby="landing-title">
        <img
          className="landing-hero-image"
          src={homeAssets.hero}
          alt="雨夜未来城中，女孩向机器人伸出手的电影画面"
        />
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
            <a href="#about">关于</a>
          </nav>
          <button className="landing-nav-cta" type="button" onClick={onStart}>
            进入创作台
            <ArrowRight size={16} />
          </button>
        </header>

        <div className="landing-hero-content">
          <div className="landing-eyebrow">
            <Sparkles size={15} />
            AI 长视频创作中枢
          </div>
          <h1 id="landing-title">
            <span>Dreamina</span>
            <span>Studio</span>
          </h1>
          <p className="landing-hero-line">让一个想法，长成一部完整视频。</p>
          <p className="landing-hero-copy">
            从创意扩写、连续分镜到生成调度与成片交付，
            <br />
            把原本割裂的 15 秒片段，编排进同一条叙事。
          </p>
          <div className="landing-hero-actions">
            <button className="landing-primary-button" type="button" onClick={onStart}>
              开始创作
              <ArrowRight size={18} />
            </button>
            <a className="landing-text-link" href="#product">
              <Play size={16} fill="currentColor" />
              查看工作流
            </a>
          </div>
        </div>

        <div className="landing-hero-track" aria-label="长视频创作进度示意">
          <div>
            <span>01</span>
            <strong>创意解析</strong>
          </div>
          <div>
            <span>02</span>
            <strong>连续分镜</strong>
          </div>
          <div>
            <span>03</span>
            <strong>生成调度</strong>
          </div>
          <div>
            <span>04</span>
            <strong>成片交付</strong>
          </div>
        </div>

        <a className="landing-scroll-cue" href="#product" aria-label="向下了解产品">
          <ChevronDown size={18} />
        </a>
      </section>

      <section className="landing-facts" aria-label="产品能力概览">
        <div>
          <strong>10 min</strong>
          <span>目标长片时长</span>
        </div>
        <div>
          <strong>40+</strong>
          <span>连续镜头编排</span>
        </div>
        <div>
          <strong>1 flow</strong>
          <span>从灵感到交付</span>
        </div>
        <p>不是更多片段，而是一部完整作品。</p>
      </section>

      <section className="landing-product-band" id="product">
        <div className="landing-section-heading landing-reveal">
          <span>产品工作台 / 01</span>
          <h2>把复杂留给系统，<br />把判断留给创作者。</h2>
          <p>
            一个页面完成创意输入、分镜确认、生成排队与结果追踪。
            每个镜头都在时间线上，每次失败都有明确状态。
          </p>
        </div>

        <div className="landing-studio landing-reveal" aria-label="Dreamina Studio 创作工作台预览">
          <div className="landing-studio-topbar">
            <div className="landing-studio-project">
              <ProductLogo />
              <span>
                <small>当前项目</small>
                <strong>雨夜重逢 / 03:20</strong>
              </span>
            </div>
            <div className="landing-studio-state">
              <span />
              自动生成中
            </div>
          </div>

          <div className="landing-studio-body">
            <div className="landing-monitor">
              <img src={homeAssets.hero} alt="雨夜重逢项目的当前视频镜头" />
              <div className="landing-monitor-vignette" aria-hidden="true" />
              <span className="landing-monitor-label">SCENE 24 / 40</span>
              <div className="landing-monitor-play" aria-hidden="true">
                <Play size={24} fill="currentColor" />
              </div>
              <div className="landing-monitor-caption">
                <span>00:02:45:08</span>
                <strong>女孩第一次发现失落的机器人</strong>
              </div>
            </div>

            <aside className="landing-agent-panel">
              <div className="landing-agent-head">
                <span><Bot size={17} /> Agent 状态</span>
                <strong>68%</strong>
              </div>
              <div className="landing-agent-progress"><span /></div>
              <div className="landing-agent-task is-done">
                <span><Check size={14} /></span>
                <div><strong>剧本结构</strong><small>12 个叙事节点已确认</small></div>
              </div>
              <div className="landing-agent-task is-active">
                <span><Zap size={14} /></span>
                <div><strong>镜头生成</strong><small>第 24 段正在执行</small></div>
              </div>
              <div className="landing-agent-task">
                <span>3</span>
                <div><strong>成片合成</strong><small>等待全部片段完成</small></div>
              </div>
              <div className="landing-agent-note">
                <Sparkles size={16} />
                <p>角色、雨夜色调与镜头方向已锁定至后续分镜。</p>
              </div>
            </aside>
          </div>

          <div className="landing-storyboard">
            <div className="landing-storyboard-meta">
              <span><Clapperboard size={16} /> 分镜时间线</span>
              <small>40 个镜头 / 预计 03:20</small>
            </div>
            <div className="landing-storyboard-track">
              {[homeAssets.fragments, homeAssets.continuity, homeAssets.hero, homeAssets.orchestration].map((image, index) => (
                <div className={`landing-scene-thumb ${index === 2 ? 'is-current' : ''}`} key={image}>
                  <img src={image} alt="" />
                  <span>{String(index * 8 + 1).padStart(2, '0')}</span>
                </div>
              ))}
              <div className="landing-scene-more">+36</div>
            </div>
          </div>
        </div>
      </section>

      <section className="landing-capability-band" id="capabilities">
        <div className="landing-section-heading landing-section-heading-dark landing-reveal">
          <span>核心能力 / 02</span>
          <h2>长视频的难点，<br />从来不只是生成。</h2>
          <p>真正决定作品是否成立的，是结构、连续性，以及几十次生成任务背后的执行秩序。</p>
        </div>

        <div className="landing-capability-list">
          {capabilities.map((item, index) => {
            const Icon = item.icon;
            return (
              <article className={`landing-capability landing-reveal ${index % 2 ? 'is-reversed' : ''}`} key={item.number}>
                <figure>
                  <img src={item.image} alt={item.imageAlt} loading="lazy" />
                  <figcaption>{item.number} / {item.label}</figcaption>
                </figure>
                <div className="landing-capability-copy">
                  <span className="landing-capability-icon"><Icon size={21} /></span>
                  <small>{item.label}</small>
                  <h3>{item.title}</h3>
                  <p>{item.text}</p>
                  <ul>
                    {item.meta.map((meta) => <li key={meta}>{meta}</li>)}
                  </ul>
                </div>
              </article>
            );
          })}
        </div>
      </section>

      <section className="landing-pricing-band" id="pricing" aria-labelledby="pricing-title">
        <div className="landing-pricing-heading landing-reveal">
          <span>价格优势 / 03</span>
          <div>
            <h2 id="pricing-title">同样的生成积分，<br />长期创作最高省 {maximumSavingsRate}%。</h2>
            <p>
              五款 Seedance 模型统一按每 15 秒比较。本站低至价按 {premiumPackage.label}{' '}
              {premiumPackage.credits} 积分 / {premiumPackage.priceCny} 元折算，价格透明，生成前即可确认积分预算。
            </p>
          </div>
          <div className="landing-pricing-stat" aria-label="本站最高节省比例">
            <TrendingDown size={22} />
            <strong>{maximumSavingsRate}%</strong>
            <small>每次生成最高节省</small>
          </div>
        </div>

        <div className="landing-membership-advantage landing-reveal">
          <div className="landing-membership-icon"><Crown size={27} /></div>
          <div className="landing-membership-copy">
            <span>全站默认权益</span>
            <h3>默认使用高级会员权限，排队等待大幅缩短。</h3>
            <p>
              每个任务自动进入高级会员账号池调度，无需用户另购会员。
              高峰期仍会受实时任务量影响，但相比普通权限拥有更优的生成通道与调度效率。
            </p>
          </div>
          <div className="landing-membership-facts" aria-label="高级会员调度优势">
            <div><Crown size={17} /><span><small>生成权限</small><strong>高级会员</strong></span></div>
            <div><Gauge size={17} /><span><small>排队策略</small><strong>优先账号池</strong></span></div>
            <div><Workflow size={17} /><span><small>任务状态</small><strong>实时可追踪</strong></span></div>
          </div>
        </div>

        <div className="landing-price-table-wrap landing-reveal">
          <div className="landing-price-table-head">
            <div>
              <CircleDollarSign size={20} />
              <span><strong>每 15 秒价格对比</strong><small>人民币 / 含高级会员账号池调度</small></span>
            </div>
            <span className="landing-price-rate">本站积分低至 ¥{premiumCreditRate.toFixed(3)} / 个</span>
          </div>
          <div className="landing-price-table-scroll">
            <table className="landing-price-table">
              <thead>
                <tr>
                  <th scope="col">模型</th>
                  <th scope="col">消耗积分</th>
                  <th scope="col">即梦官网参考价</th>
                  <th scope="col">本站低至</th>
                  <th scope="col">单次节省</th>
                </tr>
              </thead>
              <tbody>
                {pricingComparisons.map((item) => (
                  <tr className={item.featured ? 'is-featured' : ''} key={item.value}>
                    <th scope="row">
                      <span>{item.label}</span>
                      {item.featured ? <em>默认模型</em> : null}
                    </th>
                    <td>{item.creditsPer15Seconds}<small>积分 / 15秒</small></td>
                    <td><del>{formatCny(item.officialPrice)}</del><small>/ 15秒</small></td>
                    <td><strong>{formatCny(item.studioPrice)}</strong><small>/ 15秒</small></td>
                    <td><b>省 {formatCny(item.savings)}</b><small>{item.savingsRate}% OFF</small></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="landing-price-notes">
            <p>
              <Check size={14} />本站低至价按当前{premiumPackage.label} {premiumPackage.credits} 积分 / {premiumPackage.priceCny} 元折算；其他充值套餐的积分单价不同。
            </p>
            <p>
              <Check size={14} />即梦参考价依据所示口径按 0.1 元 / 积分换算，平台规则变化时以
              <a href="https://jimeng.jianying.com/" target="_blank" rel="noreferrer">即梦官网</a>最新页面为准。
            </p>
          </div>
        </div>

        <div className="landing-pricing-cta landing-reveal">
          <p><strong>价格更低，通道更快。</strong><span>从一个 15 秒镜头开始，也能继续编排成长片。</span></p>
          <button className="landing-primary-button" type="button" onClick={onStart}>
            进入创作台
            <ArrowRight size={18} />
          </button>
        </div>
      </section>

      <section className="landing-workflow-band" id="workflow">
        <div className="landing-workflow-header landing-reveal">
          <span>创作路径 / 04</span>
          <h2>四步走完一条片。</h2>
          <p>工作流足够简单，创作者才有余力把注意力放回故事与画面。</p>
        </div>

        <div className="landing-workflow-steps landing-reveal">
          {creationSteps.map((step, index) => (
            <article key={step.title}>
              <span>{String(index + 1).padStart(2, '0')}</span>
              <h3>{step.title}</h3>
              <p>{step.text}</p>
            </article>
          ))}
        </div>

        <div className="landing-responsibility landing-reveal">
          <div>
            <span>你负责</span>
            <h3>想法、选择与最后的判断。</h3>
          </div>
          <div>
            <span>系统负责</span>
            <h3>结构、执行与可靠的交付。</h3>
          </div>
        </div>
      </section>

      <section className="landing-about-band" id="about">
        <div className="landing-about-main landing-reveal">
          <span>为什么是现在 / 05</span>
          <h2>我们不是在做另一个视频模型。</h2>
          <p>
            生成能力已经足够强。真正缺失的，是从 15 秒片段到 10 分钟作品之间的编排层、上下文层和生产管理层。
          </p>
        </div>
        <div className="landing-beliefs landing-reveal">
          <div><span>01</span><p>人负责判断</p></div>
          <div><span>02</span><p>Agent 负责执行</p></div>
          <div><span>03</span><p>系统负责交付</p></div>
        </div>
      </section>

      <section className="landing-partner-band" id="partners">
        <div className="landing-partner-copy landing-reveal">
          <span>加入 Dreamina Studio</span>
          <h2>寻找 2-3 位合伙人，<br />一起把原型做成产品。</h2>
          <p>定位、官网和创作工作台已经成形。下一步，是把真实工作流推到真实用户面前。</p>
          <button className="landing-partner-button" type="button" onClick={onStart}>
            先体验创作台
            <ArrowRight size={18} />
          </button>
        </div>
        <div className="landing-role-list landing-reveal">
          {partnerRoles.map(([role, detail], index) => (
            <div key={role}>
              <span>{String(index + 1).padStart(2, '0')}</span>
              <strong>{role}</strong>
              <p>{detail}</p>
            </div>
          ))}
        </div>
      </section>

      <footer className="landing-footer">
        <div className="landing-footer-brand">
          <ProductLogo />
          <span>Dreamina Studio</span>
        </div>
        <p><Film size={15} /> 面向 AI 长视频的一体化创作工作流</p>
        <nav aria-label="页脚导航">
          <a href="#product">产品</a>
          <a href="#pricing">价格</a>
          <a href="#workflow">流程</a>
          <a href="#partners">加入我们</a>
        </nav>
      </footer>
    </main>
  );
}
