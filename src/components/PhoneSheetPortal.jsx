import { createPortal } from 'react-dom';
import useMediaQuery from '../hooks/useMediaQuery';
import { PHONE_QUERY } from '../utils/mobileNav';

/**
 * Phone bottom sheets open inside cards and sticky bars that create stacking
 * contexts, which would leave them under the header and the bottom tab bar.
 * On phones the sheet moves to the workspace shell; elsewhere it stays in place.
 */
export default function PhoneSheetPortal({ children }) {
  const isPhone = useMediaQuery(PHONE_QUERY);
  const host = isPhone ? document.querySelector('.workspace-shell') : null;
  return host ? createPortal(<div className="phone-sheet-layer">{children}</div>, host) : children;
}
