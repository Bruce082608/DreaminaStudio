import { createServer } from 'node:http';
import { answer, picture } from './data';

// Stands in for the backend on this machine only: made-up data, no account and no outside connection.
const missed = new Set<string>();
createServer((request, response) => {
  const url = request.url ?? '/';
  const path = new URL(url, 'http://127.0.0.1').pathname.replace(/^\/api(?=\/)/, '');
  if (/shot-[a-z]/.test(path)) {
    response.writeHead(200, { 'content-type': 'image/svg+xml' });
    return response.end(picture(path));
  }
  const body = answer(path, url);
  if (body === 'stream') {
    response.writeHead(200, { 'content-type': 'text/event-stream' });
    return response.write(': heartbeat\n\n');
  }
  if (body && typeof body === 'object' && !Array.isArray(body) && !Object.keys(body).length && !missed.has(path)) {
    missed.add(path);
    console.log(`empty answer for ${request.method} ${path}`);
  }
  response.writeHead(200, { 'content-type': 'application/json' });
  return response.end(JSON.stringify(body));
}).listen(8000, '127.0.0.1', () => console.log('sample backend ready'));
