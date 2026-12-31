import { memo } from 'react';
import useLiveProgress from '../../hooks/useLiveProgress';

const LiveProgressBar = memo(function LiveProgressBar({ run, runStatus, progress, isGenerating }) {
  // Advances along the model's measured generation time between status updates.
  const liveProgress = useLiveProgress(
    run ? { ...run, status: runStatus } : null,
    progress,
  );

  return (
    <div className="single-result-progress">
      <div className={`progress-track ${isGenerating ? 'is-active' : ''} ${runStatus === 'failed' ? 'is-failed' : ''}`}>
        <span style={{ width: `${liveProgress}%` }} />
      </div>
      <strong>{Math.floor(liveProgress)}%</strong>
    </div>
  );
});

export default LiveProgressBar;
