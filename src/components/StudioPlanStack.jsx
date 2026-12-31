import { useRef } from 'react';
import { ChevronLeft, ChevronRight, Play } from 'lucide-react';
import { ReferenceTile } from './StudioAgentMedia';
import RunMedia from './RunMedia';

function Print({ shot, clip, number, token }) {
  const frame = shot.takes?.findLast(take => take.kind === 'frame' && take.status === 'completed' && take.url);
  const image = shot.mediaType === 'image' && shot.run?.status === 'completed' ? shot.run : null;
  const refs = (shot.references || []).filter(ref => ref.mediaType === 'image');
  const reference = (refs.length === 1 || shot.taskType === 'frames2video') && !refs[0]?.pending && refs[0];

  if (clip) return <RunMedia preview resolveMissing runId={clip.id} src={clip.url} token={token} />;
  if (image || frame) return <RunMedia preview resolveMissing kind="image" runId={(image || frame).id}
    src={image ? image.finalVideoUrl : frame.url} token={token} />;
  if (reference) return <>
    <ReferenceTile inline reference={reference} token={token} />
    <span className="plan-print-label">{shot.taskType === 'frames2video' ? '首帧' : '参考图'}</span>
  </>;
  return <span className="plan-print-note">
    <small>镜头 {number}</small><span>{shot.composition || shot.title || '等待构图'}</span>
  </span>;
}

const padded = value => String(value).padStart(2, '0');
const back = 'translate(-5%, -2%) rotate(-9deg)';
const next = 'translate(4%, 2%) rotate(5deg)';
const front = 'rotate(-2.5deg)';

export default function StudioPlanStack({
  shots, clips, token, selected, onTurn, onSelect, onPreview, disabled, children, menu,
}) {
  const top = useRef(null);
  const gesture = useRef(null);
  const suppressClick = useRef(false);
  const count = shots.length;
  const pos = Math.max(0, shots.findIndex(shot => shot.index === selected));
  const current = shots[pos];
  const layers = count > 2 ? [-1, 1, 0] : count === 2 ? [1, 0] : [0];
  const open = () => onSelect('story', current.index);

  function turn(direction) {
    const card = top.current;
    if (disabled || count < 2 || !card) return;
    // The outgoing print remains mounted behind the new one. Its image is never cloned.
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const from = getComputedStyle(card).transform;
      card.getAnimations().forEach(animation => animation.cancel());
      const side = -direction;
      card.animate([
        { transform: from, zIndex: 4 },
        { transform: 'translate(' + side * 54 + '%, -7%) rotate(' + side * 15 + 'deg)', zIndex: 4, offset: .44 },
        { transform: 'translate(' + side * 53 + '%, -6%) rotate(' + side * 15 + 'deg)', zIndex: 0, offset: .46 },
        { transform: count > 2 && direction === 1 ? back : next, zIndex: 0 },
      ], { duration: 345, easing: 'ease-in-out' });
    }
    card.style.removeProperty('transform');
    onTurn(shots[(pos + direction + count) % count].index);
  }

  function begin(event) {
    if (!event.isPrimary || event.button !== 0) return;
    suppressClick.current = false;
    gesture.current = { x: event.clientX, y: event.clientY, width: event.currentTarget.offsetWidth, id: event.pointerId };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function drag(event) {
    const start = gesture.current;
    if (start?.id !== event.pointerId) return;
    const delta = event.clientX - start.x;
    if (Math.abs(delta) < 5 && !suppressClick.current) return;
    suppressClick.current = true;
    if (count < 2) return;
    const progress = Math.max(-.6, Math.min(.6, delta / start.width));
    event.currentTarget.classList.toggle('is-reversing', progress > 0);
    top.current.style.transform = 'translateX(' + progress * 100 + '%) rotate(' + (progress * 21 - 2.5) + 'deg)';
  }

  function release(event) {
    const start = gesture.current;
    if (start?.id !== event.pointerId) return;
    gesture.current = null;
    event.currentTarget.classList.remove('is-reversing');
    const delta = event.clientX - start.x;
    if (event.type === 'pointerup' && Math.abs(delta) >= Math.min(35, start.width * .16)) {
      suppressClick.current = true;
      turn(delta < 0 ? 1 : -1);
    } else {
      top.current.style.removeProperty('transform');
      // Some touch browsers suppress the synthetic click just after a swipe.
      if (event.type === 'pointerup' && event.pointerType === 'touch' && !suppressClick.current
          && Math.hypot(delta, event.clientY - start.y) < 8) {
        suppressClick.current = true;
        open();
      }
    }
  }

  function keys(event) {
    if (count < 2 || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    turn(event.key === 'ArrowRight' ? 1 : -1);
  }

  return <div className="plan-stack">
    {current && <button className="plan-deck" type="button" aria-label={'查看当前镜头 · ' + current.title}
      title={count > 1 ? '左右拖动翻看，点击查看详情' : '查看详情'} disabled={disabled}
      onPointerDown={begin} onPointerMove={drag} onPointerUp={release} onPointerCancel={release}
      onLostPointerCapture={release} onKeyDown={keys}
      onClick={event => { if (!suppressClick.current || event.detail === 0) open(); }}>
      {layers.map(offset => {
        const index = (pos + offset + count) % count;
        const shot = shots[index];
        const pose = count === 1 ? 'rotate(0deg)' : offset < 0 ? back : offset > 0 ? next : front;
        return <span key={shot.index} ref={offset === 0 ? top : null} aria-hidden="true"
          className="plan-print" style={{ '--pose': pose }}>
          <span className="plan-print-art">
            <Print shot={shot} clip={clips.find(clip => clip.index === shot.index)} number={padded(index + 1)} token={token} />
          </span>
        </span>;
      })}
    </button>}
    <div className="plan-copy">
      {children}
      {current && <div className="plan-turn" onKeyDown={keys}>
        {count > 1 && <>
          <button type="button" className="plan-turn-arrow" aria-label="上一镜" disabled={disabled} onClick={() => turn(-1)}><ChevronLeft size={16} /></button>
          <button type="button" className="plan-turn-arrow" aria-label="下一镜" disabled={disabled} onClick={() => turn(1)}><ChevronRight size={16} /></button>
        </>}
        <button type="button" className="plan-turn-title" onClick={open} disabled={disabled} title={current.title}>
          <span aria-live="polite">{padded(pos + 1)} / {padded(count)}</span>
          <strong>{current.title || '镜头 ' + (pos + 1)}</strong>
        </button>
        {clips.length > 0 && <button type="button" className="plan-play-all" aria-label="预览已完成镜头"
          onClick={() => onPreview(Math.max(0, clips.findIndex(clip => clip.index === current.index)))}>
          <Play fill="currentColor" size={12} /><span>预览</span>
        </button>}
      </div>}
    </div>
    {menu}
  </div>;
}
