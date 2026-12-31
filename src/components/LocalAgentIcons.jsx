import { useId } from 'react';
import {
  Box,
  CircleOff,
  Clapperboard,
  Eye,
  FilePenLine,
  Folder,
  GalleryHorizontal,
  Globe,
  GlobeLock,
  Hand,
  Laptop,
  ListChecks,
  PenLine,
  ShieldCheck,
  ShieldOff,
  SignalHigh,
  SignalLow,
  SignalMedium,
  Zap,
} from 'lucide-react';
import AdaptiveIcon from './desktop/AdaptiveIcon';

/**
 * Full-color high-precision studio SVG icons & official AI brand marks for
 * Local Agent ("我的 Agent"). Mirrors the duotone-gradient language of
 * `StudioIcons.jsx`. The desktop client shows plain outlines instead
 * (AdaptiveIcon).
 */

const baseSvgProps = (size, className) => ({
  'aria-hidden': true,
  className: `local-agent-custom-icon ${className}`.trim(),
  fill: 'none',
  height: size,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  viewBox: '0 0 24 24',
  width: size,
});

const brandSvgProps = (size, className) => ({
  'aria-hidden': true,
  className: `local-agent-custom-icon local-agent-brand-icon ${className}`.trim(),
  fillRule: 'evenodd',
  height: size,
  viewBox: '0 0 24 24',
  width: size,
});

// ---------------------------------------------------------------------------
// Official full-color AI brand marks (Claude / OpenAI GPT / DeepSeek / Gemini)
// ---------------------------------------------------------------------------

