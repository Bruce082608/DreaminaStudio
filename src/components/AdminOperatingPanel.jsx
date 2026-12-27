import { useEffect, useRef, useState } from 'react';
import { CalendarDays, Plus } from 'lucide-react';
import { apiRequest } from '../utils/api';
import { createSubmissionIdempotencyKey } from '../utils/queueFormat';
import '../styles/admin-operating.css';

const endpoint = '/admin/operating-analysis';
const categories = {
  models: '模型与 API',
  hosting: '服务器',
  storage: '存储与带宽',
  subscriptions: '软件与订阅',
  marketing: '推广',
  other: '其他',
};
const emptyDraft = { expenseDate: '', category: 'models', title: '', amountCny: '', recurringMonthly: false };
const currency = new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' });
const formatMoney = (fen) => currency.format(fen / 100);
const axisNumber = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const compactAxisNumber = new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumFractionDigits: 2 });

function PeriodTotals({ id, label, period, totals }) {
  return (
    <section className="admin-operating-period" aria-labelledby={id}>
      <header><h3 id={id}>{label}</h3><span>{period}</span></header>
      <dl>
        <div><dt>充值收入</dt><dd>{formatMoney(totals.incomeFen)}</dd></div>
        <div><dt>登记支出</dt><dd>{formatMoney(totals.expenseFen)}</dd></div>
        <div>
          <dt>收支差额</dt>
          <dd className={totals.netFen < 0 ? 'negative' : 'positive'}>{formatMoney(totals.netFen)}</dd>
        </div>
      </dl>
    </section>
  );
}

function amountAxis(values) {
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const target = Math.max(1, (max - min) / 4);
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const step = [1, 2, 5, 10].map((factor) => factor * magnitude).find((value) => value >= target);
  const bottom = Math.floor(min / step) * step;
  const top = Math.ceil(max / step) * step || (min === 0 ? 4 * step : 0);
  return { bottom, top, ticks: Array.from({ length: (top - bottom) / step + 1 }, (_, index) => top - index * step) };
}

function NetLine({ daily, today, selectedDate, top, bottom }) {
  const ref = useRef(null);
  useEffect(() => {
    const canvas = ref.current;
    const context = canvas.getContext('2d');
    if (!context) return undefined;
    function draw() {
      const { width, height } = canvas.getBoundingClientRect();
      if (!width || !height) return;
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.strokeStyle = context.fillStyle = getComputedStyle(canvas).color;
      context.lineWidth = 2;
      context.lineJoin = 'round';
      const last = daily.findLastIndex((day) => day.date <= today || day.incomeFen || day.expenseFen);
      const points = daily.slice(0, last + 1).map((day, index) => ({
        x: (index + 0.5) * width / daily.length,
        y: Math.min(height - 2, Math.max(2, (top - day.netFen) * height / (top - bottom))),
        selected: day.date === selectedDate,
      }));
      context.beginPath();
      points.forEach(({ x, y }, index) => index ? context.lineTo(x, y) : context.moveTo(x, y));
      context.stroke();
      points.forEach(({ x, y, selected }) => {
        context.beginPath();
        context.arc(x, y, selected ? 4 : 2, 0, 2 * Math.PI);
        context.fill();
      });
    }
    draw();
    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(draw);
    const theme = new MutationObserver(draw);
    resize?.observe(canvas);
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => { resize?.disconnect(); theme.disconnect(); };
  }, [daily, today, selectedDate, top, bottom]);
  return <canvas ref={ref} className="admin-operating-net-line" aria-hidden="true" />;
}

