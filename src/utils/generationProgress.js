// Time-based progress for generation tasks. Mirrors backend/generation_timing.py:
// 5 % at the start, 90 % at the model's measured time, then an exponential
// tail towards 99 % so a slow task keeps moving without ever claiming done.

const START_PERCENT = 5;
const EXPECTED_PERCENT = 90;
const MAX_PERCENT = 99;
const TAIL_TIME_CONSTANT = 0.5;
const TAIL_SLOPE = (MAX_PERCENT - EXPECTED_PERCENT) / TAIL_TIME_CONSTANT;
const LINEAR = 2 * (EXPECTED_PERCENT - START_PERCENT) - TAIL_SLOPE;
const QUADRATIC = (TAIL_SLOPE - LINEAR) / 2;

const SIMULATED_STATUSES = new Set(['queued', 'generating']);

export function simulatedProgress(elapsedSeconds, expectedSeconds) {
  if (!(expectedSeconds > 0)) return START_PERCENT;
  const x = Math.max(Number(elapsedSeconds) || 0, 0) / expectedSeconds;
  const value = x <= 1
    ? START_PERCENT + LINEAR * x + QUADRATIC * x * x
    : EXPECTED_PERCENT + (MAX_PERCENT - EXPECTED_PERCENT) * (1 - Math.exp(-(x - 1) / TAIL_TIME_CONSTANT));
  return Math.min(value, MAX_PERCENT);
}

/** Whether the run's bar should keep advancing locally between status updates. */
export function isProgressSimulated(run) {
  return Boolean(
    run
    && SIMULATED_STATUSES.has(run.status)
    && run.stage !== 'result_ready'
    && Number(run.generationStartedAt) > 0
    && Number(run.expectedGenerationSeconds) > 0,
  );
}

/**
 * Percentage (float) to draw for ``run`` at ``nowMs``. The server value is a
 * floor, so a lagging client clock never moves the bar backwards.
 */
export function liveRunProgress(run, nowMs = Date.now()) {
  const reported = Number(run?.progress) || 0;
  if (!isProgressSimulated(run)) return reported;
  const elapsed = nowMs / 1000 - Number(run.generationStartedAt);
  return Math.max(reported, simulatedProgress(elapsed, Number(run.expectedGenerationSeconds)));
}
