import useCountUp from '../hooks/useCountUp';
import { formatNumber } from '../utils/formatters';

/** A formatted number that rolls to each new value (see useCountUp). */
export default function CountUpNumber({ value, fallback = '0', duration }) {
  return formatNumber(useCountUp(value, duration), fallback);
}
