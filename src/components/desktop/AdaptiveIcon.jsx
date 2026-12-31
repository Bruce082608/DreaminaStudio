import { isNativeDesktop } from '../../utils/desktopBridge';

/**
 * A shared two-tone icon that becomes a plain outline in the desktop client,
 * where every icon is a thin line in the colour of its text. The website and
 * the phone apps keep the two-tone drawing.
 */
export default function AdaptiveIcon({ twoTone: TwoToneIcon, line: LineIcon, base, size, className = '', ...props }) {
  if (!isNativeDesktop()) return <TwoToneIcon size={size} className={className} {...props} />;
  return (
    <LineIcon
      aria-hidden="true"
      className={`${base} is-line ${className}`.trim()}
      size={size ?? 16}
      strokeWidth={1.75}
      {...props}
    />
  );
}