/** Official Anthropic Claude coral-terracotta starburst mark. */
export function ClaudeBrandIcon({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const grad = `la-claude-${uid}`;
  return (
    <svg {...brandSvgProps(size, `is-brand-claude ${className}`)} {...props}>
      <defs>
        <linearGradient id={grad} x1="2" y1="2" x2="22" y2="22" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#E6835F" />
          <stop offset="55%" stopColor="#D97757" />
          <stop offset="100%" stopColor="#C15836" />
        </linearGradient>
      </defs>
      <path
        fill={`url(#${grad})`}
        d="M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 01-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z"
      />
    </svg>
  );
}

/** Official OpenAI / GPT / Codex emerald-teal blossom mark. */
export function OpenAiBrandIcon({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const grad = `la-openai-${uid}`;
  return (
    <svg {...brandSvgProps(size, `is-brand-openai ${className}`)} {...props}>
      <defs>
        <linearGradient id={grad} x1="2" y1="2" x2="22" y2="22" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#19C37D" />
          <stop offset="55%" stopColor="#10A37F" />
          <stop offset="100%" stopColor="#0D8C72" />
        </linearGradient>
      </defs>
      <path
        fill={`url(#${grad})`}
        d="M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10.609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309.76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-.238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.428.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238.238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.188-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 01-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.167.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2.83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-.5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-.19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z"
      />
    </svg>
  );
}

/** Official DeepSeek cobalt-blue whale mark. */
export function DeepSeekBrandIcon({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const grad = `la-ds-${uid}`;
  return (
    <svg {...brandSvgProps(size, `is-brand-deepseek ${className}`)} {...props}>
      <defs>
        <linearGradient id={grad} x1="1" y1="3" x2="23" y2="21" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#6082FF" />
          <stop offset="52%" stopColor="#4D6BFE" />
          <stop offset="100%" stopColor="#3451E8" />
        </linearGradient>
      </defs>
      <path
        fill={`url(#${grad})`}
        d="M23.748 4.482c-.254-.124-.364.113-.512.234-.051.039-.094.09-.137.136-.372.397-.806.657-1.373.626-.829-.046-1.537.214-2.163.848-.133-.782-.575-1.248-1.247-1.548-.352-.156-.708-.311-.955-.65-.172-.241-.219-.51-.305-.774-.055-.16-.11-.323-.293-.35-.2-.031-.278.136-.356.276-.313.572-.434 1.202-.422 1.84.027 1.436.633 2.58 1.838 3.393.137.093.172.187.129.323-.082.28-.18.552-.266.833-.055.179-.137.217-.329.14a5.526 5.526 0 01-1.736-1.18c-.857-.828-1.631-1.742-2.597-2.458a11.365 11.365 0 00-.689-.471c-.985-.957.13-1.743.388-1.836.27-.098.093-.432-.779-.428-.872.004-1.67.295-2.687.684a3.055 3.055 0 01-.465.137 9.597 9.597 0 00-2.883-.102c-1.885.21-3.39 1.102-4.497 2.623C.082 8.606-.231 10.684.152 12.85c.403 2.284 1.569 4.175 3.36 5.653 1.858 1.533 3.997 2.284 6.438 2.14 1.482-.085 3.133-.284 4.994-1.86.47.234.962.327 1.78.397.63.059 1.236-.03 1.705-.128.735-.156.684-.837.419-.961-2.155-1.004-1.682-.595-2.113-.926 1.096-1.296 2.746-2.642 3.392-7.003.05-.347.007-.565 0-.845-.004-.17.035-.237.23-.256a4.173 4.173 0 001.545-.475c1.396-.763 1.96-2.015 2.093-3.517.02-.23-.004-.467-.247-.588zM11.581 18c-2.089-1.642-3.102-2.183-3.52-2.16-.392.024-.321.471-.235.763.09.288.207.486.371.739.114.167.192.416-.113.603-.673.416-1.842-.14-1.897-.167-1.361-.802-2.5-1.86-3.301-3.307-.774-1.393-1.224-2.887-1.298-4.482-.02-.386.093-.522.477-.592a4.696 4.696 0 011.529-.039c2.132.312 3.946 1.265 5.468 2.774.868.86 1.525 1.887 2.202 2.891.72 1.066 1.494 2.082 2.48 2.914.348.292.625.514.891.677-.802.09-2.14.11-3.054-.614zm1-6.44a.306.306 0 01.415-.287.302.302 0 01.2.288.306.306 0 01-.31.307.303.303 0 01-.304-.308zm3.11 1.596c-.2.081-.399.151-.59.16a1.245 1.245 0 01-.798-.254c-.274-.23-.47-.358-.552-.758a1.73 1.73 0 01.016-.588c.07-.327-.008-.537-.239-.727-.187-.156-.426-.199-.688-.199a.559.559 0 01-.254-.078c-.11-.054-.2-.19-.114-.358.028-.054.16-.186.192-.21.356-.202.767-.136 1.146.016.352.144.618.408 1.001.782.391.451.462.576.685.914.176.265.336.537.445.848.067.195-.019.354-.25.452z"
      />
    </svg>
  );
}

/** Official Google Gemini iridescent four-point star mark. */
export function GeminiBrandIcon({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const grad = `la-gemini-${uid}`;
  return (
    <svg {...brandSvgProps(size, `is-brand-gemini ${className}`)} {...props}>
      <defs>
        <linearGradient id={grad} x1="2" y1="2" x2="22" y2="22" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#3B82F6" />
          <stop offset="52%" stopColor="#8B5CF6" />
          <stop offset="100%" stopColor="#EC4899" />
        </linearGradient>
      </defs>
      <path
        fill={`url(#${grad})`}
        d="M20.616 10.835a14.147 14.147 0 01-4.45-3.001 14.111 14.111 0 01-3.678-6.452.503.503 0 00-.975 0 14.134 14.134 0 01-3.679 6.452 14.155 14.155 0 01-4.45 3.001c-.65.28-1.318.505-2.002.678a.502.502 0 000 .975c.684.172 1.35.397 2.002.677a14.147 14.147 0 014.45 3.001 14.112 14.112 0 013.679 6.453.502.502 0 00.975 0c.172-.685.397-1.351.677-2.003a14.145 14.145 0 013.001-4.45 14.113 14.113 0 016.453-3.678.503.503 0 000-.975 13.245 13.245 0 01-2.003-.678z"
      />
    </svg>
  );
}

/** Generic model fallback for custom/unknown providers: cyan-indigo silicon die. */
function ModelChipIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const grad = `la-chip-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-model-chip ${className}`)} {...props}>
      <defs>
        <linearGradient id={grad} x1="5" y1="5" x2="19" y2="19" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#06B6D4" />
          <stop offset="100%" stopColor="#4F46E5" />
        </linearGradient>
      </defs>
      <path
        d="M9.4 2.8v2.7M14.6 2.8v2.7M9.4 18.5v2.7M14.6 18.5v2.7M2.8 9.4h2.7M2.8 14.6h2.7M18.5 9.4h2.7M18.5 14.6h2.7"
        stroke="#6366F1"
        strokeOpacity="0.8"
        strokeWidth="1.55"
      />
      <rect
        x="5.8"
        y="5.8"
        width="12.4"
        height="12.4"
        rx="2.75"
        fill="#6366F1"
        fillOpacity="0.14"
        stroke={`url(#${grad})`}
        strokeWidth="1.65"
      />
      <rect x="9.25" y="9.25" width="5.5" height="5.5" rx="1.2" fill={`url(#${grad})`} />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Permission / execution modes (vibrant semantic studio color hierarchy)
// ---------------------------------------------------------------------------

/** Manual / ask before risky actions: emerald-teal security shield with check gate. */
function ModeManualIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const shieldId = `la-manual-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-mode-manual ${className}`)} {...props}>
      <defs>
        <linearGradient id={shieldId} x1="4" y1="3" x2="20" y2="21" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#10B981" />
          <stop offset="100%" stopColor="#047857" />
        </linearGradient>
      </defs>
      <path
        d="M12 2.4 4.3 5.35v5.95c0 4.95 3.25 9.1 7.7 10.45 4.45-1.35 7.7-5.5 7.7-10.45V5.35L12 2.4Z"
        fill="#10B981"
        fillOpacity="0.16"
        stroke={`url(#${shieldId})`}
        strokeWidth="1.65"
      />
      <path
        d="M12 4.65 6.45 6.8v4.45c0 3.7 2.3 6.9 5.55 8.15 3.25-1.25 5.55-4.45 5.55-8.15V6.8L12 4.65Z"
        fill="#34D399"
        fillOpacity="0.14"
        stroke="#10B981"
        strokeOpacity="0.35"
        strokeWidth="1.05"
      />
      <path d="m8.85 12 2.25 2.3 4.25-4.55" stroke="#059669" strokeWidth="2.05" />
    </svg>
  );
}

