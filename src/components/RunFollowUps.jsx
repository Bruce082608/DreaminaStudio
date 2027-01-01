import { useEffect, useMemo, useRef, useState } from 'react';
import { Clapperboard, Loader2, Maximize2, Sparkles } from 'lucide-react';
import {
  calculateFollowUpCreditCost,
  canFinalizeRun,
  canUpscaleRun,
  getRunUpscaleTargets,
  videoUpscaleModeLabels,
  videoUpscaleModes,
} from '../config/creation';
import { API_BASE_URL, apiRequest, apiRequestPolicies } from '../utils/api';
import { isInsideSheet } from '../utils/phoneSheet';
import { pendingSubmission, retiredSubmissionMessage, submissionError } from '../utils/pendingSubmission';
import { formatUserError } from '../utils/userErrors';
import PhoneSheetPortal from './PhoneSheetPortal';

/**
 * 视频预览区的后续处理：Seedance 2.5 / 可灵 4.5 样片转 1080p 正片、视频超分。
 * 两项都会新建一条独立计费的任务，结果出现在历史记录里。
 */
export default function RunFollowUps({ run, token, userId, availability, pricing, onCreated, onPriceChanged }) {
  const finalizeAvailable = canFinalizeRun(run, availability);
  const upscaleAvailable = canUpscaleRun(run, availability);
  const triggerLabel = finalizeAvailable && upscaleAvailable
    ? '转正片 / 超分'
    : finalizeAvailable ? '样片转正片' : '视频超分';
  const [isOpen, setIsOpen] = useState(false);
  const [mode, setMode] = useState('fast');
  const [target, setTarget] = useState('');
  const [submitting, setSubmitting] = useState('');
  const [error, setError] = useState('');
  const [revisedQuote, setRevisedQuote] = useState(null);
  const rootRef = useRef(null);
  const pending = useRef(null);

  const modes = useMemo(
    () => videoUpscaleModes.filter((value) => getRunUpscaleTargets(run, value, pricing).length > 0),
    [run, pricing],
  );
  const activeMode = modes.includes(mode) ? mode : modes[0] || 'fast';
  const targets = getRunUpscaleTargets(run, activeMode, pricing);
  const activeTarget = targets.includes(target) ? target : targets[0] || '';

  useEffect(() => {
    if (!isOpen) return undefined;
    const handlePointerDown = (event) => {
      if (!isInsideSheet(rootRef.current, event.target)) setIsOpen(false);
    };
    const handleEscape = (event) => { if (event.key === 'Escape') setIsOpen(false); };
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [isOpen]);

  if (!finalizeAvailable && !upscaleAvailable) return null;

  const finalizeEstimate = finalizeAvailable ? calculateFollowUpCreditCost(run, 'finalize', {}, pricing) : null;
  const upscaleEstimate = upscaleAvailable && activeTarget
    ? calculateFollowUpCreditCost(run, 'upscale', { resolution: activeTarget, mode: activeMode }, pricing)
    : null;
  const upscaleKey = `upscale-${activeTarget}-${activeMode}`;
  const cost = (key, estimate) => revisedQuote?.key === key && revisedQuote.original === estimate
    ? revisedQuote.credits : estimate;
  const finalizeCost = cost('finalize', finalizeEstimate);
  const upscaleCost = cost(upscaleKey, upscaleEstimate);

  function toggle() {
    setError('');
    setIsOpen((current) => !current);
  }

  async function submit(kind) {
    if (submitting) return;
    setSubmitting(kind);
    setError('');
    let attempt;
    try {
      const options = kind === 'finalize' ? { kind } : { kind, resolution: activeTarget, mode: activeMode };
      attempt = await pendingSubmission(API_BASE_URL, userId, ['follow-up', run.id, options], pending.current);
      pending.current = attempt;
      const created = await apiRequest(`/agent/runs/${encodeURIComponent(run.id)}/follow-ups`, {
        method: 'POST',
        authToken: token,
        headers: { 'Idempotency-Key': attempt.key },
        requestPolicy: apiRequestPolicies.createAgentRun,
        body: JSON.stringify({ ...options, maxCreditCost: (kind === 'finalize' ? finalizeCost : upscaleCost) ?? 0 }),
      });
      await attempt.acknowledge(created);
      pending.current = null;
      setIsOpen(false);
      onCreated?.(created);
    } catch (cause) {
      if (cause.requiredCredits) {
        setRevisedQuote({
          key: kind === 'finalize' ? kind : upscaleKey,
          original: kind === 'finalize' ? finalizeEstimate : upscaleEstimate,
          credits: cause.requiredCredits,
        });
        onPriceChanged?.();
      }
      if (attempt?.retire(cause)) {
        if (pending.current === attempt) pending.current = null;
        setError(retiredSubmissionMessage);
      } else {
        const message = formatUserError(cause.message);
        setError(cause.status ? message : submissionError(message, attempt));
      }
    } finally {
      setSubmitting('');
    }
  }

  return (
    <div ref={rootRef}>
      <button
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        className="single-result-action"
        onClick={toggle}
        type="button"
      >
        <Sparkles size={16} aria-hidden="true" />
        <span>{triggerLabel}</span>
      </button>
      {isOpen ? (
        <PhoneSheetPortal>
        <div className="history-card-menu-backdrop" aria-hidden="true" onClick={() => setIsOpen(false)} />
        <div className="history-card-menu-list history-follow-up-panel" role="dialog" aria-label="后续处理">
          <div className="history-card-menu-sheet-title" aria-hidden="true">{triggerLabel}</div>
          {finalizeAvailable ? (
            <section>
              <header>
                <Clapperboard size={14} />
                <strong>样片转正片</strong>
              </header>
              <p>沿用样片的提示词、参考与时长，生成 1080p 正片。样片生成后 7 天内有效。</p>
              <button
                className="history-follow-up-submit"
                disabled={Boolean(submitting)}
                onClick={() => submit('finalize')}
                type="button"
              >
                {submitting === 'finalize' ? <Loader2 className="spin" size={13} /> : null}
                <span>{finalizeCost == null ? '获取转正片报价' : `转为正片 · ${finalizeCost} 积分`}</span>
              </button>
            </section>
          ) : null}
          {upscaleAvailable ? (
            <section>
              <header>
                <Maximize2 size={14} />
                <strong>视频超分</strong>
              </header>
              <p>只提升清晰度，不改变画面内容；按视频时长计费。</p>
              <div className="history-follow-up-fields">
                <label>
                  <span>目标分辨率</span>
                  <select disabled={Boolean(submitting)} value={activeTarget} onChange={(event) => { setTarget(event.target.value); setError(''); }}>
                    {targets.map((value) => <option key={value} value={value}>{value.toUpperCase()}</option>)}
                  </select>
                </label>
                <label>
                  <span>版本</span>
                  <select disabled={Boolean(submitting)} value={activeMode} onChange={(event) => { setMode(event.target.value); setError(''); }}>
                    {modes.map((value) => (
                      <option key={value} value={value}>{videoUpscaleModeLabels[value] || value}</option>
                    ))}
                  </select>
                </label>
              </div>
              <button
                className="history-follow-up-submit"
                disabled={Boolean(submitting) || !activeTarget}
                onClick={() => submit('upscale')}
                type="button"
              >
                {submitting === 'upscale' ? <Loader2 className="spin" size={13} /> : null}
                <span>{upscaleCost == null ? '获取超分报价' : `开始超分 · ${upscaleCost} 积分`}</span>
              </button>
            </section>
          ) : null}
          {error ? <p className="history-follow-up-error" role="alert">{error}</p> : null}
        </div>
        </PhoneSheetPortal>
      ) : null}
    </div>
  );
}