function DailyTrend({ daily, today, selectedDate, onSelectDate }) {
  const [mode, setMode] = useState('flows');
  const line = mode === 'net';
  const hasActivity = daily.some(({ incomeFen, expenseFen }) => incomeFen || expenseFen);
  const { bottom, top, ticks } = amountAxis(line ? daily.map((day) => day.netFen)
    : daily.flatMap(({ incomeFen, expenseFen }) => [incomeFen, expenseFen]));
  const tickPosition = (value) => `${(top - value) / (top - bottom) * 100}%`;
  return (
    <section className="admin-card admin-operating-trend" aria-labelledby="operating-trend-title">
      <div className="admin-card-head">
        <div><h2 id="operating-trend-title">本月每日收支</h2><p>选择一天查看当天汇总</p></div>
        <div className="admin-operating-chart-switch" role="group" aria-label="图表类型">
          <button type="button" aria-pressed={!line} onClick={() => setMode('flows')}>收支柱状图</button>
          <button type="button" aria-pressed={line} onClick={() => setMode('net')}>差额折线图</button>
        </div>
      </div>
      {hasActivity ? (
        <>
          <div className="admin-operating-chart-info">
            <span>金额（元）</span>
            <div className="admin-operating-legend">{line ? <span className="net">收支差额</span> : <><span>收入</span><span>支出</span></>}</div>
          </div>
          <div className="admin-operating-chart-area">
            <div className="admin-operating-axis" role="group" aria-label="纵轴金额（元）">
              {ticks.map((value) => {
                const formatter = Math.abs(value) >= 1_000_000 ? compactAxisNumber : axisNumber;
                return <span key={value} style={{ '--tick-position': tickPosition(value) }}>{formatter.format(value / 100)}</span>;
              })}
            </div>
            <div className="admin-operating-chart-scroll">
              <div className="admin-operating-chart" style={{ '--operating-days': daily.length }}>
                <div className="admin-operating-guides" aria-hidden="true">
                  {ticks.map((value) => <span key={value} className={value === 0 ? 'zero' : ''} style={{ top: tickPosition(value) }} />)}
                </div>
                {daily.map((day) => {
                  const label = `${day.date}，收入 ${formatMoney(day.incomeFen)}，支出 ${formatMoney(day.expenseFen)}${line ? `，差额 ${formatMoney(day.netFen)}` : ''}`;
                  return (
                    <button key={day.date} type="button" aria-pressed={day.date === selectedDate} aria-label={label} title={label}
                      onClick={() => onSelectDate(day.date)}>
                      <span className="admin-operating-bars" aria-hidden="true">
                        {!line ? <><span style={{ height: `${day.incomeFen / top * 100}%` }} /><span style={{ height: `${day.expenseFen / top * 100}%` }} /></> : null}
                      </span>
                      <small>{Number(day.date.slice(-2))}</small>
                    </button>
                  );
                })}
                {line ? <NetLine daily={daily} today={today} selectedDate={selectedDate} top={top} bottom={bottom} /> : null}
              </div>
            </div>
          </div>
        </>
      ) : <p className="admin-operating-empty">该月暂无充值或支出记录。</p>}
    </section>
  );
}

