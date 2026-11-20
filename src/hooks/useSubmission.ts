import { useCallback, useEffect, useRef, useState } from 'react';

export type SubmissionPhase = 'idle' | 'validating' | 'uploading' | 'submitting' | 'accepted' | 'failed' | 'cancelled';
export default function useSubmission() {
  const [phase, setPhase] = useState<SubmissionPhase>('idle');
  const inFlight = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const begin = useCallback(() => {
    if (inFlight.current) return null;
    inFlight.current = true;
    controller.current = new AbortController();
    setPhase('validating');
    return controller.current;
  }, []);
  const finish = useCallback((result: 'accepted' | 'failed' | 'cancelled') => {
    inFlight.current = false; controller.current = null; setPhase(result);
  }, []);
  const cancel = useCallback(() => controller.current?.abort(), []);
  useEffect(() => () => controller.current?.abort(), []);
  return { phase, setPhase, begin, finish, cancel, inFlight, controller,
    isSubmitting: ['validating', 'uploading', 'submitting'].includes(phase) };
}
