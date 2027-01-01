import { Fragment, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { ArrowUpRight, FileVideo, Loader2, Pencil, Search, X } from 'lucide-react';
import { apiBlobRequest, apiRequest } from '../../utils/api';
import { backendKey } from '../../utils/desktopSession';
import useUploads from '../../hooks/useUploads';
import { createUploadKey } from '../../utils/uploads';
import { formatUserError } from '../../utils/userErrors';
import { StudioInspirationIcon } from '../StudioIcons';
import DirectorBriefEditor from './DirectorBriefEditor';
import { motionReduced } from '../../utils/motionPreference';
import { isAdminRole } from '../../utils/roles';
import '../../styles/inspiration.css';

const statuses = { queued: '等待拆解', running: '正在拆解', completed: '已完成', failed: '拆解失败' };
const stages = { resolving: '正在读取视频链接', downloading: '正在下载参考视频', extracting: '正在提取画面和对白素材', transcribing: '正在识别对白', writing: '正在生成拆解报告' };
const speechNotes = {
  embedded: '对白基于视频内嵌字幕。',
  provided: '对白基于你填写的字幕稿。',
  asr: '对白按音频片段对齐，时间为估计范围。',
};
const pending = (item) => item?.status === 'queued' || item?.status === 'running';
const REFRESH_MS = 24 * 60 * 60 * 1000;
const MAX_DIRECTION_LENGTH = 200;
const MAX_SOURCE_LENGTH = 4000;

function readFollowing(key) {
  try { return localStorage.getItem(key) || ''; } catch { return ''; }
}

function timecode(seconds) {
  const whole = Math.floor(seconds);
  return `${String(Math.floor(whole / 60)).padStart(2, '0')}:${String(whole % 60).padStart(2, '0')}`;
}

function formatBrief(item, idea, { direction, characters, notes }) {
  const highlights = item.report.insights.slice(0, 2).map((insight) => [
    Number.isFinite(insight.at) ? timecode(insight.at) : '',
    insight.observation.slice(0, 120),
    insight.hypothesis.slice(0, 140),
  ].filter(Boolean).join(' · '));
  return [
    item.theme === 'general'
      ? '根据这份灵感简报，设计原创短片的制作方案。按创作方向和补充要求安排题材、时长和出镜对象，重新设计镜头和结尾。'
      : '根据这份灵感简报，设计一条约 60 秒的原创《绝区零》小剧场制作方案。借用叙事手法，重新设计台词、镜头和结尾。以简报的出演角色、创作方向和补充要求为准。',
    characters && `出演角色\n${characters}`,
    direction && `创作方向\n${direction}`,
    notes && `补充要求\n${notes}`,
    `选题：${idea.title}\n新设定：${idea.premise}\n前 3 秒：${idea.opening}\n中段互动：${idea.interaction}\n收尾：${idea.ending}\n借鉴手法：${idea.borrow}`,
    `参考洞察（可能的吸引力）\n${highlights.join('\n')}`,
    item.sourceUrl && `参考来源：${item.sourceUrl}`,
  ].filter(Boolean).join('\n\n');
}

function ReportView({ item, token, draft, upload, showIdeas, updateDraft, onLibraryChange, onHandoff }) {
  const editorId = useId();
  const [media, setMedia] = useState('');
  const [mediaError, setMediaError] = useState('');
  const [loading, setLoading] = useState(false);
  const video = useRef(null);
  const request = useRef(null);
  const desiredTime = useRef(0);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => () => { if (media) URL.revokeObjectURL(media); }, [media]);
  useEffect(() => { if (showIdeas) video.current?.pause(); }, [showIdeas]);

  async function seek(seconds) {
    if (!item.referenceId) return;
    desiredTime.current = seconds;
    if (video.current?.readyState >= 1) {
      video.current.currentTime = seconds;
      return;
    }
    if (request.current || media) return;
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setMediaError('');
    try {
      const blob = await apiBlobRequest(`/agent/uploads/${encodeURIComponent(item.referenceId)}`, {
        authToken: token, signal: controller.signal, requestPolicy: { timeoutMs: 90000, requestLabel: '加载原片' },
      });
      if (!controller.signal.aborted) setMedia(URL.createObjectURL(blob));
    } catch (error) {
      if (!controller.signal.aborted) setMediaError(error.status === 404 ? '原视频已被素材清理，时间轴仍可阅读。' : formatUserError(error.message));
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  if (pending(item)) return <div className="inspiration-empty" role="status"><Loader2 className="spin" size={20} />{stages[item.stage] || statuses[item.status]}。可以先收起找灵感，稍后回来查看。</div>;
  if (item.status === 'failed') return <p className="inspiration-error" role="alert">{item.error || '拆解失败，请重新提交。'}</p>;
  const report = item.report;
  if (!report) return null;
  let coverage = '字幕稿拆解';
  if (report.coverage === 'link_page') coverage = '链接网页资料';
  if (report.coverage === 'link_transcript') coverage = '链接字幕拆解';
  if (report.coverage === 'sampled_video') coverage = `DeepSeek 关键帧拆解 · ${timecode(report.duration)}`;
  if (report.coverage === 'video') coverage = `${report.hasAudio ? '音画拆解' : '画面拆解 · 无音轨'} · ${timecode(report.duration)}`;
  if (report.sourceDownloaded) coverage = `已下载原片 · ${coverage}`;
  return (
    <article className="inspiration-report">
      <header>
        <div className="inspiration-report-meta">
          <small>{coverage}</small>
          {item.sourceUrl ? <a href={item.sourceUrl} target="_blank" rel="noreferrer">打开来源 <ArrowUpRight size={14} /></a> : null}
        </div>
        <h3>{report.title}</h3>
        <p>{report.summary}</p>
        {report.coverage === 'link_page' ? <p className="inspiration-note">本次从链接读到了网页标题或简介，可以据此生成灵感。原片时间轴需取得音画或字幕。</p> : null}
        {report.warnings?.map((warning) => <p className="inspiration-note" key={warning}>{warning}</p>)}
      </header>
      <div className="inspiration-analysis" hidden={showIdeas}>
        {report.timeline.length ? (
          <section className="inspiration-report-section">
            <div className="inspiration-section-heading">
              <h4>回推剧本</h4>
              {item.referenceId && !media ? <button type="button" className="inspiration-button" onClick={() => seek(0)} disabled={loading}>预览原片</button> : null}
            </div>
            {report.coverage === 'sampled_video' ? <p className="inspiration-note">画面来自关键帧，镜头间的动作和对白请对照原片核验。{speechNotes[report.speechSource] || (!report.hasAudio ? '原片没有音轨。' : '')}</p> : null}
            {media ? <video ref={video} src={media} controls playsInline preload="metadata" aria-label="参考视频预览" onLoadedMetadata={() => { video.current.currentTime = desiredTime.current; }} /> : null}
            {loading ? <p role="status" className="inspiration-note">正在加载原片…</p> : null}
            {mediaError ? <p role="status" className="inspiration-note">{mediaError}</p> : null}
            <ol className="inspiration-timeline">
              {report.timeline.map((part, index) => (
                <li key={`${part.start}-${index}`}>
                  <div className="inspiration-interval">
                    {item.referenceId ? <button type="button" className="inspiration-time" onClick={() => seek(part.start)} aria-label={`跳到 ${timecode(part.start)}`}>{timecode(part.start)}</button> : <time>{timecode(part.start)}</time>}
                    <small aria-label={`结束于 ${timecode(part.end)}`}>至 {timecode(part.end)}</small>
                  </div>
                  <div><p>{part.beat}</p>
                    {part.dialogue ? <p className="inspiration-note">对白 · {part.dialogue}</p> : null}
                    {part.screenText ? <p className="inspiration-note">画面文字 · {part.screenText}</p> : null}
                    {part.uncertainty ? <p className="inspiration-note">待核对 · {part.uncertainty}</p> : null}
                  </div>
                </li>
              ))}
            </ol>
          </section>
        ) : null}
        <section className="inspiration-report-section">
          <h4>观众可能喜欢什么</h4>
          <p className="inspiration-note">{report.audienceBasis === 'user_notes' ? '结合你提供的反馈做推断。' : '内容推断 · 暂无评论、弹幕或留存数据。'}</p>
          {item.audienceNotes ? <details className="inspiration-notes"><summary>查看提供的互动资料</summary><p>{item.audienceNotes}</p></details> : null}
          <ul className="inspiration-insights">
            {report.insights.map((insight, index) => (
              <li key={index}>
                <strong>{Number.isFinite(insight.at) ? `${timecode(insight.at)} · ` : ''}{insight.observation}</strong>
                <p>{insight.hypothesis}</p>
                {insight.audienceEvidence ? <p className="inspiration-note">反馈 · {insight.audienceEvidence}</p> : null}
              </li>
            ))}
          </ul>
        </section>
      </div>
      {showIdeas ? <div className="inspiration-ideas">
        {report.ideas.map((idea, index) => {
          const selected = index === draft.ideaIndex;
          const slotId = `${editorId}-${index}`;
          return <Fragment key={`${idea.title}-${index}`}>
            <div className="inspiration-idea" data-selected={selected}>
              <strong>{idea.title}</strong>
              <p>{idea.premise}</p>
              <dl>
                <div><dt>开场</dt><dd>{idea.opening}</dd></div>
                <div><dt>互动</dt><dd>{idea.interaction}</dd></div>
                <div><dt>结尾</dt><dd>{idea.ending}</dd></div>
                <div><dt>借法</dt><dd>{idea.borrow}</dd></div>
              </dl>
              <button type="button" className="inspiration-button" aria-controls={slotId} aria-expanded={selected}
                onClick={() => updateDraft((current) => ({ ...current, ideaIndex: current.ideaIndex === index ? null : index }))}>
                <Pencil size={14} />{selected ? '收起制作简报' : '编辑制作简报'}
              </button>
            </div>
            <div id={slotId} className="inspiration-editor-slot" hidden={!selected}>
              {selected ? <DirectorBriefEditor
                item={item} idea={idea} draft={draft} token={token} upload={upload} onChange={updateDraft} onLibraryChange={onLibraryChange}
                onHandoff={(edited) => onHandoff(formatBrief(item, idea, edited), edited.references)}
              /> : null}
            </div>
          </Fragment>;
        })}
      </div> : null}
    </article>
  );
}

/**
 * 找灵感 sits inline at the top of the creation column, above the title and
 * composer. WorkspacePage opens and closes it inside a View Transition (motion.css,
 * studio-inspiration); while closed it stays mounted but hidden, keeping the form,
 * search and drafts.
 */
export default function InspirationPanel({ auth, open, onClose, onHandoff, onLibraryChange }) {
  const titleId = useId();
  const heading = useRef(null);
  const linkInput = useRef(null);
  const fileInput = useRef(null);
  const reportScroll = useRef(null);
  const token = auth?.token;
  const legacyFollowKey = backendKey(`dreamina_inspiration_following:${auth?.user?.id || ''}`);
  const themeKey = backendKey(`dreamina_inspiration_theme:${auth?.user?.id || ''}`);
  const { upload } = useUploads(token);
  const [config, setConfig] = useState(null);
  const [configError, setConfigError] = useState('');
  const [configRevision, setConfigRevision] = useState(0);
  const [theme, setTheme] = useState(() => readFollowing(themeKey) || (readFollowing(legacyFollowKey) ? 'zzz' : 'general'));
  const themesEnabled = config?.themes?.includes('general');
  const general = themesEnabled && theme === 'general';
  const followKey = theme === 'general' ? legacyFollowKey + ':general' : legacyFollowKey;
  const quota = config?.quota;
  const exhausted = quota?.remaining === 0;
  const [reports, setReports] = useState([]);
  const [item, setItem] = useState(null);
  const [activeId, setActiveId] = useState('');
  const [pane, setPane] = useState('sources');
  const [briefDrafts, setBriefDrafts] = useState({});
  const [following, setFollowing] = useState(() => readFollowing(followKey));
  const [query, setQuery] = useState(following);
  const keyword = query.trim() || (general ? '' : '新角色');
  const [searchResult, setSearchResult] = useState(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState('');
  const [serviceError, setServiceError] = useState('');
  const [reportError, setReportError] = useState('');
  const [reportRevision, setReportRevision] = useState(0);
  const [sourceUrl, setSourceUrl] = useState('');
  const [characters, setCharacters] = useState('');
  const [creativeDirection, setCreativeDirection] = useState('');
  const [file, setFile] = useState(null);
  const [manualUpload, setManualUpload] = useState(false);
  const [transcript, setTranscript] = useState('');
  const [audienceNotes, setAudienceNotes] = useState('');
  const [submission, setSubmission] = useState('');
  const uploaded = useRef(null);
  const activeSearch = useRef(false);
  const lastSearch = useRef(null);
  const focusedReport = item?.id === activeId ? item : null;
  const currentDraft = briefDrafts[activeId] || {};
  const hasIdeas = focusedReport?.status === 'completed' && focusedReport.report?.ideas?.length > 0;
  const showIdeas = hasIdeas && currentDraft.view === 'ideas';
  const hasLink = Boolean(sourceUrl.trim());
  const canReadLink = hasLink && config?.linkAvailable !== false;
  const useLink = canReadLink && !file && !transcript.trim();
  const downloadFromBilibili = config?.bilibiliDownloadAvailable &&
    /^https?:\/\/(?:(?:www\.|m\.)?bilibili\.com|b23\.tv)\//i.test(sourceUrl.trim());
  const hasInput = Boolean(file || transcript.trim() || canReadLink);
  const showUpload = !hasLink || manualUpload || Boolean(file) || config?.linkAvailable === false;
  const candidates = searchResult?.videos || null;
  const poll = reports.some(pending) || pending(focusedReport);
  const canAnalyze = Boolean(config?.analysisAvailable && !configError && !exhausted);
  const canSearch = Boolean(config?.searchAvailable && !configError);

  function changeTheme(next) {
    if (next === theme) return;
    setTheme(next);
    try { localStorage.setItem(themeKey, next); } catch { /* Tab-only preference. */ }
    const saved = readFollowing(next === 'general' ? legacyFollowKey + ':general' : legacyFollowKey);
    setFollowing(saved);
    setQuery(saved);
    setSearchResult(null);
    setSearchError('');
    lastSearch.current = null;
  }

  // Opening moves focus to the title, so keyboard and screen-reader users land
  // in the panel; the page itself is scrolled by WorkspacePage.
  useLayoutEffect(() => {
    if (open) heading.current?.focus({ preventScroll: true });
  }, [open]);

  useEffect(() => {
    if (!open || !token) return undefined;
    const controller = new AbortController();
    const options = { authToken: token, signal: controller.signal, requestPolicy: { timeoutMs: 10000 } };
    apiRequest('/inspiration/config', options).then((value) => {
      if (controller.signal.aborted) return;
      setConfig(value);
      setConfigError('');
    }).catch((error) => {
      if (!controller.signal.aborted) setConfigError(formatUserError(error.message));
    });
    return () => controller.abort();
  }, [open, token, configRevision]);

  useEffect(() => {
    if (!open || !quota?.nextAvailableAt || !exhausted) return undefined;
    const delay = Math.max(30000, quota.nextAvailableAt * 1000 - Date.now() + 1000);
    const timer = window.setTimeout(() => setConfigRevision(n => n + 1), delay);
    return () => window.clearTimeout(timer);
  }, [open, quota, exhausted]);

  useEffect(() => {
    if (!open || !token) return undefined;
    const controller = new AbortController();
    let timer;
    async function refresh() {
      const options = { authToken: token, signal: controller.signal, requestPolicy: { timeoutMs: 10000 } };
      const [list, detail] = await Promise.allSettled([
        apiRequest('/inspiration/reports', options),
        activeId ? apiRequest(`/inspiration/reports/${encodeURIComponent(activeId)}`, options) : null,
      ]);
      if (controller.signal.aborted) return;
      if (list.status === 'fulfilled') setReports(Array.isArray(list.value) ? list.value : []);
      if (detail.status === 'fulfilled' && detail.value) setItem(detail.value);
      if (detail.status === 'rejected') {
        setReportError(detail.reason?.status === 404
          ? '这份报告已不可用，请选择其他报告。' : '拆解报告读取失败，请重试。');
      } else if (list.status === 'rejected') {
        setReportError('最近拆解列表读取失败，请重试。');
      } else {
        setReportError('');
      }
      if (poll && !controller.signal.aborted) timer = window.setTimeout(refresh, 3500);
    }
    refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [open, token, activeId, poll, reportRevision]);

  const findCandidates = useCallback(async (keyword) => {
    if (activeSearch.current || !keyword || !canSearch) return;
    activeSearch.current = true;
    setSearching(true);
    setSearchError('');
    try {
      const params = new URLSearchParams({ q: keyword });
      if (themesEnabled) params.set('theme', theme);
      const videos = await apiRequest(`/inspiration/search?${params}`, { authToken: token, requestPolicy: { timeoutMs: 24000, requestLabel: '搜索 B 站' } });
      setSearchResult({ keyword, videos });
      lastSearch.current = { keyword, at: Date.now() };
    } catch (error) {
      setSearchError(formatUserError(error.message));
    } finally {
      activeSearch.current = false;
      setSearching(false);
    }
  }, [token, canSearch, themesEnabled, theme]);

  useEffect(() => {
    if (!open || !following || !config?.searchAvailable) return undefined;
    const last = lastSearch.current;
    if (last?.keyword === following && Date.now() - last.at < REFRESH_MS) return undefined;
    const timer = window.setTimeout(() => findCandidates(following), 0);
    return () => window.clearTimeout(timer);
  }, [open, following, config?.searchAvailable, findCandidates]);

  function toggleFollowing() {
    if (!keyword) return;
    const value = following === keyword ? '' : keyword;
    setFollowing(value);
    try {
      if (value) localStorage.setItem(followKey, value);
      else localStorage.removeItem(followKey);
    } catch { /* Current-session preference still works. */ }
  }

  function updateDraft(update) {
    setBriefDrafts((current) => ({ ...current, [activeId]: update(current[activeId] || {}) }));
  }

  // The panel scrolls with the page: bring the report's top back into view
  // when it has scrolled above the header.
  function revealReport() {
    const node = reportScroll.current;
    if (!node) return;
    const header = document.querySelector('.app-header')?.offsetHeight || 0;
    if (node.getBoundingClientRect().top < header) {
      node.scrollIntoView({ block: 'start', behavior: motionReduced() ? 'auto' : 'smooth' });
    }
  }

  function selectReport(id) {
    setReportError('');
    setActiveId(id);
    revealReport();
  }

  function selectReportView(view) {
    updateDraft((current) => ({ ...current, view }));
    revealReport();
  }

  async function submit(event) {
    event.preventDefault();
    if (submission || !canAnalyze || !hasInput) return;
    setServiceError('');
    setSubmission(file ? '上传参考视频…' : '提交拆解…');
    try {
      let referenceId = '';
      if (file) {
        if (file.size > config.maxVideoBytes) throw new Error(`参考视频最多 ${Math.floor(config.maxVideoBytes / 1024 ** 2)} MB`);
        if (uploaded.current?.file !== file) uploaded.current = { file, key: createUploadKey(), referenceId: '' };
        const selection = uploaded.current;
        if (!selection.referenceId) selection.referenceId = (await upload({ file, kind: 'video', key: selection.key })).id;
        referenceId = selection.referenceId;
      }
      setSubmission('提交拆解…');
      const value = await apiRequest('/inspiration/reports', {
        authToken: token, method: 'POST', requestPolicy: { timeoutMs: 12000, requestLabel: '提交拆解' },
        body: JSON.stringify({
          referenceId, sourceUrl: sourceUrl.trim(), characters: characters.trim(), creativeDirection: creativeDirection.trim(),
          transcript, audienceNotes, allowAnalysis: true, analysisProvider: config.analysisProvider,
          ...(themesEnabled ? { theme } : {}),
        }),
      });
      if (value.sourceUrl) {
        setSourceUrl((current) => current === sourceUrl ? value.sourceUrl : current);
      }
      setItem(value);
      setConfigRevision(n => n + 1);
      selectReport(value.id);
      setPane('report');
    } catch (error) {
      if (error.status === 429 || error.status === 409) setConfigRevision(n => n + 1);
      setServiceError(formatUserError(error.message));
    } finally {
      setSubmission('');
    }
  }

  return (
    <section className="inspiration-inline" aria-labelledby={titleId} hidden={!open} onKeyDown={(event) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      onClose();
    }}>
      <header className="inspiration-header">
        <div><StudioInspirationIcon size={24} /><h2 id={titleId} ref={heading} tabIndex={-1}>找灵感</h2></div>
        <button className="inspiration-icon" type="button" aria-label="关闭找灵感" onClick={onClose}><X size={19} /></button>
      </header>
      <div className="inspiration-pane-switch inspiration-segments" role="group" aria-label="找灵感页面">
        <button type="button" aria-pressed={pane === 'sources'} onClick={() => setPane('sources')}>参考素材</button>
        <button type="button" aria-pressed={pane === 'report'} onClick={() => setPane('report')}>拆解报告</button>
      </div>
      <div className="inspiration-layout" data-pane={pane}>
        <section className="inspiration-inputs" aria-label="参考素材">
          <form className="inspiration-form" onSubmit={submit}>
            <h3>拆解视频</h3>
            {themesEnabled ? (
              <div className="inspiration-segments" role="group" aria-label="创作主题">
                <button type="button" disabled={searching || Boolean(submission)} aria-pressed={general}
                  onClick={() => changeTheme('general')}>通用短片</button>
                <button type="button" disabled={searching || Boolean(submission)} aria-pressed={!general}
                  onClick={() => changeTheme('zzz')}>绝区零小剧场</button>
              </div>
            ) : null}
            {configError ? <div className="inspiration-error" role="alert">
              {configError} <button className="inspiration-button" type="button" onClick={() => setConfigRevision(n => n + 1)}>重新读取</button>
            </div> : null}
            {config && !config.analysisAvailable ? <p className="inspiration-note">{isAdminRole(auth?.user?.role) ? '配置后台「AI 导演」的 DeepSeek 官方密钥后即可拆解。' : '视频拆解暂未开放，请稍后再试。'}</p> : null}
            {config?.analysisAvailable && quota ? <p className="inspiration-note" role="status">
              近 24 小时剩余 {quota.remaining} / {quota.limit} 次拆解
              {exhausted && quota.nextAvailableAt ? `，预计 ${new Date(quota.nextAvailableAt * 1000).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })} 恢复一次` : ''}
            </p> : null}
            <label>视频来源（可选）
              <textarea ref={linkInput} rows={2} maxLength={MAX_SOURCE_LENGTH} spellCheck={false}
                placeholder="粘贴 B 站或抖音视频链接，也可粘贴完整分享文案"
                value={sourceUrl} onChange={(event) => setSourceUrl(event.target.value)} />
            </label>
            {useLink ? <p className="inspiration-note">{downloadFromBilibili
              ? `系统会自动下载 B 站的画面和音轨，再开始拆解。视频需在 ${config.maxVideoSeconds} 秒以内。`
              : '直接提交链接，系统会尝试读取可用的音画、字幕或网页资料。'}</p> : null}
            {hasLink && config?.linkAvailable === false ? <p className="inspiration-note">{isAdminRole(auth?.user?.role) ? '当前分析服务需要 DeepSeek 官方配置或链接素材服务才能读取链接。' : '暂时无法读取这个链接，请直接上传视频文件。'}</p> : null}
            {showUpload ? <>
              <label>参考视频<input ref={fileInput} type="file" accept=".mp4,.mov,.webm,video/mp4,video/quicktime,video/webm" disabled={Boolean(submission) || config?.videoAvailable === false || config?.analysisAvailable === false} onChange={(event) => { setFile(event.target.files[0] || null); setServiceError(''); }} /></label>
              {file ? <button type="button" className="inspiration-button" disabled={Boolean(submission)} onClick={() => {
                fileInput.current.value = '';
                setFile(null);
                setManualUpload(false);
              }}>清除已选视频</button> : null}
              {config?.analysisAvailable ? <p className="inspiration-note">{config.videoAvailable ? `MP4、MOV 或 WebM，${config.maxVideoSeconds} 秒和 ${Math.floor(config.maxVideoBytes / 1024 ** 2)} MB 以内。` : '服务器暂不支持视频预处理，可提交字幕稿。'}</p> : null}
            </> : config?.videoAvailable ? <button type="button" className="inspiration-button" onClick={() => setManualUpload(true)}>改用本地视频</button> : null}
            <label>本次创作的角色<input maxLength={100} placeholder={general ? '可选，如船夫和乘客' : '如菲欧妮 × 小照'} value={characters} onChange={(event) => setCharacters(event.target.value)} /></label>
            <label>创作方向（可选）<input maxLength={MAX_DIRECTION_LENGTH} placeholder={general ? '如 15 秒咖啡广告，突出冰块和水珠' : '如甜蜜互动、俏皮挑逗、轻松调情'} value={creativeDirection} onChange={(event) => setCreativeDirection(event.target.value)} /></label>
            <details className="inspiration-notes">
              <summary>填写字幕或互动资料</summary>
              <label>字幕稿<textarea rows={3} maxLength={8000} placeholder="没有视频时，可提交带时间戳的字幕或对白" value={transcript} onChange={(event) => setTranscript(event.target.value)} /></label>
              <label>评论、弹幕和反馈（可选）<textarea rows={3} maxLength={3000} placeholder="如 00:24 弹幕集中讨论两人的反差" value={audienceNotes} onChange={(event) => setAudienceNotes(event.target.value)} /></label>
            </details>
            {config?.analysisAvailable ? <p className="inspiration-note">
              {config.analysisProvider === 'deepseek'
                ? '开始拆解时，视频关键帧、待转写的音轨和填写的资料会提交给 DeepSeek。'
                : '开始拆解时，所选素材会提交给阿里云百炼进行分析。'}
            </p> : null}
            {serviceError ? <p role="alert" className="inspiration-error">{serviceError}</p> : null}
            <button className="inspiration-button primary" type="submit" disabled={Boolean(submission) || !canAnalyze || !hasInput}>
              {submission ? <Loader2 size={16} className="spin" /> : <FileVideo size={16} />}{submission || (useLink ? '读取链接并拆解' : '开始拆解')}
            </button>
          </form>
          <section className="inspiration-source-search">
            <h3>找参考视频</h3>
            <form className="inspiration-search" onSubmit={(event) => { event.preventDefault(); findCandidates(keyword); }}>
              <input aria-label="角色或关键词" placeholder="角色名、搭档或关键词" maxLength={100} value={query} onChange={(event) => setQuery(event.target.value)} />
              <button className="inspiration-button" type="submit" disabled={!canSearch || !keyword || searching} aria-label="搜索 B 站"><Search size={15} />搜索</button>
            </form>
            {config?.searchAvailable ? (
              <div className="inspiration-follow">
                <button className="inspiration-button" type="button" disabled={searching || !keyword} onClick={toggleFollowing}>{following && following === keyword ? '取消关注' : '关注关键词'}</button>
                {following ? <span className="inspiration-note">打开时自动查找「{following}」</span> : null}
              </div>
            ) : null}
            {config && !config.searchAvailable ? <p className="inspiration-note">
              {isAdminRole(auth?.user?.role) ? 'B 站搜索尚未配置。' : '参考视频搜索暂不可用。'}
              {canAnalyze ? (config.videoAvailable ? '可直接提交视频或字幕。' : '可直接提交字幕稿。') : ''}
            </p> : null}
            {searching ? <p role="status" className="inspiration-note">正在搜索 B 站…</p> : null}
            {searchError ? <p role="alert" className="inspiration-error">{searchError}</p> : null}
            {candidates?.length ? <>
              <p className="inspiration-note">{config?.searchProvider === 'deepseek' ? 'DeepSeek 网页索引候选，优先展示近期相关视频。' : '网页索引候选，按相关度展示。'}</p>
              <ul className="inspiration-candidates">{candidates.map((entry) => (
                <li key={entry.url}>
                  <a href={entry.url} target="_blank" rel="noreferrer">{entry.title || '打开 B 站视频'} <ArrowUpRight size={13} /></a>
                  <button type="button" className="inspiration-button" onClick={() => { setSourceUrl(entry.url); if (!general && !characters.trim() && searchResult.keyword !== '新角色') setCharacters(searchResult.keyword); if (!window.matchMedia?.('(hover: none) and (pointer: coarse)').matches) linkInput.current?.focus(); else linkInput.current?.scrollIntoView({ behavior: motionReduced() ? 'auto' : 'smooth', block: 'center' }); }}>选为来源</button>
                </li>
              ))}</ul>
            </> : candidates && !searching ? <p className="inspiration-note">没有找到匹配的候选。试试角色全名或别名。</p> : null}
          </section>
        </section>
        <section className="inspiration-results" aria-label="拆解报告">
          <header className="inspiration-results-toolbar">
            <div className="inspiration-results-heading">
              <h3>拆解报告</h3>
              {reports.length ? <label className="inspiration-report-select">最近拆解
                <select value={reports.some((entry) => entry.id === activeId) ? activeId : ''} onChange={(event) => selectReport(event.target.value)}>
                  <option value="">选择一份报告</option>
                  {reports.map((entry) => <option key={entry.id} value={entry.id}>{entry.title} · {statuses[entry.status]}</option>)}
                </select>
              </label> : null}
            </div>
            {hasIdeas ? <div className="inspiration-report-switch inspiration-segments" role="group" aria-label="报告内容">
              <button type="button" aria-pressed={!showIdeas} onClick={() => selectReportView('analysis')}>内容拆解</button>
              <button type="button" aria-pressed={showIdeas} onClick={() => selectReportView('ideas')}>创作点子</button>
            </div> : null}
          </header>
          <div className="inspiration-results-content" ref={reportScroll}>
            {reportError ? <div role="alert" className="inspiration-error">
              {reportError} <button type="button" className="inspiration-button" onClick={() => {
                setReportError('');
                setReportRevision(n => n + 1);
              }}>重新加载报告</button>
            </div> : null}
            {open && focusedReport ? <ReportView
              key={focusedReport.id}
              item={focusedReport}
              token={token}
              draft={currentDraft}
              updateDraft={updateDraft}
              upload={upload}
              showIdeas={showIdeas}
              onLibraryChange={onLibraryChange}
              onHandoff={onHandoff}
            /> : reportError ? null : (
              <div className="inspiration-empty" role="status"><FileVideo size={24} />{activeId ? '正在读取报告…' : '提交参考视频后，拆解结果会显示在这里。'}</div>
            )}
          </div>
        </section>
      </div>
    </section>
  );
}
