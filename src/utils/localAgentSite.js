// A lost confirmation must never cause a second execution of a website tool.
// Only the signed claim and the already computed answer can be re-delivered.
function pause(ms, signal) {
  return new Promise((resolve) => {
    function done() {
      clearTimeout(timer);
      signal.removeEventListener('abort', done);
      globalThis.removeEventListener?.('online', done);
      resolve();
    }
    const timer = setTimeout(done, ms);
    signal.addEventListener('abort', done, { once: true });
    globalThis.addEventListener?.('online', done, { once: true });
  });
}

export function siteReceiver({ invoke, send, signal, wait = pause }) {
  const seen = new Set();
  async function deliver(method, packet, deadline = Date.now() + 30000) {
    const delays = [500, 1500, 3000, 6000];
    for (let attempt = 0; ; attempt++) {
      if (signal.aborted) return;
      try {
        return await send(method, packet, signal);
      } catch (error) {
        if (signal.aborted) return;
        const transient = !error.status || error.status >= 500 || [408, 409, 429].includes(error.status);
        const delay = delays[attempt] ?? 10000;
        if (!transient || Date.now() + delay >= deadline) throw error;
        await wait(delay, signal);
      }
    }
  }

  return async (request) => {
    if (signal.aborted || !request.id || seen.has(request.id)) return;
    seen.add(request.id);
    const packet = { turn: request.turn, id: request.id };
    let deadline;
    if (request.claimRequired) {
      packet.claim = crypto.randomUUID();
      const accepted = await deliver('siteClaim', packet).catch((error) => {
        throw new Error('网页未确认接收，本次未执行。' + error.message, { cause: error });
      });
      if (signal.aborted) return;
      if (accepted?.claim !== packet.claim || !Number.isFinite(accepted.deadline)) throw new Error('网站请求接收确认无效');
      deadline = accepted.deadline;
    }
    try {
      if (deadline && deadline <= Date.now() + 5000) throw new Error('本次网站请求已过期，未执行。');
      packet.result = await invoke(request, deadline);
    } catch (error) {
      packet.error = error.message || '网站请求失败';
    }
    if (!signal.aborted) await deliver('siteResult', packet, deadline).catch((error) => {
      throw new Error('网站操作结果未确认送达，请先核对网站状态。' + error.message, { cause: error });
    });
  };
}
