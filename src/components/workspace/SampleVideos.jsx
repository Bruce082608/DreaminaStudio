import { useEffect, useRef, useState } from 'react';
import { Pause, Play, Sparkles, WandSparkles } from 'lucide-react';
import { SAMPLE_VIDEOS } from '../../config/sampleVideos';
import '../../styles/sample-videos.css';
import { motionReduced } from '../../utils/motionPreference';

function prefersReducedMotion() {
  return motionReduced();
}

// Plays muted while on screen, unless the viewer paused it or prefers less motion.
function SampleVideoCard({ disabled, onUse, sample }) {
  const videoRef = useRef(null);
  const pausedByUser = useRef(false);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || typeof IntersectionObserver === 'undefined' || prefersReducedMotion()) return undefined;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting && !pausedByUser.current) video.play().catch(() => {});
      else if (!entry.isIntersecting) video.pause();
    }, { threshold: 0.6 });
    observer.observe(video);
    return () => observer.disconnect();
  }, []);

  function togglePlayback() {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) {
      pausedByUser.current = false;
      video.play().catch(() => {});
    } else {
      pausedByUser.current = true;
      video.pause();
    }
  }

  return (
    <article className="sample-video-card">
      <div className="sample-video-media">
        <video
          aria-label={`示例视频：${sample.title}`}
          loop
          muted
          onClick={togglePlayback}
          onPause={() => setPlaying(false)}
          onPlay={() => setPlaying(true)}
          playsInline
          poster={sample.poster}
          preload="metadata"
          ref={videoRef}
          src={sample.src}
        />
        <span className="sample-video-badge"><Sparkles size={12} aria-hidden="true" />示例</span>
        <button
          aria-label={playing ? '暂停示例视频' : '播放示例视频'}
          className={`sample-video-toggle${playing ? ' is-playing' : ''}`}
          onClick={togglePlayback}
          type="button"
        >
          {playing ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}
        </button>
      </div>
      <div className="sample-video-body">
        <strong>{sample.title}</strong>
        <p title={sample.prompt}>{sample.prompt}</p>
        <div className="sample-video-meta">
          <span>{sample.model} · {sample.resolution} · {sample.duration} 秒</span>
          <button disabled={disabled} onClick={() => onUse(sample)} type="button">
            <WandSparkles size={14} aria-hidden="true" />
            用这个提示词
          </button>
        </div>
      </div>
    </article>
  );
}

/** Two official samples in the history area until the user has a task of their own. */
export default function SampleVideos({ disabled, onUse }) {
  return (
    <section className="sample-videos" aria-labelledby="sample-videos-title">
      <div className="single-section-heading">
        <div>
          <span>示例作品</span>
          <strong id="sample-videos-title">看看生成效果</strong>
        </div>
        <p className="sample-videos-note">以下为本站生成的示例，你的作品生成后会保存在这里</p>
      </div>
      <div className="sample-video-grid">
        {SAMPLE_VIDEOS.map((sample) => (
          <SampleVideoCard disabled={disabled} key={sample.id} onUse={onUse} sample={sample} />
        ))}
      </div>
    </section>
  );
}
