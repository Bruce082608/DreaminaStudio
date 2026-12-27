import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Music, Plus, Trash2 } from 'lucide-react';
import usePresence from '../../hooks/usePresence';
import { placePopoverWithinViewport } from '../../utils/popoverPlacement';

/**
 * Desktop composer reference trigger pill + floating popover:
 * keeps the composer compact after files are added, showing only the count
 * on the toolbar trigger and opening a popover on click to inspect or add more.
 */
export default function DesktopReferencePicker({
  referenceKinds,
  references,
  imageRefs,
  resolvedImageRoles,
  taskType,
  isMultimodal,
  isMultiframe,
  runLocked,
  acceptMap,
  onUpload,
  onRemove,
  onMove,
  onUpdateRole,
  onRetryUpload,
}) {
  const [openKind, setOpenKind] = useState(null);
  const [renderedKind, setRenderedKind] = useState(null);
  const rootRef = useRef(null);
  const popoverRef = useRef(null);
  const triggerRefs = useRef({});
  const fileInputRefs = useRef({});

  const activeKindInfo = openKind
    ? referenceKinds.find((item) => item.kind === openKind && item.count > 0) || null
    : null;
  const isOpen = Boolean(activeKindInfo);
  const popover = usePresence(isOpen, popoverRef);
  const displayKindInfo = activeKindInfo
    || (renderedKind ? referenceKinds.find((item) => item.kind === renderedKind) || null : null);
  const popoverItems = displayKindInfo
    ? references.filter((item) => item.mediaKind === displayKindInfo.kind)
    : [];

  useLayoutEffect(() => {
    if (!isOpen || !activeKindInfo) return undefined;
    const menuEl = popoverRef.current;
    const triggerEl = triggerRefs.current[activeKindInfo.kind];
    if (!menuEl || !triggerEl) return undefined;
    const placePopover = () => {
      placePopoverWithinViewport(menuEl, triggerEl, {
        align: 'start',
        scrollSelector: '.dt-ref-popover-list',
      });
    };
    placePopover();
    window.addEventListener('resize', placePopover);
    window.addEventListener('scroll', placePopover, { passive: true });
    return () => {
      window.removeEventListener('resize', placePopover);
      window.removeEventListener('scroll', placePopover);
    };
  }, [isOpen, activeKindInfo, popoverItems.length]);

  useEffect(() => {
    if (!isOpen) return undefined;
    const handlePointerDown = (event) => {
      if (!rootRef.current?.contains(event.target)) {
        setOpenKind(null);
      }
    };
    const handleEscape = (event) => {
      if (event.key !== 'Escape') return;
      const triggerEl = activeKindInfo ? triggerRefs.current[activeKindInfo.kind] : null;
      setOpenKind(null);
      triggerEl?.focus();
    };
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [isOpen, activeKindInfo]);

  return (
    <div className="dt-ref-picker" ref={rootRef}>
      <div
        aria-label="参考素材"
        className={`single-toolbar-control single-reference-group ${runLocked ? 'is-disabled' : ''}`}
        role="group"
      >
        {referenceKinds.map(({ kind, label, icon: Icon, count, max }) => {
          const hasItems = count > 0;
          const isActive = activeKindInfo?.kind === kind;
          const hasError = references.some((item) => item.mediaKind === kind && item.uploadStatus === 'error');
          return (
            <button
              key={kind}
              ref={(el) => { triggerRefs.current[kind] = el; }}
              type="button"
              className={`single-reference-trigger${hasItems ? ' has-items' : ''}${hasError ? ' has-error' : ''}${isActive ? ' is-open' : ''}`}
              aria-label={hasItems ? `参考${label}，已添加 ${count} 个，点击查看或继续添加` : `添加参考${label}，最多 ${max} 个`}
              aria-expanded={hasItems ? isActive : undefined}
              aria-haspopup={hasItems ? 'dialog' : undefined}
              disabled={runLocked && !hasItems}
              title={hasItems ? `查看已添加的参考${label}（${count}/${max}）` : `添加参考${label}（最多 ${max} 个）`}
              onClick={() => {
                if (!hasItems) {
                  fileInputRefs.current[kind]?.click();
                  return;
                }
                if (isActive) {
                  setOpenKind(null);
                } else {
                  setRenderedKind(kind);
                  setOpenKind(kind);
                }
              }}
            >
              <Icon className="single-dropdown-trigger-icon" size={18} />
              <span>{hasItems ? label : `添加${label}`}</span>
              <strong>{count}/{max}</strong>
            </button>
          );
        })}
      </div>

      {referenceKinds.map(({ kind, label, count, max }) => (
        <input
          key={kind}
          ref={(el) => { fileInputRefs.current[kind] = el; }}
          accept={acceptMap[kind]}
          aria-label={`添加参考${label}，已添加 ${count} 个，最多 ${max} 个`}
          disabled={runLocked}
          hidden
          multiple={max > 1}
          onChange={(event) => onUpload(event, kind)}
          type="file"
        />
      ))}

      {popover.rendered && displayKindInfo ? (
        <div
          ref={popoverRef}
          className="single-dropdown-menu dt-ref-popover align-start"
          role="dialog"
          aria-label={`已添加的参考${displayKindInfo.label}`}
          data-state={popover.state}
          inert={popover.closing || undefined}
        >
          <header className="dt-ref-popover-head">
            <div className="dt-ref-popover-title">
              <strong>参考{displayKindInfo.label}</strong>
              <span>{displayKindInfo.count}/{displayKindInfo.max}</span>
            </div>
            <button
              type="button"
              className="dt-ref-popover-add"
              disabled={runLocked || displayKindInfo.count >= displayKindInfo.max}
              onClick={() => fileInputRefs.current[displayKindInfo.kind]?.click()}
            >
              <Plus size={13} aria-hidden="true" />
              <span>继续添加</span>
            </button>
          </header>

          <div className="dt-ref-popover-list">
            {popoverItems.map((item) => {
              const imageOrder = item.mediaKind === 'image'
                ? imageRefs.findIndex((image) => image.id === item.id)
                : -1;
              const orderBadge = item.mediaKind === 'image' && taskType === 'frames2video'
                ? (imageOrder === 0 ? '首帧' : '尾帧')
                : item.mediaKind === 'image' && isMultiframe
                  ? `图 ${imageOrder + 1}`
                  : '';
              const canReorder = item.mediaKind === 'image'
                && (taskType === 'frames2video' || isMultiframe)
                && imageRefs.length > 1;
              const stateLabel = item.uploadStatus && !item.uploadId
                ? { queued: '等待上传', uploading: '上传中', error: item.uploadError || '上传失败' }[item.uploadStatus]
                : item.uploadId
                  ? '已上传'
                  : '';
              return (
                <div className={`dt-ref-item media-${item.mediaKind}`} key={item.id}>
                  <span className="dt-ref-item-thumb">
                    {item.mediaKind === 'image' ? (
                      <img src={item.url} alt={item.name} />
                    ) : item.mediaKind === 'video' ? (
                      <video muted playsInline preload="metadata" src={item.url} />
                    ) : (
                      <span className="dt-ref-item-icon"><Music size={16} /></span>
                    )}
                    {orderBadge ? <span className="dt-ref-item-order">{orderBadge}</span> : null}
                  </span>

                  <div className="dt-ref-item-body">
                    {isMultimodal && item.mediaKind === 'image' ? (
                      <input
                        className="dt-ref-item-role"
                        aria-label={`${item.name}的名称`}
                        type="text"
                        value={item.roleName}
                        onChange={(event) => onUpdateRole(item.id, event.target.value)}
                        placeholder={resolvedImageRoles[imageOrder] || '名称'}
                        title={`名称（选填），留空默认使用「${resolvedImageRoles[imageOrder] || `图${imageOrder + 1}`}」`}
                        disabled={runLocked}
                        maxLength={24}
                      />
                    ) : (
                      <em className="dt-ref-item-name" title={item.name}>{item.name}</em>
                    )}
                    {stateLabel ? (
                      <span className={`dt-ref-item-state${item.uploadStatus === 'error' ? ' is-error' : ''}`} role="status" title={item.uploadError || ''}>
                        {stateLabel}
                        {item.uploadStatus === 'error' ? (
                          <button type="button" disabled={runLocked} onClick={() => onRetryUpload(item)}>重试</button>
                        ) : null}
                      </span>
                    ) : null}
                  </div>

                  {canReorder ? (
                    <span className="single-reference-move">
                      <button
                        aria-label={`将${item.name}前移`}
                        disabled={runLocked || imageOrder === 0}
                        onClick={() => onMove(item.id, -1)}
                        type="button"
                      >
                        <ChevronLeft size={13} />
                      </button>
                      <button
                        aria-label={`将${item.name}后移`}
                        disabled={runLocked || imageOrder === imageRefs.length - 1}
                        onClick={() => onMove(item.id, 1)}
                        type="button"
                      >
                        <ChevronRight size={13} />
                      </button>
                    </span>
                  ) : null}

                  <button
                    aria-label={`移除${item.name}`}
                    className="dt-ref-item-remove"
                    onClick={() => onRemove(item.id)}
                    disabled={runLocked}
                    title="移除参考素材"
                    type="button"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}