function ExpenseBreakdown({ expenses, total }) {
  if (!total) return null;
  const amounts = new Map();
  for (const { category, amountFen } of expenses) {
    amounts.set(category, (amounts.get(category) || 0) + amountFen);
  }
  const rows = [...amounts].sort(([, first], [, second]) => second - first);
  let covered = 0;
  const stops = [];
  for (const [category, amount] of rows) {
    const start = covered / total * 100;
    covered += amount;
    stops.push(`var(--operating-slice-${category}) ${start}% ${covered / total * 100}%`);
  }
  return (
    <section className="admin-card" aria-labelledby="operating-breakdown-title">
      <div className="admin-card-head"><div><h2 id="operating-breakdown-title">当月支出构成</h2></div></div>
      <div className="admin-operating-breakdown">
        <div className="admin-operating-donut" style={{ background: `conic-gradient(${stops.join(', ')})` }}>
          <div><span>登记支出</span><strong>{formatMoney(total)}</strong></div>
        </div>
        <ul>
          {rows.map(([category, amount]) => (
            <li key={category}>
              <span><i aria-hidden="true" style={{ background: `var(--operating-slice-${category})` }} />{categories[category]}</span>
              <strong>{formatMoney(amount)}</strong><small>{axisNumber.format(amount / total * 100)}%</small>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

function MonthlyExpenses({ expenses, busy, onStop }) {
  if (!expenses?.length) return null;
  return (
    <div className="admin-operating-ledger">
      <div className="admin-card-head">
        <div><h2 id="operating-monthly-title">每月固定支出</h2><p>停止记账后，已入账的支出会保留。</p></div>
        <span className="admin-count">{expenses.length} 项</span>
      </div>
      <div className="admin-operating-table-scroll">
        <table aria-labelledby="operating-monthly-title">
          <thead><tr><th scope="col">支出名称</th><th scope="col">每月记账日</th><th scope="col">下次入账</th><th scope="col">每月金额</th><th scope="col">操作</th></tr></thead>
          <tbody>
            {expenses.map((expense) => (
              <tr key={expense.id}>
                <td>{expense.title}<small className="admin-operating-monthly-category">{categories[expense.category]}</small></td>
                <td>{Number(expense.expenseDate.slice(-2))} 日</td>
                <td>{expense.nextExpenseDate || '—'}</td>
                <td>{formatMoney(expense.amountFen)}</td>
                <td><button type="button" className="admin-link-button" disabled={busy}
                  aria-label={`停止记账 ${expense.title}`} onClick={() => onStop(expense)}>停止记账</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function AdminOperatingPanel({ authToken, refreshVersion }) {
  const [selectedDate, setSelectedDate] = useState('');
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState({ key: '', report: null, error: '' });
  const [draft, setDraft] = useState(emptyDraft);
  const [activeAction, setActiveAction] = useState('');
  const [actionError, setActionError] = useState('');
  const [notice, setNotice] = useState('');
  const titleInput = useRef(null);
  const createAttempt = useRef(null);
  const loadKey = `${selectedDate}/${revision}/${refreshVersion}`;
  const date = selectedDate || result.report?.today || '';
  const month = date.slice(0, 7);
  const report = result.report?.date.slice(0, 7) === month ? result.report : null;
  const isLoading = result.key !== loadKey;
  const creatingMonthly = !draft.id && draft.recurringMonthly;

  useEffect(() => {
    const controller = new AbortController();
    const query = selectedDate ? `?date=${selectedDate}` : '';
    apiRequest(`${endpoint}${query}`, {
      authToken, signal: controller.signal, requestPolicy: { timeoutMs: 12000, requestLabel: '加载营业数据' },
    }).then((report) => {
      if (!report?.date || !Array.isArray(report.daily) || !Array.isArray(report.expenses)) {
        throw new Error('暂时无法读取营业数据。');
      }
      if (!controller.signal.aborted) setResult({ key: loadKey, report, error: '' });
    }).catch((error) => {
      if (!controller.signal.aborted) setResult((current) => ({ ...current, key: loadKey, error: error.message }));
    });
    return () => controller.abort();
  }, [authToken, loadKey, selectedDate]);

  function changeDraft(field, value) {
    setNotice('');
    setActionError('');
    setDraft((current) => ({ ...current, [field]: value }));
  }

  function editExpense(expense) {
    setDraft({ ...expense, amountCny: (expense.amountFen / 100).toFixed(2) });
    setActionError('');
    setNotice('');
    titleInput.current?.focus();
  }

  async function saveExpense(event) {
    event.preventDefault();
    if (activeAction) return;
    const values = { expenseDate: draft.expenseDate || date, category: draft.category,
      title: draft.title.trim(), amountCny: draft.amountCny };
    if (!values.title) {
      setActionError('请输入支出名称。');
      return;
    }
    const editing = Boolean(draft.id);
    if (!editing) {
      const signature = JSON.stringify({ ...values, recurringMonthly: creatingMonthly });
      if (createAttempt.current?.signature !== signature) {
        createAttempt.current = { signature, id: createSubmissionIdempotencyKey() };
      }
    }
    setActiveAction('save');
    setActionError('');
    setNotice('');
    try {
      const collection = creatingMonthly ? 'monthly-expenses' : 'expenses';
      const path = editing ? `${endpoint}/expenses/${encodeURIComponent(draft.id)}` : `${endpoint}/${collection}`;
      const saved = await apiRequest(path, {
        authToken, method: editing ? 'PUT' : 'POST',
        body: JSON.stringify(editing ? { ...values, version: draft.version } : { ...values, id: createAttempt.current.id }),
        requestPolicy: { timeoutMs: 12000, maxRetries: 1, requestLabel: '保存支出' },
      });
      createAttempt.current = null;
      setDraft(emptyDraft);
      setSelectedDate(saved.expenseDate);
      setRevision((current) => current + 1);
      setNotice(editing ? '支出已更新。' : creatingMonthly ? '每月固定支出已设置。' : '支出已登记。');
    } catch (error) {
      if (error.status === 409) setRevision((current) => current + 1);
      setActionError(error.message);
    } finally {
      setActiveAction('');
    }
  }

  async function stopMonthlyExpense(expense) {
    if (activeAction || !window.confirm(`停止「${expense.title}」的每月记账？已入账的支出会保留，后续月份不再自动登记。`)) return;
    setActiveAction(expense.id);
    setActionError('');
    setNotice('');
    try {
      await apiRequest(`${endpoint}/monthly-expenses/${encodeURIComponent(expense.id)}`, {
        authToken, method: 'DELETE', requestPolicy: { timeoutMs: 12000, maxRetries: 1, requestLabel: '停止每月记账' },
      });
      setRevision((current) => current + 1);
      setNotice(`已停止「${expense.title}」的每月记账。`);
    } catch (error) {
      setActionError(error.message);
    } finally {
      setActiveAction('');
    }
  }

  async function voidExpense(expense) {
    if (activeAction || !window.confirm(`作废「${expense.title}」？这笔支出将从统计中移除。`)) return;
    setActiveAction(expense.id);
    setActionError('');
    setNotice('');
    try {
      await apiRequest(`${endpoint}/expenses/${encodeURIComponent(expense.id)}?version=${expense.version}`, {
        authToken, method: 'DELETE', requestPolicy: { timeoutMs: 12000, maxRetries: 1, requestLabel: '作废支出' },
      });
      if (draft.id === expense.id) setDraft(emptyDraft);
      setRevision((current) => current + 1);
      setNotice('支出已作废。');
    } catch (error) {
      if (error.status === 409) setRevision((current) => current + 1);
      setActionError(error.message);
    } finally {
      setActiveAction('');
    }
  }

  return (
    <div className="admin-page-stack admin-operating">
      <section className="admin-card admin-operating-summary" aria-labelledby="operating-summary-title" aria-busy={isLoading}>
        <div className="admin-card-head admin-operating-head">
          <div>
            <h2 id="operating-summary-title">收支概览</h2>
            <p>按 UTC+8 统计。收入按站内充值入账时间计算，支出按登记的发生日期计算。</p>
          </div>
          <div className="admin-operating-period-picker">
            <label><CalendarDays size={15} aria-hidden="true" />统计日期
              <input type="date" value={date} onChange={(event) => setSelectedDate(event.target.value)} />
            </label>
            <button type="button" className="admin-link-button" disabled={!result.report?.today || date === result.report.today}
              onClick={() => setSelectedDate(result.report.today)}>回到今天</button>
          </div>
        </div>
        {report ? (
          <div className="admin-operating-periods">
            <PeriodTotals id="operating-day-title" label="当日" period={date} totals={report.daily[Number(date.slice(-2)) - 1]} />
            <PeriodTotals id="operating-month-title" label="当月" period={month} totals={report.month} />
          </div>
        ) : isLoading ? <p className="admin-operating-empty" role="status">正在加载营业数据…</p> : null}
        {result.error && !isLoading ? (
          <div className="admin-operating-message">
            <p role="alert">{result.error}</p>
            <button type="button" className="admin-link-button" onClick={() => setRevision((value) => value + 1)}>重新加载</button>
          </div>
        ) : null}
      </section>

      {report ? <>
        <DailyTrend daily={report.daily} today={report.today} selectedDate={date} onSelectDate={setSelectedDate} />
        <ExpenseBreakdown expenses={report.expenses} total={report.month.expenseFen} />
      </> : null}

      <section className="admin-card admin-operating-expenses" aria-labelledby="operating-expenses-title">
        <div className="admin-card-head">
          <div><h2 id="operating-expenses-title">成本开销</h2><p>按实际发生日期登记支出，可以补录以前的记录。</p></div>
        </div>
        <form aria-label={draft.id ? '编辑支出' : '登记支出'} onSubmit={saveExpense}>
          <fieldset className="admin-operating-form" disabled={Boolean(activeAction)}>
            <label>支出名称<input ref={titleInput} required maxLength={160} value={draft.title}
              placeholder="例如：服务器续费" onChange={(event) => changeDraft('title', event.target.value)} /></label>
            <label>支出类别<select value={draft.category} onChange={(event) => changeDraft('category', event.target.value)}>
              {Object.entries(categories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
            <label>{creatingMonthly ? '首次发生日期' : '发生日期'}<input type="date" required value={draft.expenseDate || date}
              onChange={(event) => changeDraft('expenseDate', event.target.value)} /></label>
            <label>金额（元）<input type="number" inputMode="decimal" min="0.01" max="9999999999.99" step="0.01" required
              placeholder="0.00" value={draft.amountCny} onChange={(event) => changeDraft('amountCny', event.target.value)} /></label>
            <div className="admin-operating-form-actions">
              <button type="submit" className="primary-button">
                {!draft.id ? <Plus size={16} aria-hidden="true" /> : null}
                {activeAction === 'save' ? '保存中…' : draft.id ? '保存修改' : '登记支出'}
              </button>
              {draft.id ? <button type="button" className="admin-link-button" onClick={() => {
                setDraft(emptyDraft);
                setActionError('');
              }}>取消编辑</button> : null}
            </div>
            {!draft.id ? (
              <div className="admin-operating-recurring-option">
                <label><input type="checkbox" checked={draft.recurringMonthly}
                  onChange={(event) => changeDraft('recurringMonthly', event.target.checked)} />每月固定支出</label>
                {creatingMonthly ? <p>从首次发生日期起每月同日入账。没有对应日期的月份按月末入账，已经到期的月份会补记。</p> : null}
              </div>
            ) : draft.recurringMonthly ? <p className="admin-operating-recurring-option">这次修改仅影响这笔已入账支出。</p> : null}
          </fieldset>
        </form>
        {actionError ? <p className="agent-message error" role="alert">{actionError}</p> : null}
        {notice ? <p className="agent-message" role="status">{notice}</p> : null}
        <MonthlyExpenses expenses={report?.monthlyExpenses} busy={Boolean(activeAction)} onStop={stopMonthlyExpense} />
        {report ? (
          <div className="admin-operating-ledger">
            <div className="admin-card-head">
              <div><h2 id="operating-ledger-title">{month} 支出明细</h2></div>
              <span className="admin-count">{report.expenses.length} 笔</span>
            </div>
            {report.expenses.length ? (
              <div className="admin-operating-table-scroll">
                <table aria-labelledby="operating-ledger-title">
                  <thead><tr><th scope="col">发生日期</th><th scope="col">支出名称</th><th scope="col">类别</th><th scope="col">金额</th><th scope="col">操作</th></tr></thead>
                  <tbody>
                    {report.expenses.map((expense) => (
                      <tr key={expense.id}>
                        <td>{expense.expenseDate}</td>
                        <td>{expense.title}{expense.recurringMonthly ? <small className="admin-operating-recurring-mark">固定支出</small> : null}</td>
                        <td>{categories[expense.category]}</td>
                        <td>{formatMoney(expense.amountFen)}</td>
                        <td>
                          <div className="admin-operating-row-actions">
                            <button type="button" className="admin-link-button" disabled={Boolean(activeAction)}
                              aria-label={`编辑 ${expense.title}`} onClick={() => editExpense(expense)}>编辑</button>
                            <button type="button" className="admin-link-button" disabled={Boolean(activeAction)}
                              aria-label={`作废 ${expense.title}`} onClick={() => voidExpense(expense)}>作废</button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <p className="admin-operating-empty">该月暂无登记支出。</p>}
          </div>
        ) : null}
      </section>
    </div>
  );
}