/** Plan mode: sapphire-indigo architectural blueprint with amber-gold drafting star. */
function ModePlanIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const sheetId = `la-plan-${uid}`;
  const starId = `la-plan-star-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-mode-plan ${className}`)} {...props}>
      <defs>
        <linearGradient id={sheetId} x1="3.5" y1="3" x2="20" y2="21" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#3B82F6" />
          <stop offset="100%" stopColor="#6366F1" />
        </linearGradient>
        <linearGradient id={starId} x1="15.5" y1="2.8" x2="21" y2="8.4" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FBBF24" />
          <stop offset="100%" stopColor="#F97316" />
        </linearGradient>
      </defs>
      <path
        d="M13.6 3.1H6.6A2.85 2.85 0 0 0 3.75 5.95v12.1A2.85 2.85 0 0 0 6.6 20.9h10.8a2.85 2.85 0 0 0 2.85-2.85v-7.4"
        fill="#3B82F6"
        fillOpacity="0.14"
        stroke={`url(#${sheetId})`}
        strokeWidth="1.65"
      />
      <path d="M7.65 9.6v5.5" stroke="#6366F1" strokeOpacity="0.45" strokeWidth="1.2" />
      <circle cx="7.65" cy="8.1" r="1.45" fill="#2563EB" />
      <circle cx="7.65" cy="12.35" r="1.45" fill="#60A5FA" fillOpacity="0.45" stroke="#3B82F6" strokeWidth="1.25" />
      <circle cx="7.65" cy="16.6" r="1.35" stroke="#6366F1" strokeWidth="1.3" />
      <path d="M11 8.1h3.8M11 12.35h5.7M11 16.6h4.2" stroke={`url(#${sheetId})`} strokeWidth="1.6" />
      <path
        d="M18.1 2.75c.3 1.7 1.15 2.55 2.85 2.85-1.7.3-2.55 1.15-2.85 2.85-.3-1.7-1.15-2.55-2.85-2.85 1.7-.3 2.55-1.15 2.85-2.85Z"
        fill={`url(#${starId})`}
      />
    </svg>
  );
}

/** Full Access: flame-amber & vermilion execution brackets with glowing golden bolt. */
function ModeFullAccessIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const frameId = `la-full-frame-${uid}`;
  const boltId = `la-full-bolt-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-mode-full ${className}`)} {...props}>
      <defs>
        <linearGradient id={frameId} x1="3" y1="3" x2="21" y2="21" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#F97316" />
          <stop offset="100%" stopColor="#DC2626" />
        </linearGradient>
        <linearGradient id={boltId} x1="9" y1="6" x2="15" y2="18" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FBBF24" />
          <stop offset="100%" stopColor="#EA580C" />
        </linearGradient>
      </defs>
      <path
        d="M8.5 3.3h7l5.2 5.2v7l-5.2 5.2h-7l-5.2-5.2v-7l5.2-5.2Z"
        fill="#F97316"
        fillOpacity="0.14"
        stroke="#F97316"
        strokeOpacity="0.32"
        strokeWidth="1.05"
      />
      <path d="M8.2 3.3 3.3 8.2v7.6l4.9 4.9" stroke={`url(#${frameId})`} strokeWidth="1.75" />
      <path d="m15.8 3.3 4.9 4.9v7.6l-4.9 4.9" stroke={`url(#${frameId})`} strokeWidth="1.75" />
      <path
        d="M13.15 5.95 8.15 12.9h3.65l-.95 5.15 5-6.95h-3.65l.95-5.15Z"
        fill={`url(#${boltId})`}
        stroke="#EA580C"
        strokeWidth="1.2"
      />
      <circle cx="12" cy="3.3" r="1" fill="#F59E0B" />
      <circle cx="12" cy="20.7" r="1" fill="#DC2626" />
    </svg>
  );
}

