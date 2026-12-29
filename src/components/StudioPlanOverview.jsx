import { useEffect, useId, useRef, useState } from 'react';
import {
  ChevronDown, ChevronLeft, ChevronRight, CircleCheck, Ellipsis,
  Images, ListVideo, Loader2, Play, SlidersHorizontal,
} from 'lucide-react';
import { planClips, timecode } from '../utils/studioPlan';
import RunMedia from './RunMedia';
import StudioPlanPlayer from './StudioPlanPlayer';
import StudioPlanStack from './StudioPlanStack';

const sectionIcons = { story: ListVideo, assets: Images, info: SlidersHorizontal };

function PlanMenu({ sections, onSelect, disabled }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const trigger = useRef(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const outside = event => {
      if (!box.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('focusin', outside);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('focusin', outside);
    };
  }, [open]);

  return <div className="plan-more" ref={box} onKeyDown={event => {
    if (event.key === 'Escape' && open) {
      event.stopPropagation();
      setOpen(false);
      trigger.current.focus();
    }
  }}>
    <button type="button" ref={trigger} aria-expanded={open} aria-controls={open ? id : undefined}
      aria-label="更多方案选项" disabled={disabled} onClick={() => setOpen(!open)}><Ellipsis size={18} /></button>
    {open && <div className="plan-more-list" role="group" aria-label="方案选项" id={id}>
      {sections.map(({ key, label }) => {
        const Icon = sectionIcons[key];
        return <button type="button" key={key} onClick={() => {
          setOpen(false);
          onSelect(key, undefined, true);
        }}><Icon size={15} />{key === 'info' ? '制作参数与费用' : label}</button>;
      })}
    </div>}
  </div>;
}

function PlanStrip({ clips, token, onPreview, onSelect, disabled }) {
  const track = useRef(null);
  const many = clips.length > 4;
  function move(direction) {
    const node = track.current;
    node.scrollBy({ left: direction * node.clientWidth, behavior: 'smooth' });
  }
  return <div className={'plan-strip' + (many ? ' is-long' : '')}>
    {many && <button type="button" className="plan-slide" aria-label="向前浏览分镜" onClick={() => move(-1)}><ChevronLeft /></button>}
    <div className="plan-frames" ref={track} style={{ '--shot-count': clips.length }}>
      {clips.map((clip, pos) => <div className="plan-cell" key={clip.index}>
        <button type="button" className="plan-frame" onClick={() => onPreview(pos)} aria-label={'预览第 ' + clip.number + ' 镜 · ' + clip.title}>
          <RunMedia preview resolveMissing runId={clip.id} src={clip.url} token={token} />
          {clip.duration > 0 && <small>{clip.duration}s</small>}
          <span className="plan-hover-play"><Play fill="currentColor" size={18} /></span>
        </button>
        <button type="button" className="plan-caption" disabled={disabled} aria-label={'查看分镜 · ' + clip.title} title={clip.title}
          onClick={() => onSelect('story', clip.index)}>
          <span>{String(clip.number).padStart(2, '0')}</span>
          <strong>{clip.title}</strong>
        </button>
      </div>)}
    </div>
    {many && <button type="button" className="plan-slide" aria-label="向后浏览分镜" onClick={() => move(1)}><ChevronRight /></button>}
  </div>;
}

export default function StudioPlanOverview({
  name, pitch, view, token, status, sections, shots, hasVideo, duration, section, onSelect, disabled, onOpenRun,
  settingsOpen, onSettings, selected, onTurn,
}) {
  const [preview, setPreview] = useState(null);
  const clips = planClips(shots);
  const done = view.status === 'completed' || view.awaitingDelivery;
  const strip = done && clips.length > 0 && clips.length === shots.length;
  const assets = sections.find(item => item.key === 'assets');
  const count = shots.length + (hasVideo ? ' 个分镜' : ' 幅画面');
  function showDetails(key, index) {
    setPreview(null);
    onSelect(key, index, true);
  }
  // Keep the current playlist stable if another shot finishes while reviewing.
  const play = start => setPreview({ clips, start });
  const menu = <PlanMenu sections={sections} onSelect={onSelect} disabled={disabled} />;
  return (
    <div className={'plan-overview' + (strip ? ' has-strip' : '')}>
      {strip ? <>
        <div className="plan-strip-head">
          <h3 title={view.title}>{name}</h3>
          <button type="button" className="plan-length" disabled={disabled} aria-expanded={section === 'story'}
            onClick={() => onSelect('story')} aria-label={(section === 'story' ? '收起' : '展开') + count}>
            {shots.length} 镜{duration > 0 && ' · ' + timecode(duration)}
          </button>
          <button type="button" className="plan-play-all" onClick={() => play(0)}>
            <Play fill="currentColor" size={12} />{clips.length > 1 ? '连播' : '预览'}
          </button>
          {menu}
        </div>
        <PlanStrip clips={clips} token={token} onPreview={play} onSelect={onSelect} disabled={disabled} />
      </> : <StudioPlanStack shots={shots} clips={clips} token={token} selected={selected} onTurn={onTurn}
          onSelect={onSelect} onPreview={play} disabled={disabled} menu={menu}>
          <div className="plan-title">
            <h3 title={view.title}>{name}</h3>
            <span className={'plan-state ' + status.tone}>
              {status.tone === 'done' ? <CircleCheck size={13} /> : status.tone === 'running'
                ? <Loader2 className="spin" size={13} /> : <span aria-hidden="true" />}
              {status.label}
            </span>
          </div>
          {pitch && <p>{pitch}</p>}
          <div className="plan-quick">
            {shots.length > 0 && <button type="button" aria-expanded={section === 'story'} onClick={() => onSelect('story')}
              disabled={disabled}>{count}<ChevronDown size={13} /></button>}
            {hasVideo && duration > 0 && <span>{duration % 60 ? duration + ' 秒' : duration / 60 + ' 分钟'}</span>}
            {assets && <button type="button" aria-expanded={section === 'assets'} onClick={() => onSelect('assets')}
              disabled={disabled}>{assets.count}{assets.imagesOnly ? ' 张参考图' : ' 份素材'}</button>}
            {onSettings && <button type="button" aria-expanded={settingsOpen} onClick={onSettings}
              title={view.autoFollow ? '自动重试已开启' : '自动重试已关闭'} disabled={disabled}>
              <SlidersHorizontal size={13} />生成设置
            </button>}
          </div>
      </StudioPlanStack>}
      {preview && <StudioPlanPlayer {...preview} title={name} token={token} onOpenRun={onOpenRun}
        onClose={() => setPreview(null)} onDetails={disabled ? null : index => showDetails('story', index)}
        onAssets={!disabled && assets ? () => showDetails('assets') : null} />}
    </div>
  );
}
