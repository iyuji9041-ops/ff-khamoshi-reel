import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright';

const ROOT = path.resolve(process.cwd());
const WEB_DIR = path.join(ROOT, 'web');
const OUT_DIR = path.join(ROOT, 'out');
const PREV_DIR = path.join(OUT_DIR, 'previews');
fs.mkdirSync(PREV_DIR, { recursive: true });

const MODE = process.env.RENDER_MODE || 'full';
const FPS = 30;
const WIDTH = 1080;
const HEIGHT = 1920;

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.svg': 'image/svg+xml',
};

function startServer() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const cleanUrl = (req.url || '/').split('?')[0];
      const filePath = cleanUrl.startsWith('/node_modules/')
        ? path.join(ROOT, cleanUrl)
        : path.join(WEB_DIR, cleanUrl === '/' ? 'index.html' : cleanUrl);
      if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        res.writeHead(404);
        res.end('Not Found: ' + cleanUrl);
        return;
      }
      const ext = path.extname(filePath).toLowerCase();
      res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
      fs.createReadStream(filePath).pipe(res);
    });
    server.listen(4173, '127.0.0.1', () => resolve(server));
  });
}

async function run() {
  const server = await startServer();
  const browser = await chromium.launch({
    headless: true,
    args: [
      '--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage',
      '--use-gl=angle', '--use-angle=swiftshader-webgl',
      '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
      '--window-size=1080,1920',
    ],
  });

  try {
    const context = await browser.newContext({ viewport: { width: WIDTH, height: HEIGHT }, deviceScaleFactor: 1 });
    const page = await context.newPage();
    page.on('console', (m) => { if (m.type() === 'error') console.error('[BROWSER]', m.text()); });
    page.on('pageerror', (e) => console.error('[PAGEERROR]', e.message));

    await page.goto('http://127.0.0.1:4173/', { waitUntil: 'networkidle' });
    await page.waitForFunction(() => window.__READY === true || Boolean(window.__INIT_ERROR), { timeout: 60000 });
    const initErr = await page.evaluate(() => window.__INIT_ERROR || null);
    if (initErr) throw new Error('Scene init failed: ' + initErr);

    const duration = await page.evaluate(() => window.__VIDEO_DURATION || 26.0);
    const totalFrames = Math.round(duration * FPS);

    // 6 keybeat preview stills covering Day solo, Pause, Night duo, Friend fade, Close-up head rig, Resolution
    const previewTimes = [0.2, 5.2, 7.8, 10.6, 16.5, 23.0];
    for (let i = 0; i < previewTimes.length; i++) {
      const t = previewTimes[i];
      await page.evaluate((time) => window.__setTime(time), t);
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
      const outPath = path.join(PREV_DIR, `preview_0${i + 1}_t${t.toFixed(1)}s.png`);
      await page.screenshot({ path: outPath, type: 'png' });
      console.log(`Saved preview: ${outPath}`);
    }

    if (MODE === 'preview') return;

    const mp4Path = path.join(OUT_DIR, 'ff_khamoshi_9x16.mp4');
    const ffmpeg = spawn('ffmpeg', [
      '-y', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-framerate', String(FPS), '-i', '-',
      '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p',
      '-movflags', '+faststart', mp4Path,
    ], { stdio: ['pipe', 'inherit', 'inherit'] });

    const ffmpegDone = new Promise((resolve, reject) => {
      ffmpeg.on('close', (code) => code === 0 ? resolve() : reject(new Error(`ffmpeg exited ${code}`)));
    });

    const startTime = Date.now();
    for (let f = 0; f < totalFrames; f++) {
      const t = f / FPS;
      await page.evaluate((time) => window.__setTime(time), t);
      const buf = await page.screenshot({ type: 'jpeg', quality: 92 });
      if (!ffmpeg.stdin.write(buf)) {
        await new Promise((r) => ffmpeg.stdin.once('drain', r));
      }
      if (f % 60 === 0 || f === totalFrames - 1) {
        console.log(`Frame ${f + 1}/${totalFrames} (${((f + 1) / totalFrames * 100).toFixed(1)}%) — ${((Date.now() - startTime) / 1000).toFixed(1)}s`);
      }
    }

    ffmpeg.stdin.end();
    await ffmpegDone;
    const stat = fs.statSync(mp4Path);
    console.log(`DONE! Rendered ${mp4Path} (${(stat.size / (1024 * 1024)).toFixed(2)} MB)`);
  } finally {
    await browser.close();
    server.close();
  }
}

run().catch((err) => { console.error(err); process.exit(1); });