/** Auto-edit / workspace-write: violet-indigo sculpted nib over warm baseline. */
function ModeAutoEditIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const nibId = `la-edit-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-mode-edit ${className}`)} {...props}>
      <defs>
        <linearGradient id={nibId} x1="5" y1="4" x2="20" y2="19" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#8B5CF6" />
          <stop offset="100%" stopColor="#4F46E5" />
        </linearGradient>
      </defs>
      <path d="M3.8 20.1h16.4" stroke="#8B5CF6" strokeOpacity="0.45" strokeWidth="1.5" />
      <path
        d="M15.4 3.8 20.2 8.6 10.6 18.2 4.8 19.2l1-5.8L15.4 3.8Z"
        fill="#8B5CF6"
        fillOpacity="0.18"
        stroke={`url(#${nibId})`}
        strokeWidth="1.65"
      />
      <path d="m13 6.2 4.8 4.8" stroke="#6366F1" strokeWidth="1.45" />
      <circle cx="8.7" cy="15.3" r="1.05" fill="#F59E0B" />
    </svg>
  );
}

/** Read-only safety mode: sky-blue shield with cyan calibrated lens. */
function ModeReadOnlyIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const shieldId = `la-ro-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-mode-readonly ${className}`)} {...props}>
      <defs>
        <linearGradient id={shieldId} x1="4" y1="3" x2="20" y2="21" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#0EA5E9" />
          <stop offset="100%" stopColor="#2563EB" />
        </linearGradient>
      </defs>
      <path
        d="M12 2.5 4.4 5.4v5.85c0 4.85 3.2 8.95 7.6 10.35 4.4-1.4 7.6-5.5 7.6-10.35V5.4L12 2.5Z"
        fill="#0EA5E9"
        fillOpacity="0.15"
        stroke={`url(#${shieldId})`}
        strokeWidth="1.65"
      />
      <path
        d="M7.3 11.7c1.15-1.85 2.8-2.8 4.7-2.8s3.55.95 4.7 2.8c-1.15 1.85-2.8 2.8-4.7 2.8s-3.55-.95-4.7-2.8Z"
        fill="#38BDF8"
        fillOpacity="0.24"
        stroke="#0284C7"
        strokeWidth="1.45"
      />
      <circle cx="12" cy="11.7" r="1.5" fill="#0284C7" />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Reasoning / thought depth (progressive color spectrum: Sky -> Cyan -> Indigo -> Amethyst-Rose)
// ---------------------------------------------------------------------------

/** Off / disabled reasoning (Tier 0): calm cool-blue dashed calibration ring. */
function ThoughtOffIconTwoTone({ size = 16, className = '', ...props }) {
  return (
    <svg {...baseSvgProps(size, `is-thought-off ${className}`)} {...props}>
      <circle
        cx="12"
        cy="12"
        r="7.8"
        fill="#60A5FA"
        fillOpacity="0.12"
        stroke="#64748B"
        strokeOpacity="0.7"
        strokeWidth="1.5"
        strokeDasharray="3.2 2.8"
      />
      <path d="M8.6 12h6.8" stroke="#3B82F6" strokeWidth="1.85" />
    </svg>
  );
}

/** Low / fast reasoning (Tier 1): fresh cyan-mint 2-node pulse constellation. */
function ThoughtLowIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const grad = `la-tlow-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-thought-low ${className}`)} {...props}>
      <defs>
        <linearGradient id={grad} x1="4" y1="6" x2="20" y2="18" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#06B6D4" />
          <stop offset="100%" stopColor="#10B981" />
        </linearGradient>
      </defs>
      <circle cx="12" cy="12" r="7.8" fill="#06B6D4" fillOpacity="0.13" stroke="#06B6D4" strokeOpacity="0.4" strokeWidth="1.2" />
      <path d="M4.2 12h3.3M16.5 12h3.3" stroke={`url(#${grad})`} strokeWidth="1.6" />
      <path
        d="M12 7.8 16.2 12 12 16.2 7.8 12 12 7.8Z"
        fill="#22D3EE"
        fillOpacity="0.34"
        stroke={`url(#${grad})`}
        strokeWidth="1.65"
      />
      <circle cx="3.6" cy="12" r="1.4" fill="#06B6D4" />
      <circle cx="20.4" cy="12" r="1.4" fill="#10B981" />
      <circle cx="12" cy="12" r="1.2" fill="#0891B2" />
    </svg>
  );
}

