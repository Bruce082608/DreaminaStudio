import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import '../../styles/workspace-pet.css';

const PET_WIDTH = 60;
const PET_HEIGHT = 44;
const DRAG_THRESHOLD = 5;
const DOUBLE_TAP_INTERVAL = 300;
const REPLY_COOLDOWN_MS = 900;
const MOVE_KEYS = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
const REPLIES = { meow: '喵～', groom: '呼噜～' };

function withinViewport(x, y) {
  const bottomReserve = window.innerWidth <= 720 ? 64 : 0;
  return {
    x: Math.max(0, Math.min(x, document.documentElement.clientWidth - PET_WIDTH)),
    y: Math.max(0, Math.min(y, window.innerHeight - PET_HEIGHT - bottomReserve)),
  };
}

export default function WorkspacePet({ awake, userId }) {
  const messageId = useId();
  const buttonRef = useRef(null);
  const gesture = useRef(null);
  const ignorePointerClick = useRef(false);
  const restoreFocus = useRef(false);
  const nextReply = useRef('meow');
  const nextReplyAt = useRef(0);
  const lastTouchTap = useRef(null);
  const [position, setPosition] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [message, setMessage] = useState('');
  const [action, setAction] = useState({ kind: '', count: 0 });
  const floating = position !== null;
  const wakeKey = `dreamina_workspace_pet_seen:${userId}`;
  const [showStretch] = useState(() => {
    try {
      return localStorage.getItem(wakeKey) !== '1';
    } catch {
      return true;
    }
  });

  useEffect(() => {
    if (!awake || !showStretch) return;
    try {
      localStorage.setItem(wakeKey, '1');
    } catch {
      // The billing response still determines the pet's pose.
    }
  }, [awake, showStretch, wakeKey]);

  useEffect(() => () => gesture.current?.controller.abort(), []);

  useEffect(() => {
    if (!floating) return undefined;
    function fitToViewport() {
      setPosition((current) => current && withinViewport(current.x, current.y));
    }
    window.addEventListener('resize', fitToViewport);
    return () => window.removeEventListener('resize', fitToViewport);
  }, [floating]);

  useEffect(() => {
    if (!awake || !message) return undefined;
    const timer = window.setTimeout(() => setMessage(''), 1600);
    return () => window.clearTimeout(timer);
  }, [action.count, awake, message]);

  useLayoutEffect(() => {
    if (!restoreFocus.current) return;
    restoreFocus.current = false;
    buttonRef.current?.focus({ preventScroll: true });
  }, [floating]);

  function play(kind) {
    setAction(({ count }) => ({ kind, count: count + 1 }));
  }

  function respondToTap() {
    const now = performance.now();
    if (now < nextReplyAt.current) return;
    nextReplyAt.current = now + REPLY_COOLDOWN_MS;
    if (!awake) {
      play('doze');
      setMessage('继续探索将宠物唤醒吧');
      return;
    }
    const kind = nextReply.current;
    nextReply.current = kind === 'meow' ? 'groom' : 'meow';
    play(kind);
    setMessage(REPLIES[kind]);
  }

  function pointAt(event) {
    if (!awake || !event.isPrimary || event.button !== 0 || gesture.current) return;
    ignorePointerClick.current = false;
    const { pointerId, pointerType, clientX, clientY } = event;
    const { left, top } = event.currentTarget.getBoundingClientRect();
    const controller = new AbortController();
    const options = { signal: controller.signal };
    let lifted = false;

    function place(pointerEvent) {
      setPosition(withinViewport(left + pointerEvent.clientX - clientX, top + pointerEvent.clientY - clientY));
    }

    function release(cancelled, pointerEvent) {
      controller.abort();
      gesture.current = null;
      if (!lifted) {
        // Some touch browsers omit the compatibility click immediately after a drag.
        if (!cancelled && pointerType === 'touch') {
          ignorePointerClick.current = true;
          const time = pointerEvent.timeStamp;
          if (floating && lastTouchTap.current !== null && time - lastTouchTap.current <= DOUBLE_TAP_INTERVAL) {
            lastTouchTap.current = null;
            returnToEdge();
          } else {
            lastTouchTap.current = floating ? time : null;
            respondToTap();
          }
        }
        return;
      }
      setDragging(false);
      if (cancelled) {
        setPosition(position && withinViewport(position.x, position.y));
        play('');
      } else {
        place(pointerEvent);
        play('land');
      }
    }

    function move(pointerEvent) {
      if (pointerEvent.pointerId !== pointerId) return;
      if (pointerEvent.buttons === 0) return release(true);
      if (!lifted) {
        if (Math.hypot(pointerEvent.clientX - clientX, pointerEvent.clientY - clientY) < DRAG_THRESHOLD) return;
        lifted = true;
        ignorePointerClick.current = true;
        lastTouchTap.current = null;
        setMessage('');
        setDragging(true);
        play('lift');
      }
      place(pointerEvent);
    }

    const cancel = () => release(true);
    gesture.current = { controller, cancel };
    event.currentTarget.setPointerCapture?.(pointerId);
    window.addEventListener('pointermove', move, options);
    window.addEventListener('pointerup', (pointerEvent) => {
      if (pointerEvent.pointerId === pointerId) release(false, pointerEvent);
    }, options);
    window.addEventListener('pointercancel', (pointerEvent) => {
      if (pointerEvent.pointerId === pointerId) cancel();
    }, options);
    window.addEventListener('blur', cancel, options);
  }

  function respond(event) {
    if (dragging || (event.detail > 0 && ignorePointerClick.current)) return;
    respondToTap();
  }

  function returnToEdge(keepFocus = false) {
    if (!awake || !floating || dragging) return;
    restoreFocus.current = keepFocus;
    setMessage('');
    setPosition(null);
    play('land');
  }

  function handleKeyDown(event) {
    if (event.key === 'Escape') {
      gesture.current?.cancel();
      setMessage('');
      return;
    }
    if (!awake || dragging) return;
    if (event.key === 'Home' && floating) {
      event.preventDefault();
      returnToEdge(true);
      return;
    }
    const direction = MOVE_KEYS[event.key];
    if (!direction) return;
    event.preventDefault();
    const { left, top } = event.currentTarget.getBoundingClientRect();
    const step = event.shiftKey ? 64 : 24;
    restoreFocus.current = !floating;
    setMessage('');
    setPosition(withinViewport(left + direction[0] * step, top + direction[1] * step));
    if (!floating) play('land');
  }

  const reaction = awake && showStretch && action.count === 0 ? 'stretch' : action.kind;
  const pet = (
    <div
      className={`workspace-pet${floating ? ' studio-layer is-floating' : ''}`}
      data-pose={awake ? 'awake' : 'asleep'}
      data-dragging={dragging || undefined}
      data-reply-side={floating && position.x < 104 ? 'right' : undefined}
      style={floating ? { left: position.x, top: position.y } : undefined}
    >
      <button
        ref={buttonRef}
        aria-controls={messageId}
        aria-description={awake ? '点击互动，拖动或用方向键移动。双击或按 Home 键回到输入框边缘。' : undefined}
        aria-expanded={Boolean(message)}
        aria-label={awake ? '醒着的小猫' : '睡着的小猫'}
        className="workspace-pet-button"
        onBlur={() => setMessage('')}
        onClick={respond}
        onDoubleClick={() => returnToEdge()}
        onKeyDown={handleKeyDown}
        onPointerDown={pointAt}
        type="button"
      >
        <span aria-hidden="true" className="workspace-pet-visual" data-reaction={reaction} key={action.count}>
          <span className={`workspace-pet-sprite${reaction === 'stretch' ? ' is-stretching' : ''}`} />
          {awake ? null : <span className="workspace-pet-sleep">z z</span>}
        </span>
      </button>
      <span className="workspace-pet-message" id={messageId} role="status">
        {message}
      </span>
    </div>
  );
  return floating ? createPortal(pet, document.body) : pet;
}
