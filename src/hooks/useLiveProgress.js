import { useEffect, useState } from 'react';
import { isProgressSimulated, liveRunProgress } from '../utils/generationProgress';

const TICK_MS = 500;

/**
 * Progress (float, percent) for ``run`` that keeps advancing between status
 * updates along the model's measured generation time. ``reportedProgress`` is
 * the last value from the server and acts as a floor.
 */
export default function useLiveProgress(run, reportedProgress) {
  const simulated = isProgressSimulated(run);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    if (!simulated) return undefined;
    const timer = setInterval(() => setNowMs(Date.now()), TICK_MS);
    return () => clearInterval(timer);
  }, [simulated]);

  const reported = Number(reportedProgress) || 0;
  if (!simulated) return reported;
  return liveRunProgress({ ...run, progress: Math.max(reported, Number(run.progress) || 0) }, nowMs);
}