/** Medium / standard reasoning (Tier 2): sapphire-indigo 4-node cardinal constellation. */
function ThoughtMediumIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const grad = `la-tmed-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-thought-medium ${className}`)} {...props}>
      <defs>
        <linearGradient id={grad} x1="4" y1="4" x2="20" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#3B82F6" />
          <stop offset="100%" stopColor="#6366F1" />
        </linearGradient>
      </defs>
      <circle cx="12" cy="12" r="7.9" fill="#3B82F6" fillOpacity="0.13" stroke="#3B82F6" strokeOpacity="0.42" strokeWidth="1.25" />
      <path d="M12 4.1v3.2M12 16.7v3.2M4.1 12h3.2M16.7 12h3.2" stroke={`url(#${grad})`} strokeWidth="1.55" />
      <path
        d="M12 7.5 16.5 12 12 16.5 7.5 12 12 7.5Z"
        fill="#60A5FA"
        fillOpacity="0.34"
        stroke={`url(#${grad})`}
        strokeWidth="1.65"
      />
      <circle cx="12" cy="3.5" r="1.4" fill="#3B82F6" />
      <circle cx="12" cy="20.5" r="1.4" fill="#6366F1" />
      <circle cx="3.5" cy="12" r="1.4" fill="#2563EB" />
      <circle cx="20.5" cy="12" r="1.4" fill="#4F46E5" />
      <circle cx="12" cy="12" r="1.25" fill="#4F46E5" />
    </svg>
  );
}

/** High / deep reasoning (Tier 3): royal amethyst-magenta 6-node neural mandala with gold core. */
function ThoughtHighIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const grad = `la-thigh-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-thought-high ${className}`)} {...props}>
      <defs>
        <linearGradient id={grad} x1="4" y1="3.5" x2="20" y2="20.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#7C3AED" />
          <stop offset="55%" stopColor="#A855F7" />
          <stop offset="100%" stopColor="#EC4899" />
        </linearGradient>
      </defs>
      <circle cx="12" cy="12" r="8.1" fill="#A855F7" fillOpacity="0.14" stroke={`url(#${grad})`} strokeOpacity="0.52" strokeWidth="1.25" />
      <path
        d="M12 3.9v3.2M12 16.9v3.2M4.95 7.95l2.8 1.6M16.25 14.45l2.8 1.6M19.05 7.95l-2.8 1.6M7.75 14.45l-2.8 1.6"
        stroke={`url(#${grad})`}
        strokeWidth="1.5"
      />
      <path
        d="M12 7.2 16.2 12 12 16.8 7.8 12 12 7.2Z"
        fill="#C084FC"
        fillOpacity="0.36"
        stroke={`url(#${grad})`}
        strokeWidth="1.65"
      />
      <circle cx="12" cy="3.45" r="1.35" fill="#7C3AED" />
      <circle cx="12" cy="20.55" r="1.35" fill="#EC4899" />
      <circle cx="4.6" cy="7.75" r="1.3" fill="#8B5CF6" />
      <circle cx="19.4" cy="7.75" r="1.3" fill="#A855F7" />
      <circle cx="4.6" cy="16.25" r="1.3" fill="#C084FC" />
      <circle cx="19.4" cy="16.25" r="1.3" fill="#EC4899" />
      <circle cx="12" cy="12" r="1.35" fill="#F59E0B" />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Site tool permissions & local environment selectors (full color)
// ---------------------------------------------------------------------------

/** Site tools off: soft cool-blue globe with crisp coral-rose slash. */
function SiteAccessOffIconTwoTone({ size = 16, className = '', ...props }) {
  return (
    <svg {...baseSvgProps(size, `is-site-off ${className}`)} {...props}>
      <circle cx="12" cy="12" r="8.2" fill="#94A3B8" fillOpacity="0.16" stroke="#64748B" strokeOpacity="0.72" strokeWidth="1.55" />
      <path d="M5.4 9.5h5.2M13.6 14.5h5" stroke="#64748B" strokeOpacity="0.55" strokeWidth="1.25" />
      <path d="M4.6 4.6 19.4 19.4" stroke="#F43F5E" strokeWidth="1.9" />
    </svg>
  );
}

/** Site tools read-only: sky-blue browser portal with cyan observation lens. */
function SiteAccessReadIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const frameId = `la-sread-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-site-read ${className}`)} {...props}>
      <defs>
        <linearGradient id={frameId} x1="3" y1="4" x2="21" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#0EA5E9" />
          <stop offset="100%" stopColor="#2563EB" />
        </linearGradient>
      </defs>
      <rect
        x="3.1"
        y="4.2"
        width="17.8"
        height="15.6"
        rx="3.4"
        fill="#0EA5E9"
        fillOpacity="0.14"
        stroke={`url(#${frameId})`}
        strokeWidth="1.6"
      />
      <path d="M3.4 8.3h17.2" stroke="#0EA5E9" strokeOpacity="0.45" strokeWidth="1.15" />
      <circle cx="6.2" cy="6.25" r="0.8" fill="#F43F5E" />
      <circle cx="8.7" cy="6.25" r="0.8" fill="#F59E0B" />
      <circle cx="11.2" cy="6.25" r="0.8" fill="#10B981" />
      <path
        d="M7.15 14c1.25-1.85 2.9-2.75 4.85-2.75S15.6 12.15 16.85 14c-1.25 1.85-2.9 2.75-4.85 2.75S8.4 15.85 7.15 14Z"
        fill="#38BDF8"
        fillOpacity="0.3"
        stroke="#0284C7"
        strokeWidth="1.45"
      />
      <circle cx="12" cy="14" r="1.5" fill="#2563EB" />
    </svg>
  );
}

