import { useId } from 'react';
import {
  AudioLines,
  Box,
  Clapperboard,
  Folder,
  History,
  Image,
  Images,
  Inbox,
  Lightbulb,
  SlidersHorizontal,
  Sparkles,
  UserRound,
  Video,
} from 'lucide-react';
import AdaptiveIcon from './desktop/AdaptiveIcon';

/**
 * Unified bespoke duotone gradient studio icons shared across Desktop, Web, and App.
 * Using `useId()` guarantees collision-free SVG gradient IDs across multiple instances.
 */

function ComposerImageIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const mtnId = `csi-mtn-${uid}`;
  const sunId = `csi-sun-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon composer-studio-icon is-image ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={mtnId} x1="4" x2="20" y1="11" y2="21" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#3b82f6" />
          <stop offset="100%" stopColor="#4f46e5" />
        </linearGradient>
        <linearGradient id={sunId} x1="6.5" x2="10.5" y1="6.5" y2="10.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#fde047" />
          <stop offset="100%" stopColor="#f59e0b" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="3"
        width="19"
        height="18"
        rx="5"
        fill="#3b82f6"
        fillOpacity="0.13"
        stroke="#3b82f6"
        strokeOpacity="0.45"
        strokeWidth="1.4"
      />
      <circle cx="8.6" cy="8.8" r="2.1" fill={`url(#${sunId})`} />
      <path
        d="M11.6 19.2L15.7 13.4C16.2 12.7 17.2 12.7 17.7 13.4L20.5 17.3V18.2C20.5 19.3 19.6 20.2 18.5 20.2H11.6Z"
        fill="#60a5fa"
        fillOpacity="0.72"
      />
      <path
        d="M3.5 17.5L8.2 11.7C8.8 11 9.8 11 10.4 11.7L16.5 19.2C16.7 19.5 16.5 20.2 15.9 20.2H5.5C4.4 20.2 3.5 19.3 3.5 18.2V17.5Z"
        fill={`url(#${mtnId})`}
      />
    </svg>
  );
}

function ComposerVideoIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const playId = `csv-play-${uid}`;
  const barId = `csv-bar-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon composer-studio-icon is-video ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={playId} x1="9" x2="17" y1="10" y2="18.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#6366f1" />
          <stop offset="100%" stopColor="#8b5cf6" />
        </linearGradient>
        <linearGradient id={barId} x1="3" x2="21" y1="4" y2="8.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#4f46e5" stopOpacity="0.34" />
          <stop offset="100%" stopColor="#8b5cf6" stopOpacity="0.22" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="3.5"
        width="19"
        height="17"
        rx="4.8"
        fill="#6366f1"
        fillOpacity="0.12"
        stroke="#6366f1"
        strokeOpacity="0.46"
        strokeWidth="1.4"
      />
      <path
        d="M3.2 7.8H20.8V6.3C20.8 4.8 19.7 3.8 18.2 3.8H5.8C4.3 3.8 3.2 4.8 3.2 6.3V7.8Z"
        fill={`url(#${barId})`}
      />
      <path
        d="M8 4L6.7 7.6M12.6 4L11.3 7.6M17.2 4L15.9 7.6"
        stroke="#6366f1"
        strokeOpacity="0.58"
        strokeWidth="1.35"
        strokeLinecap="round"
      />
      <path
        d="M10.1 10.6C10.1 9.9 10.9 9.5 11.5 9.9L16 12.9C16.5 13.2 16.5 14 16 14.3L11.5 17.3C10.9 17.7 10.1 17.3 10.1 16.6V10.6Z"
        fill={`url(#${playId})`}
      />
    </svg>
  );
}

function ComposerAudioIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const waveId = `csa-wave-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon composer-studio-icon is-audio ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={waveId} x1="5" x2="19" y1="6" y2="18" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#f43f5e" />
          <stop offset="100%" stopColor="#db2777" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="3"
        width="19"
        height="18"
        rx="5"
        fill="#ec4899"
        fillOpacity="0.12"
        stroke="#ec4899"
        strokeOpacity="0.45"
        strokeWidth="1.4"
      />
      <rect x="6.1" y="10.2" width="1.9" height="3.8" rx="0.95" fill={`url(#${waveId})`} fillOpacity="0.72" />
      <rect x="9.1" y="7.5" width="1.9" height="9.2" rx="0.95" fill={`url(#${waveId})`} fillOpacity="0.9" />
      <rect x="12.1" y="5.8" width="1.9" height="12.6" rx="0.95" fill={`url(#${waveId})`} />
      <rect x="15.1" y="8.6" width="1.9" height="7" rx="0.95" fill={`url(#${waveId})`} fillOpacity="0.88" />
      <rect x="18" y="10.7" width="1.6" height="2.8" rx="0.8" fill={`url(#${waveId})`} fillOpacity="0.65" />
    </svg>
  );
}

function ComposerModelIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const prismId = `csm-prism-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon composer-studio-icon is-model ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={prismId} x1="4" x2="20" y1="4" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#06b6d4" />
          <stop offset="52%" stopColor="#4f56d3" />
          <stop offset="100%" stopColor="#8b5cf6" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="3"
        width="19"
        height="18"
        rx="5"
        fill="#4f56d3"
        fillOpacity="0.11"
        stroke="#4f56d3"
        strokeOpacity="0.4"
        strokeWidth="1.4"
      />
      <path
        d="M11.6 5.6L13.1 9.9C13.3 10.4 13.7 10.8 14.2 11L18.5 12.5L14.2 14C13.7 14.2 13.3 14.6 13.1 15.1L11.6 19.4L10.1 15.1C9.9 14.6 9.5 14.2 9 14L4.7 12.5L9 11C9.5 10.8 9.9 10.4 10.1 9.9L11.6 5.6Z"
        fill={`url(#${prismId})`}
      />
      <path
        d="M17.3 5.5L17.9 7L19.4 7.6L17.9 8.2L17.3 9.7L16.7 8.2L15.2 7.6L16.7 7L17.3 5.5Z"
        fill="#06b6d4"
      />
    </svg>
  );
}

function ComposerParamsIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const fillId = `csp-fill-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon composer-studio-icon is-params ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={fillId} x1="5" x2="19" y1="6" y2="18" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#4f56d3" />
          <stop offset="100%" stopColor="#7c3aed" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="3"
        width="19"
        height="18"
        rx="5"
        fill="#4f56d3"
        fillOpacity="0.11"
        stroke="#6366f1"
        strokeOpacity="0.42"
        strokeWidth="1.4"
      />
      <rect x="6" y="7.5" width="12" height="1.7" rx="0.85" fill="#6366f1" fillOpacity="0.28" />
      <rect x="6" y="7.5" width="5.5" height="1.7" rx="0.85" fill={`url(#${fillId})`} />
      <circle cx="11.5" cy="8.35" r="2.05" fill="#ffffff" stroke="#4f56d3" strokeWidth="1.5" />

      <rect x="6" y="11.4" width="12" height="1.7" rx="0.85" fill="#6366f1" fillOpacity="0.28" />
      <rect x="6" y="11.4" width="9.2" height="1.7" rx="0.85" fill={`url(#${fillId})`} />
      <circle cx="15.2" cy="12.25" r="2.05" fill="#ffffff" stroke="#6366f1" strokeWidth="1.5" />

      <rect x="6" y="15.3" width="12" height="1.7" rx="0.85" fill="#6366f1" fillOpacity="0.28" />
      <rect x="6" y="15.3" width="3.2" height="1.7" rx="0.85" fill={`url(#${fillId})`} />
      <circle cx="9.2" cy="16.15" r="2.05" fill="#ffffff" stroke="#7c3aed" strokeWidth="1.5" />
    </svg>
  );
}

function StudioCreateIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const starId = `sc-star-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon is-create ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={starId} x1="5" x2="18" y1="6" y2="19" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#4f46e5" />
          <stop offset="55%" stopColor="#7c3aed" />
          <stop offset="100%" stopColor="#06b6d4" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="2.5"
        width="19"
        height="19"
        rx="5.2"
        fill="#6366f1"
        fillOpacity="0.12"
        stroke="#6366f1"
        strokeOpacity="0.44"
        strokeWidth="1.4"
      />
      <path
        d="M10.9 5.5L12.4 9.7C12.6 10.2 13 10.6 13.5 10.8L17.7 12.3L13.5 13.8C13 14 12.6 14.4 12.4 14.9L10.9 19.1L9.4 14.9C9.2 14.4 8.8 14 8.3 13.8L4.1 12.3L8.3 10.8C8.8 10.6 9.2 10.2 9.4 9.7L10.9 5.5Z"
        fill={`url(#${starId})`}
      />
      <path
        d="M17.2 5.4L17.8 6.9L19.3 7.5L17.8 8.1L17.2 9.6L16.6 8.1L15.1 7.5L16.6 6.9L17.2 5.4Z"
        fill="#06b6d4"
      />
      <circle cx="16.9" cy="17.1" r="1.25" fill="#f59e0b" />
    </svg>
  );
}

function StudioTasksIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const arcId = `st-arc-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon is-tasks ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={arcId} x1="6" x2="18.5" y1="6" y2="18.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#0284c7" />
          <stop offset="100%" stopColor="#4f46e5" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="2.5"
        width="19"
        height="19"
        rx="5.2"
        fill="#0ea5e9"
        fillOpacity="0.12"
        stroke="#0ea5e9"
        strokeOpacity="0.44"
        strokeWidth="1.4"
      />
      <path
        d="M7.2 9.4A5.7 5.7 0 1 1 6.4 13.3"
        stroke={`url(#${arcId})`}
        strokeLinecap="round"
        strokeWidth="1.85"
      />
      <path
        d="M5.7 6.8V9.9H8.8"
        stroke="#0284c7"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.75"
      />
      <path
        d="M12 8.9V12.2L14.5 13.7"
        stroke="#4f46e5"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <circle cx="16.9" cy="16.9" r="1.5" fill="#10b981" />
    </svg>
  );
}

function StudioDirectorIconTwoTone({ size = 18, className = '', ...props }) {
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon is-director ${className}`.trim()}
      fill="var(--director-accent, #bd603e)"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <g transform="translate(12 12) rotate(14)">
        {[0, 60, 120, 180, 240, 300].map((angle) => (
          <path key={angle} transform={`rotate(${angle})`} d="M.35-11.3A11.3 11.3 0 0 1 9.54-6.05H-2.68Z" />
        ))}
      </g>
    </svg>
  );
}

function StudioAssetsIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const peakId = `sa-peak-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon is-assets ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={peakId} x1="6" x2="16" y1="12" y2="18" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#059669" />
          <stop offset="100%" stopColor="#0d9488" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="2.5"
        width="19"
        height="19"
        rx="5.2"
        fill="#10b981"
        fillOpacity="0.12"
        stroke="#10b981"
        strokeOpacity="0.44"
        strokeWidth="1.4"
      />
      <rect
        x="8.2"
        y="5.6"
        width="10.5"
        height="9.4"
        rx="2.3"
        fill="#34d399"
        fillOpacity="0.34"
        stroke="#10b981"
        strokeOpacity="0.7"
        strokeWidth="1.25"
      />
      <rect
        x="5.3"
        y="8.4"
        width="10.8"
        height="9.8"
        rx="2.4"
        fill="#ecfdf5"
        stroke="#059669"
        strokeWidth="1.3"
      />
      <circle cx="8.6" cy="11.6" r="1.25" fill="#fbbf24" />
      <path
        d="M6.4 17.1L9.6 13.7C10.1 13.2 10.9 13.2 11.4 13.7L15 17.1H6.4Z"
        fill={`url(#${peakId})`}
      />
    </svg>
  );
}

function StudioInspirationIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const bulbId = `si-bulb-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon is-inspiration ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={bulbId} x1="8" x2="16" y1="6" y2="16" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#fbbf24" />
          <stop offset="100%" stopColor="#f97316" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="2.5"
        width="19"
        height="19"
        rx="5.2"
        fill="#f59e0b"
        fillOpacity="0.13"
        stroke="#f59e0b"
        strokeOpacity="0.45"
        strokeWidth="1.4"
      />
      <path
        d="M12 4.6V5.8M6.9 6.8L7.8 7.6M17.1 6.8L16.2 7.6"
        stroke="#f59e0b"
        strokeLinecap="round"
        strokeWidth="1.4"
      />
      <path
        d="M12 7.2C9.5 7.2 7.7 9 7.7 11.3C7.7 12.8 8.5 14 9.5 14.9C9.8 15.2 10 15.7 10 16.2H14C14 15.7 14.2 15.2 14.5 14.9C15.5 14 16.3 12.8 16.3 11.3C16.3 9 14.5 7.2 12 7.2Z"
        fill={`url(#${bulbId})`}
      />
      <path
        d="M10.5 10.6C10.5 9.8 11.1 9.2 12 9.2"
        stroke="#fef3c7"
        strokeLinecap="round"
        strokeWidth="1.45"
      />
      <rect x="10" y="16.8" width="4" height="1.45" rx="0.72" fill="#94a3b8" />
      <rect x="10.6" y="18.6" width="2.8" height="1.2" rx="0.6" fill="#64748b" />
    </svg>
  );
}

