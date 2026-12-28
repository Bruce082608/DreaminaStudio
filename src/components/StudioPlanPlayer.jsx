import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronRight, ExternalLink, Images, Maximize2, Minimize2, Pause, Play, StepBack, StepForward, Volume2, VolumeX, X } from 'lucide-react';
import { clipTimeline, timecode } from '../utils/studioPlan';
import { holdDarkSystemBars } from '../utils/nativeBridge';
import RunMedia from './RunMedia';
import ModalLayer from './ModalLayer';
import '../styles/studio-plan-player.css';

function transportTime(value) {
  return timecode(Math.floor(value));
}

export default function StudioPlanPlayer({ title, clips, start, token, onClose, onOpenRun, onDetails, onAssets }) {
  const [active, setActive] = useState(start);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [full, setFull] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [measured, setMeasured] = useState({});
  const video = useRef(null);
  const list = useRef(null);
  const intent = useRef({ play: true, offset: 0 });
  const clip = clips[active];
  const { starts, total } = clipTimeline(clips, measured);
  const position = Math.min(total, starts[active] + elapsed);
  const isLast = active === clips.length - 1;

  useEffect(() => holdDarkSystemBars(), []);
  useEffect(() => {
    const update = () => setFull(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', update);
    return () => document.removeEventListener('fullscreenchange', update);
  }, []);
  useEffect(() => {
    const row = list.current?.children[active];
    row?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [active]);

  function play(node) {
    intent.current.play = true;
    node.play().catch(() => {
      // Mobile autoplay settings can require another tap after loading.
      if (video.current === node && node.paused) {
        intent.current.play = false;
        setPlaying(false);
      }
    });
  }

  function select(index, offset = 0, resume = true) {
    intent.current = { play: resume, offset };
    setElapsed(offset);
    if (index !== active) {
      setPlaying(false);
      setActive(index);
      return;
    }
    const node = video.current;
    if (node?.readyState) {
      node.currentTime = offset;
      if (resume && node.paused) play(node);
    }
  }

  function toggle() {
    const node = video.current;
    if (!node) return;
    if (node.ended && isLast) select(0);
    else if (node.paused) play(node);
    else {
      intent.current.play = false;
      node.pause();
    }
  }

  function loaded({ currentTarget: node }) {
    if (Number.isFinite(node.duration) && node.duration > 0) {
      setMeasured(current => ({ ...current, [clip.id]: node.duration }));
      node.currentTime = Math.min(intent.current.offset, node.duration);
    }
    if (intent.current.play) play(node);
  }

  function seek(value) {
    const index = starts.findLastIndex(start => start <= value);
    select(index, value - starts[index], intent.current.play);
  }

  function fullscreen() {
    const node = video.current;
    if (document.fullscreenElement) document.exitFullscreen();
    else if (node?.parentElement?.requestFullscreen) node.parentElement.requestFullscreen().catch(() => node.webkitEnterFullscreen?.());
    else node?.webkitEnterFullscreen?.();
  }

  return createPortal(
    <ModalLayer className="plan-player" aria-label="方案审片" onDismiss={onClose}>
      <section className="reel">
        <header>
          <span className="reel-dot" /><strong title={title}>{title}</strong>
          <span>{clips.length} 镜{total > 0 && ' · ' + timecode(total)}</span>
          <button type="button" aria-label="关闭预览" onClick={onClose}><X size={19} /></button>
        </header>
        <div className="reel-body">
          <div className="reel-stage">
            <RunMedia key={clip.index} resolveMissing runId={clip.id} src={clip.url} token={token} videoProps={{
              ref: video, 'aria-label': clip.title, muted, preload: 'auto', onLoadedMetadata: loaded, onClick: toggle,
              onError: () => setPlaying(false),
              onPlaying: () => setPlaying(true), onPause: () => setPlaying(false),
              onTimeUpdate: event => {
                if (video.current !== event.currentTarget) return;
                intent.current.offset = event.currentTarget.currentTime;
                setElapsed(intent.current.offset);
              },
              onEnded: () => {
                if (!isLast) select(active + 1);
                else { intent.current.play = false; setPlaying(false); }
              },
            }} />
            {!playing && <button type="button" className="reel-play" aria-label="开始预览" onClick={toggle}>
              <Play size={22} fill="currentColor" />
            </button>}
            <div className="reel-controls">
              <button type="button" aria-label="上一镜" disabled={active === 0} onClick={() => select(active - 1)}><StepBack /></button>
              <button type="button" aria-label={playing ? '暂停' : '播放'} onClick={toggle}>{playing ? <Pause /> : <Play />}</button>
              <button type="button" aria-label="下一镜" disabled={isLast} onClick={() => select(active + 1)}><StepForward /></button>
              <span>{transportTime(position)}</span>
              <input type="range" aria-label="预览位置" min="0" step="0.05" max={total} value={position} disabled={!total}
                aria-valuetext={transportTime(position)} onChange={event => seek(Number(event.target.value))}
                style={{ '--played': (total ? position / total * 100 : 0) + '%' }} />
              <span>{timecode(total)}</span>
              <button type="button" aria-label={muted ? '取消静音' : '静音'} onClick={() => setMuted(!muted)}>
                {muted ? <VolumeX /> : <Volume2 />}
              </button>
              <button type="button" aria-label={full ? '退出全屏' : '全屏查看'} onClick={fullscreen}>
                {full ? <Minimize2 /> : <Maximize2 />}
              </button>
            </div>
          </div>
          <div ref={list} className="reel-list" role="group" aria-label="切换镜头">
            {clips.map((item, index) => <button type="button" key={item.index} aria-current={index === active}
              title={item.title} onClick={() => select(index)}>
              <span className="plan-frame"><RunMedia preview resolveMissing runId={item.id} src={item.url} token={token} /></span>
              <span><strong>{item.title}</strong><small>{timecode(starts[index])}</small></span>
              {active === index && <span className={'reel-meter' + (playing ? ' playing' : '')} aria-hidden="true"><i /><i /><i /><i /></span>}
            </button>)}
          </div>
        </div>
        <footer>
          <button type="button" className="reel-detail" onClick={() => onDetails(clip.index)} disabled={!onDetails} title="查看镜头详情">
            <span>镜头 {String(clip.number).padStart(2, '0')}</span><strong>{clip.title}</strong><ChevronRight size={15} />
          </button>
          {onAssets && <button type="button" onClick={onAssets} aria-label="参考素材"><Images size={15} /><span>素材</span></button>}
          <button type="button" onClick={() => { onClose(); onOpenRun(clip.id); }} aria-label="打开结果">
            <ExternalLink size={15} /><span>打开结果</span>
          </button>
        </footer>
      </section>
    </ModalLayer>,
    document.body,
  );
}