/** Site tools read+write: vibrant amber-coral portal with glowing golden edit spark. */
function SiteAccessWriteIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const frameId = `la-swrite-${uid}`;
  const starId = `la-swrite-star-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-site-write ${className}`)} {...props}>
      <defs>
        <linearGradient id={frameId} x1="3" y1="4" x2="21" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#F97316" />
          <stop offset="100%" stopColor="#EA580C" />
        </linearGradient>
        <linearGradient id={starId} x1="16" y1="3" x2="21" y2="8" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FDE047" />
          <stop offset="100%" stopColor="#F59E0B" />
        </linearGradient>
      </defs>
      <path
        d="M13.4 4.2H6.5A3.4 3.4 0 0 0 3.1 7.6v8.8a3.4 3.4 0 0 0 3.4 3.4h11a3.4 3.4 0 0 0 3.4-3.4v-5.7"
        fill="#F97316"
        fillOpacity="0.14"
        stroke={`url(#${frameId})`}
        strokeWidth="1.6"
      />
      <path d="M3.4 8.4h10.2" stroke="#F97316" strokeOpacity="0.45" strokeWidth="1.15" />
      <circle cx="6.2" cy="6.3" r="0.8" fill="#EF4444" />
      <circle cx="8.7" cy="6.3" r="0.8" fill="#F59E0B" />
      <path
        d="m8.2 15.6 5.95-5.95 2.2 2.2-5.95 5.95-2.65.45.45-2.65Z"
        fill="#FDBA74"
        fillOpacity="0.55"
        stroke="#EA580C"
        strokeWidth="1.45"
      />
      <path
        d="M18.6 3.1c.26 1.45 1 2.2 2.45 2.45-1.45.26-2.2 1-2.45 2.45-.26-1.45-1-2.2-2.45-2.45 1.45-.26 2.2-1 2.45-2.45Z"
        fill={`url(#${starId})`}
      />
    </svg>
  );
}

/** Paired local computer selector icon: sapphire workstation with emerald online pulse. */
function ComputerDeviceIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const grad = `la-dev-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-local-device ${className}`)} {...props}>
      <defs>
        <linearGradient id={grad} x1="3.5" y1="4" x2="20.5" y2="16" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#3B82F6" />
          <stop offset="100%" stopColor="#6366F1" />
        </linearGradient>
      </defs>
      <rect
        x="3.6"
        y="4.4"
        width="16.8"
        height="11.4"
        rx="2.3"
        fill="#3B82F6"
        fillOpacity="0.16"
        stroke={`url(#${grad})`}
        strokeWidth="1.6"
      />
      <path d="M2.4 18.8h19.2" stroke={`url(#${grad})`} strokeWidth="1.75" />
      <path d="M9.6 15.8v3M14.4 15.8v3" stroke="#6366F1" strokeOpacity="0.6" strokeWidth="1.35" />
      <circle cx="12" cy="10.1" r="1.7" fill="#10B981" />
    </svg>
  );
}

/** Local workspace folder selector icon: warm golden-amber studio folder matching StudioIcons. */
function WorkspaceFolderIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const backId = `la-fback-${uid}`;
  const frontId = `la-ffront-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-local-folder ${className}`)} {...props}>
      <defs>
        <linearGradient id={backId} x1="3" y1="4" x2="19" y2="11" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#D97706" />
          <stop offset="100%" stopColor="#F59E0B" />
        </linearGradient>
        <linearGradient id={frontId} x1="3" y1="8.5" x2="21" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FCD34D" />
          <stop offset="100%" stopColor="#F59E0B" />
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
        stroke="#D97706"
        strokeOpacity="0.38"
        strokeWidth="1.1"
      />
      <path d="M4.8 9.6H19.2" stroke="#FEF3C7" strokeOpacity="0.78" strokeWidth="1.15" />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// AI 导演 composer toolbar icons (vibrant full-color studio gradients)
// ---------------------------------------------------------------------------

