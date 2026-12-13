import { useCallback, useEffect, useRef, useState } from 'react';
import soundtrack from '../../assets/sky-whale.flac?url';

// Keep a single decoded buffer looping on the audio thread. A video loop seeks
// back to zero and may briefly stall; neither event should restart the music.
export default function usePosterMusic() {
  const player = useRef(null);
  const playing = useRef(false);
  const [muted, setMuted] = useState(false);
  const mutedRef = useRef(false);

  const startMusic = useCallback(async () => {
    playing.current = true;
    if (mutedRef.current) return;
    try {
      if (!player.current) {
        const context = new AudioContext();
        const gain = context.createGain();
        gain.connect(context.destination);
        player.current = { context, gain };
        // Only the initial autoplay attempt needs permission. Resuming our own
        // suspension after scrolling away does not require a fresh gesture.
        if (context.state === 'suspended' && !navigator.userActivation?.isActive) {
          mutedRef.current = true;
          setMuted(true);
          return;
        }
      }
      const audio = player.current;
      const { context, gain } = audio;
      if (context.state !== 'running') await context.resume();
      if (audio.source || !playing.current || mutedRef.current) return;
      audio.buffer ??= fetch(soundtrack)
        .then(response => {
          if (!response.ok) throw new Error(`Soundtrack: ${response.status}`);
          return response.arrayBuffer();
        })
        .then(bytes => context.decodeAudioData(bytes));
      const buffer = await audio.buffer;
      if (player.current !== audio || audio.source || !playing.current || mutedRef.current) return;
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.loop = true;
      source.connect(gain);
      gain.gain.setValueAtTime(0, context.currentTime);
      gain.gain.setTargetAtTime(1, context.currentTime, .01);
      source.start();
      audio.source = source;
    } catch {
      if (player.current) player.current.buffer = null;
      if (!playing.current) return;
      mutedRef.current = true;
      setMuted(true);
    }
  }, []);

  const pauseMusic = useCallback(() => {
    playing.current = false;
    const audio = player.current;
    if (audio?.context.state === 'running') void audio.context.suspend();
  }, []);

  useEffect(() => () => {
    const audio = player.current;
    player.current = null;
    if (audio) void audio.context.close();
  }, []);

  function toggleSound() {
    mutedRef.current = !mutedRef.current;
    setMuted(mutedRef.current);
    const audio = player.current;
    if (audio) {
      audio.gain.gain.cancelScheduledValues(audio.context.currentTime);
      audio.gain.gain.setTargetAtTime(mutedRef.current ? 0 : 1, audio.context.currentTime, .01);
    }
    if (!mutedRef.current && playing.current) void startMusic();
  }

  return { startMusic, pauseMusic, muted, toggleSound };
}
