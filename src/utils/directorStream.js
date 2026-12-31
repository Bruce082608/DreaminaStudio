import { backendFetch } from './desktopSession';

// The SDK ignores [DONE] and treats a clean EOF as success. A proxy can end
// the response cleanly while the director is still performing paid work.
// Verify the final SSE frame without buffering a long reply or parsing model text.
export async function directorFetch(input, init) {
  const response = await backendFetch(input, init);
  if (!response.ok || !response.body) return response;
  let tail = '';
  const decoder = new TextDecoder();
  const stream = response.body.pipeThrough(new TransformStream({
    transform(chunk, controller) {
      tail = (tail + decoder.decode(chunk.subarray(-128))).slice(-128);
      controller.enqueue(chunk);
    },
    flush(controller) {
      if (!/(?:^|\n)data: ?\[DONE\]\r?\n\r?\n\s*$/.test(tail)) {
        // Enqueue the error after any text already delivered. Throwing here
        // discards queued text when the last chunks arrive together.
        const event = { type: 'error', errorText: '导演回复中断，请先查看对话和任务记录。' };
        controller.enqueue(new TextEncoder().encode('\n\ndata: ' + JSON.stringify(event) + '\n\n'));
      }
    },
  }));
  return new Response(stream, { status: response.status, statusText: response.statusText, headers: response.headers });
}