/** AI 导演 normal model: emerald-sky faceted shield with luminous sparkle. */
function DirectorNormalModelIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const shieldId = `la-dir-norm-${uid}`;
  const starId = `la-dir-norm-star-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-director-normal ${className}`)} {...props}>
      <defs>
        <linearGradient id={shieldId} x1="4" y1="2.5" x2="20" y2="21.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#0EA5E9" />
          <stop offset="55%" stopColor="#10B981" />
          <stop offset="100%" stopColor="#059669" />
        </linearGradient>
        <linearGradient id={starId} x1="8.5" y1="7.5" x2="15.5" y2="15" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#34D399" />
          <stop offset="100%" stopColor="#0284C7" />
        </linearGradient>
      </defs>
      <path
        d="M12 2.4 4.4 5.3v5.9c0 4.9 3.25 9.05 7.6 10.4 4.35-1.35 7.6-5.5 7.6-10.4V5.3L12 2.4Z"
        fill="#10B981"
        fillOpacity="0.16"
        stroke={`url(#${shieldId})`}
        strokeWidth="1.65"
      />
      <path
        d="M12 7.35c.45 2.15 1.55 3.25 3.7 3.7-2.15.45-3.25 1.55-3.7 3.7-.45-2.15-1.55-3.25-3.7-3.7 2.15-.45 3.25-1.55 3.7-3.7Z"
        fill={`url(#${starId})`}
      />
    </svg>
  );
}

/** AI 导演 uncensored model: crimson-amber unlocked flame shield. */
function DirectorUncensoredModelIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const shieldId = `la-dir-unc-${uid}`;
  const flameId = `la-dir-unc-flame-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-director-uncensored ${className}`)} {...props}>
      <defs>
        <linearGradient id={shieldId} x1="4" y1="2.5" x2="20" y2="21.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#F43F5E" />
          <stop offset="55%" stopColor="#EA580C" />
          <stop offset="100%" stopColor="#B91C1C" />
        </linearGradient>
        <linearGradient id={flameId} x1="12" y1="7" x2="12" y2="16.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FDE047" />
          <stop offset="60%" stopColor="#F97316" />
          <stop offset="100%" stopColor="#E11D48" />
        </linearGradient>
      </defs>
      <path
        d="M12 2.4 4.4 5.3v5.9c0 4.9 3.25 9.05 7.6 10.4 4.35-1.35 7.6-5.5 7.6-10.4V5.3L12 2.4Z"
        fill="#F43F5E"
        fillOpacity="0.16"
        stroke={`url(#${shieldId})`}
        strokeWidth="1.65"
      />
      <path
        d="M12.45 7.1c.6 1.85 2.45 2.85 2.45 5.05a3.1 3.1 0 0 1-6.2 0c0-1.45.75-2.65 1.85-3.55.1.95.65 1.5 1.35 1.5-.3-1.15.05-2.2.55-3Z"
        fill={`url(#${flameId})`}
      />
    </svg>
  );
}

/** AI 导演 preset storyboard mode: indigo-violet cinema clapperboard with gold accent. */
function DirectorPresetVideoIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const boardId = `la-dir-preset-${uid}`;
  const slateId = `la-dir-slate-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-director-preset ${className}`)} {...props}>
      <defs>
        <linearGradient id={boardId} x1="3.5" y1="4" x2="20.5" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#6366F1" />
          <stop offset="100%" stopColor="#7C3AED" />
        </linearGradient>
        <linearGradient id={slateId} x1="4" y1="4" x2="20" y2="9.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#3B82F6" />
          <stop offset="100%" stopColor="#8B5CF6" />
        </linearGradient>
      </defs>
      <rect
        x="3.4"
        y="4.4"
        width="17.2"
        height="15.2"
        rx="3"
        fill="#6366F1"
        fillOpacity="0.15"
        stroke={`url(#${boardId})`}
        strokeWidth="1.6"
      />
      <path d="M3.7 9.4h16.6" stroke={`url(#${slateId})`} strokeWidth="1.45" />
      <path d="m7.6 4.6 1.7 4.6M13.2 4.6l1.7 4.6" stroke="#8B5CF6" strokeWidth="1.5" />
      <path d="m10.4 12.1 4.6 2.55-4.6 2.55v-5.1Z" fill="#F59E0B" stroke="#EA580C" strokeWidth="1.05" />
    </svg>
  );
}

