import { useEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUpRight, Pause, Play, Volume2, VolumeX, X } from 'lucide-react';
import whaleFilm from '../../assets/sky-whale.mp4';
import usePosterMusic from './usePosterMusic';
import { SAMPLE_VIDEOS } from '../../config/sampleVideos';
import whale from '../../assets/sky-whale-poster.webp';
import rain from '../../assets/neon-rain.webp';
import forest from '../../assets/jade-forest.webp';

const scenes = [
  { title: '鲸落云海', image: whale, alt: '夕阳照亮凌空的巨鲸，红衣旅人伫立海面' },
  { title: '霓虹夜雨', image: rain, alt: '雨夜街头，霓虹灯映照着红衣女子的侧脸' },
  { title: '森之灵', image: forest, alt: '一头白鹿驻足在晨光穿透的林间浅溪中' },
];

function SamplePlayer({ onOpenChange }) {
  const dialog = useRef(null);
  const [sample, setSample] = useState(null);
  return (
    <>
      <button type="button" className="cinema-play" onClick={() => {
        setSample(SAMPLE_VIDEOS[0]);
        onOpenChange(true);
        dialog.current.showModal();
      }}>
        <Play size={16} fill="currentColor" aria-hidden="true" />观看样片
      </button>
      <dialog className="cinema-player" ref={dialog} aria-label="创作样片" onClose={() => { setSample(null); onOpenChange(false); }}
        onClick={event => { if (event.target === dialog.current) dialog.current.close(); }}>
        <div>
          <header>
            <strong>创作样片</strong>
            <button type="button" aria-label="关闭样片" onClick={() => dialog.current.close()}><X size={22} /></button>
          </header>
          {sample && <video key={sample.id} aria-label={sample.title} src={sample.src} poster={sample.poster} autoPlay muted controls playsInline loop />}
          <div className="cinema-samples">
            {SAMPLE_VIDEOS.map(item => (
              <button type="button" key={item.id} aria-pressed={sample === item} onClick={() => setSample(item)}>{item.title}</button>
            ))}
          </div>
          <p>{sample?.prompt}</p>
        </div>
      </dialog>
    </>
  );
}

function usePosterVideo(enabled, reducedMotion) {
  const videoRef = useRef(null);
  const [failed, setFailed] = useState(false);
  const [manualPlay, setManualPlay] = useState(null);
  const wantsPlay = manualPlay ?? !(reducedMotion || navigator.connection?.saveData);
  const music = usePosterMusic();
  const { startMusic, pauseMusic } = music;

  useEffect(() => {
    const video = videoRef.current;
    if (!video || !enabled || !wantsPlay || failed) return;
    // 240 frames over 12 seconds. The soundtrack has its own clock.
    video.defaultPlaybackRate = 5 / 6;
    video.playbackRate = video.defaultPlaybackRate;
    let visible = false;
    let disposed = false;
    async function sync() {
      if (disposed) return;
      if (!visible || document.hidden) {
        video.pause();
        pauseMusic();
        return;
      }
      try {
        await video.play();
        if (!disposed && !video.paused) startMusic();
      } catch (error) {
        if (disposed || error.name === 'AbortError') return;
        setManualPlay(false);
      }
    }
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.intersectionRatio >= .25;
      sync();
    }, { threshold: .25 });
    observer.observe(video);
    document.addEventListener('visibilitychange', sync);
    return () => {
      disposed = true;
      observer.disconnect();
      document.removeEventListener('visibilitychange', sync);
      video.pause();
      pauseMusic();
    };
  }, [enabled, wantsPlay, failed, startMusic, pauseMusic]);

  function toggleSound() {
    if (music.muted && !wantsPlay) setManualPlay(true);
    music.toggleSound();
  }

  return { videoRef, muted: music.muted, toggleSound, failed, setFailed, wantsPlay, setManualPlay };
}

export default function CinemaHero({ onStart, onExplore, reducedMotion, downloadOpen }) {
  const [active, setActive] = useState(0);
  const [sampleOpen, setSampleOpen] = useState(false);
  const { videoRef, muted, toggleSound, failed, setFailed, wantsPlay, setManualPlay } =
    usePosterVideo(active === 0 && !sampleOpen && !downloadOpen, reducedMotion);
  const soundLabel = muted ? '开启声音' : '静音';
  function step(delta) {
    setActive(index => (index + delta + scenes.length) % scenes.length);
  }

  return (
    <section id="studio-home" className="cinema-hero" aria-label="Dreamina Studio 创作画廊">
      <div className="cinema-art">
        {scenes.map((scene, index) => index === 0 && !failed ? (
          <video key={scene.image} ref={videoRef} src={whaleFilm} poster={whale} preload="none"
            muted loop playsInline aria-hidden={active !== 0} aria-label={scene.alt} onError={() => setFailed(true)} />
        ) : (
          <img key={scene.image} src={scene.image} alt={scene.alt} aria-hidden={index !== active} fetchPriority="low" />
        ))}
      </div>
      <div className="cinema-copy">
        <div className="cinema-kicker">AI 视听创作工作台</div>
        <h1>把想象，<br />拍成电影<span>。</span></h1>
        <p>用文字生成图像与视频，让 AI 导演编排分镜。<br />从灵感到成片，在一个工作台完成。</p>
        <div className="cinema-actions">
          <button className="cinema-start" type="button" onClick={onStart}>开始创作 <ArrowUpRight size={21} aria-hidden="true" /></button>
          <SamplePlayer onOpenChange={setSampleOpen} />
        </div>
      </div>
      <div className="cinema-rail" role="group" aria-label="切换主视觉" onKeyDown={event => {
        if (event.key === 'ArrowLeft') step(-1);
        if (event.key === 'ArrowRight') step(1);
      }}>
        <div className="cinema-controls">
          <button type="button" aria-label="上一幅" onClick={() => step(-1)}><ArrowLeft size={19} /></button>
          <button type="button" aria-label="下一幅" onClick={() => step(1)}><ArrowRight size={19} /></button>
          <div className="cinema-index" aria-hidden="true">
            {String(active + 1).padStart(2, '0')}
            <span><i style={{ width: `${100 * (active + 1) / scenes.length}%` }} /></span>
            <small>{String(scenes.length).padStart(2, '0')}</small>
          </div>
          {active === 0 && !failed && (
            <div className="cinema-media">
              <button type="button" aria-label={wantsPlay ? '暂停海报' : '播放海报'} onClick={() => setManualPlay(!wantsPlay)}>
                {wantsPlay ? <Pause size={16} fill="currentColor" /> : <Play size={16} fill="currentColor" />}
              </button>
              <button type="button" aria-label={soundLabel} title={soundLabel} onClick={toggleSound}>
                {muted ? <VolumeX size={19} /> : <Volume2 size={19} />}
                <span>{soundLabel}</span>
              </button>
            </div>
          )}
        </div>
        <button className="cinema-explore" type="button" onClick={onExplore} aria-label="向下探索创作演示"><ArrowDown size={19} /></button>
        <div className="cinema-frames">
          <span aria-live="polite">{scenes[active].title}</span>
          {scenes.map((scene, index) => (
            <button key={scene.image} type="button" aria-label={scene.title} aria-pressed={active === index} onClick={() => setActive(index)}>
              <img src={scene.image} alt="" fetchPriority="low" />
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