function StudioFolderIconTwoTone({ size = 17, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const backId = `sf-back-${uid}`;
  const frontId = `sf-front-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon is-folder ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={backId} x1="3" x2="19" y1="4" y2="11" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#d97706" />
          <stop offset="100%" stopColor="#f59e0b" />
        </linearGradient>
        <linearGradient id={frontId} x1="3" x2="21" y1="8.5" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#fcd34d" />
          <stop offset="100%" stopColor="#f59e0b" />
        </linearGradient>
      </defs>
      <path
        d="M3 7.2C3 5.7 4.2 4.5 5.7 4.5H9.3C10.1 4.5 10.8 4.9 11.3 5.5L12.5 7H18.3C19.8 7 21 8.2 21 9.7V16.8C21 18.3 19.8 19.5 18.3 19.5H5.7C4.2 19.5 3 18.3 3 16.8V7.2Z"
        fill={`url(#${backId})`}
      />
      <rect
        x="3"
        y="8.4"
        width="18"
        height="11.1"
        rx="2.7"
        fill={`url(#${frontId})`}
        stroke="#d97706"
        strokeOpacity="0.35"
        strokeWidth="1.1"
      />
      <path
        d="M4.6 9.5H19.4"
        stroke="#fef3c7"
        strokeLinecap="round"
        strokeOpacity="0.7"
        strokeWidth="1.15"
      />
    </svg>
  );
}

function StudioInboxIconTwoTone({ size = 17, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const backId = `sx-back-${uid}`;
  const frontId = `sx-front-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon is-inbox ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={backId} x1="3" x2="20" y1="4" y2="11" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#3b82f6" />
          <stop offset="100%" stopColor="#4f46e5" />
        </linearGradient>
        <linearGradient id={frontId} x1="3" x2="21" y1="8.5" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#93c5fd" />
          <stop offset="100%" stopColor="#6366f1" />
        </linearGradient>
      </defs>
      <path
        d="M3 7.2C3 5.7 4.2 4.5 5.7 4.5H9.3C10.1 4.5 10.8 4.9 11.3 5.5L12.5 7H18.3C19.8 7 21 8.2 21 9.7V16.8C21 18.3 19.8 19.5 18.3 19.5H5.7C4.2 19.5 3 18.3 3 16.8V7.2Z"
        fill={`url(#${backId})`}
      />
      <rect
        x="3"
        y="8.4"
        width="18"
        height="11.1"
        rx="2.7"
        fill={`url(#${frontId})`}
        stroke="#4f46e5"
        strokeOpacity="0.35"
        strokeWidth="1.1"
      />
      <path
        d="M9.4 13.6H14.6"
        stroke="#eff6ff"
        strokeLinecap="round"
        strokeOpacity="0.9"
        strokeWidth="1.75"
      />
    </svg>
  );
}

function StudioProfileIconTwoTone({ size = 18, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const userId = `sp-user-${uid}`;
  return (
    <svg
      aria-hidden="true"
      className={`studio-icon is-profile ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <defs>
        <linearGradient id={userId} x1="7" x2="17" y1="6" y2="19" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#6366f1" />
          <stop offset="100%" stopColor="#4f46e5" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="2.5"
        width="19"
        height="19"
        rx="5.2"
        fill="#6366f1"
        fillOpacity="0.11"
        stroke="#6366f1"
        strokeOpacity="0.4"
        strokeWidth="1.4"
      />
      <circle cx="12" cy="9.4" r="2.9" fill={`url(#${userId})`} />
      <path
        d="M6.8 18.2C7.4 15.6 9.5 14 12 14C14.5 14 16.6 15.6 17.2 18.2"
        fill={`url(#${userId})`}
      />
    </svg>
  );
}

export function AppleBrandIcon({ size = 16, className = '', ...props }) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      fill="currentColor"
      height={size}
      viewBox="0 0 24 24"
      width={size}
      {...props}
    >
      <path d="M16.365 1.43c0 1.14-.493 2.27-1.177 3.08-.744.9-1.99 1.57-2.987 1.57-.12 0-.23-.02-.3-.03-.01-.06-.04-.22-.04-.39 0-1.15.572-2.27 1.206-2.98.804-.94 2.142-1.64 3.248-1.68.03.13.05.28.05.43Zm4.565 15.71c-.03.07-.463 1.58-1.518 3.12-.945 1.34-1.94 2.71-3.43 2.71-1.517 0-1.9-.88-3.63-.88-1.698 0-2.302.91-3.67.91-1.377 0-2.332-1.26-3.428-2.8-1.287-1.82-2.323-4.63-2.323-7.28 0-4.28 2.797-6.55 5.552-6.55 1.448 0 2.675.95 3.6.95.865 0 2.222-1.01 3.902-1.01.613 0 2.886.06 4.374 2.19-.13.09-2.383 1.37-2.383 4.19 0 3.26 2.854 4.42 2.955 4.45Z" />
    </svg>
  );
}

export function ComposerImageIcon(props) {
  return <AdaptiveIcon twoTone={ComposerImageIconTwoTone} line={Image} base="studio-icon composer-studio-icon" {...props} />;
}

export function ComposerVideoIcon(props) {
  return <AdaptiveIcon twoTone={ComposerVideoIconTwoTone} line={Video} base="studio-icon composer-studio-icon" {...props} />;
}

export function ComposerAudioIcon(props) {
  return <AdaptiveIcon twoTone={ComposerAudioIconTwoTone} line={AudioLines} base="studio-icon composer-studio-icon" {...props} />;
}

export function ComposerModelIcon(props) {
  return <AdaptiveIcon twoTone={ComposerModelIconTwoTone} line={Box} base="studio-icon composer-studio-icon" {...props} />;
}

export function ComposerParamsIcon(props) {
  return <AdaptiveIcon twoTone={ComposerParamsIconTwoTone} line={SlidersHorizontal} base="studio-icon composer-studio-icon" {...props} />;
}

export function StudioCreateIcon(props) {
  return <AdaptiveIcon twoTone={StudioCreateIconTwoTone} line={Sparkles} base="studio-icon" {...props} />;
}

export function StudioTasksIcon(props) {
  return <AdaptiveIcon twoTone={StudioTasksIconTwoTone} line={History} base="studio-icon" {...props} />;
}

export function StudioDirectorIcon(props) {
  return <AdaptiveIcon twoTone={StudioDirectorIconTwoTone} line={Clapperboard} base="studio-icon" {...props} />;
}

export function StudioAssetsIcon(props) {
  return <AdaptiveIcon twoTone={StudioAssetsIconTwoTone} line={Images} base="studio-icon" {...props} />;
}

export function StudioInspirationIcon(props) {
  return <AdaptiveIcon twoTone={StudioInspirationIconTwoTone} line={Lightbulb} base="studio-icon" {...props} />;
}

export function StudioFolderIcon(props) {
  return <AdaptiveIcon twoTone={StudioFolderIconTwoTone} line={Folder} base="studio-icon" {...props} />;
}

export function StudioInboxIcon(props) {
  return <AdaptiveIcon twoTone={StudioInboxIconTwoTone} line={Inbox} base="studio-icon" {...props} />;
}

export function StudioProfileIcon(props) {
  return <AdaptiveIcon twoTone={StudioProfileIconTwoTone} line={UserRound} base="studio-icon" {...props} />;
}