/** AI 导演 first/last keyframes mode: warm coral-amber paired frames with motion arrow. */
function DirectorFramesVideoIconTwoTone({ size = 16, className = '', ...props }) {
  const uid = useId().replace(/:/g, '');
  const leftId = `la-dir-fl-${uid}`;
  const rightId = `la-dir-fr-${uid}`;
  return (
    <svg {...baseSvgProps(size, `is-director-frames ${className}`)} {...props}>
      <defs>
        <linearGradient id={leftId} x1="2.8" y1="5" x2="10.8" y2="18.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#F59E0B" />
          <stop offset="100%" stopColor="#EA580C" />
        </linearGradient>
        <linearGradient id={rightId} x1="13.2" y1="5" x2="21.2" y2="18.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#EC4899" />
          <stop offset="100%" stopColor="#8B5CF6" />
        </linearGradient>
      </defs>
      <rect
        x="2.8"
        y="5.3"
        width="7.6"
        height="13.4"
        rx="2"
        fill="#F59E0B"
        fillOpacity="0.18"
        stroke={`url(#${leftId})`}
        strokeWidth="1.55"
      />
      <rect
        x="13.6"
        y="5.3"
        width="7.6"
        height="13.4"
        rx="2"
        fill="#EC4899"
        fillOpacity="0.18"
        stroke={`url(#${rightId})`}
        strokeWidth="1.55"
      />
      <circle cx="6.6" cy="9.4" r="1.25" fill="#F59E0B" />
      <circle cx="17.4" cy="9.4" r="1.25" fill="#EC4899" />
      <path d="M9.6 12h4.8m-1.7-1.8 1.85 1.8-1.85 1.8" stroke="#D97706" strokeWidth="1.6" />
    </svg>
  );
}

export function ModelChipIcon(props) {
  return <AdaptiveIcon twoTone={ModelChipIconTwoTone} line={Box} base="local-agent-custom-icon" {...props} />;
}

export function ModeManualIcon(props) {
  return <AdaptiveIcon twoTone={ModeManualIconTwoTone} line={Hand} base="local-agent-custom-icon" {...props} />;
}

export function ModePlanIcon(props) {
  return <AdaptiveIcon twoTone={ModePlanIconTwoTone} line={ListChecks} base="local-agent-custom-icon" {...props} />;
}

export function ModeFullAccessIcon(props) {
  return <AdaptiveIcon twoTone={ModeFullAccessIconTwoTone} line={Zap} base="local-agent-custom-icon" {...props} />;
}

export function ModeAutoEditIcon(props) {
  return <AdaptiveIcon twoTone={ModeAutoEditIconTwoTone} line={PenLine} base="local-agent-custom-icon" {...props} />;
}

export function ModeReadOnlyIcon(props) {
  return <AdaptiveIcon twoTone={ModeReadOnlyIconTwoTone} line={Eye} base="local-agent-custom-icon" {...props} />;
}

export function ThoughtOffIcon(props) {
  return <AdaptiveIcon twoTone={ThoughtOffIconTwoTone} line={CircleOff} base="local-agent-custom-icon" {...props} />;
}

export function ThoughtLowIcon(props) {
  return <AdaptiveIcon twoTone={ThoughtLowIconTwoTone} line={SignalLow} base="local-agent-custom-icon" {...props} />;
}

export function ThoughtMediumIcon(props) {
  return <AdaptiveIcon twoTone={ThoughtMediumIconTwoTone} line={SignalMedium} base="local-agent-custom-icon" {...props} />;
}

export function ThoughtHighIcon(props) {
  return <AdaptiveIcon twoTone={ThoughtHighIconTwoTone} line={SignalHigh} base="local-agent-custom-icon" {...props} />;
}

export function SiteAccessOffIcon(props) {
  return <AdaptiveIcon twoTone={SiteAccessOffIconTwoTone} line={GlobeLock} base="local-agent-custom-icon" {...props} />;
}

export function SiteAccessReadIcon(props) {
  return <AdaptiveIcon twoTone={SiteAccessReadIconTwoTone} line={Globe} base="local-agent-custom-icon" {...props} />;
}

export function SiteAccessWriteIcon(props) {
  return <AdaptiveIcon twoTone={SiteAccessWriteIconTwoTone} line={FilePenLine} base="local-agent-custom-icon" {...props} />;
}

export function ComputerDeviceIcon(props) {
  return <AdaptiveIcon twoTone={ComputerDeviceIconTwoTone} line={Laptop} base="local-agent-custom-icon" {...props} />;
}

export function WorkspaceFolderIcon(props) {
  return <AdaptiveIcon twoTone={WorkspaceFolderIconTwoTone} line={Folder} base="local-agent-custom-icon" {...props} />;
}

export function DirectorNormalModelIcon(props) {
  return <AdaptiveIcon twoTone={DirectorNormalModelIconTwoTone} line={ShieldCheck} base="local-agent-custom-icon" {...props} />;
}

export function DirectorUncensoredModelIcon(props) {
  return <AdaptiveIcon twoTone={DirectorUncensoredModelIconTwoTone} line={ShieldOff} base="local-agent-custom-icon" {...props} />;
}

export function DirectorPresetVideoIcon(props) {
  return <AdaptiveIcon twoTone={DirectorPresetVideoIconTwoTone} line={Clapperboard} base="local-agent-custom-icon" {...props} />;
}

export function DirectorFramesVideoIcon(props) {
  return <AdaptiveIcon twoTone={DirectorFramesVideoIconTwoTone} line={GalleryHorizontal} base="local-agent-custom-icon" {...props} />;
}
