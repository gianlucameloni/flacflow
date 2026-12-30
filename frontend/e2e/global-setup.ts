import { type ChildProcess, execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import type { E2EState } from "./env";

const REPO = path.resolve(import.meta.dirname, "..", "..");
const FRONTEND = path.join(REPO, "frontend");

let backend: ChildProcess | null = null;
let stub: http.Server | null = null;
let root = "";

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.once("error", reject);
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address() as net.AddressInfo;
      s.close(() => resolve(port));
    });
  });
}

// canned LRCLIB answers: "Opening" has synced lyrics, "Harbor Lights" plain ones, everything else 404
const SYNCED = {
  id: 1, trackName: "Opening", artistName: "Yuki Tanaka", albumName: "Night Signals", duration: 3,
  instrumental: false,
  plainLyrics: "First line\nSecond line",
  syncedLyrics: "[00:00.50] First line\n[00:01.50] Second line",
};
const PLAIN = {
  id: 2, trackName: "Harbor Lights", artistName: "Yuki Tanaka", albumName: "Night Signals", duration: 3,
  instrumental: false, plainLyrics: "Lights on the water\nSlowly fading", syncedLyrics: null,
};

function startStub(logFile: string): Promise<http.Server> {
  const server = http.createServer((req, res) => {
    const url = new URL(req.url ?? "/", "http://stub");
    fs.appendFileSync(logFile, `${req.method} ${url.pathname}${url.search}\n`);
    const title = (url.searchParams.get("track_name") ?? url.searchParams.get("q") ?? "").toLowerCase();
    const send = (code: number, body: unknown) => {
      res.writeHead(code, { "content-type": "application/json" });
      res.end(JSON.stringify(body));
    };
    if (url.pathname.startsWith("/ws/2/")) {
      const release = {
        id: "11111111-1111-4111-8111-111111111111",
        title: "Night Signals", date: "2026-11-20", "track-count": 6,
        "artist-credit": [{ name: "Yuki Tanaka" }], "label-info": [{ label: { name: "Aurora Records" } }],
      };
      if (url.pathname === "/ws/2/release" && url.searchParams.get("limit") === "12") {
        return send(200, { releases: [{ ...release, "release-group": { id: release.id } }] });
      }
      if (url.pathname === "/ws/2/release-group/" + release.id && url.searchParams.get("inc") === "genres")
        return send(200, { genres: [{ name: "pop punk", count: 3 }, { name: "rock", count: 2 }] });
      if (url.pathname === "/ws/2/release") return send(200, { releases: [release] });
      if (url.pathname === "/ws/2/release/" + release.id) return send(200, release);
      return send(200, { artists: [], recordings: [] });
    }
    const pick = title.includes("opening") ? SYNCED : title.includes("harbor lights") ? PLAIN : null;
    if (url.pathname === "/api/get") return pick ? send(200, pick) : send(404, { code: 404, name: "NotFound" });
    if (url.pathname === "/api/search") return send(200, pick ? [pick] : []);
    send(404, {});
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server)));
}

async function waitHealth(base: string, proc: ChildProcess, logFile: string) {
  const deadline = Date.now() + 90_000;
  while (Date.now() < deadline) {
    if (proc.exitCode !== null) throw new Error(`backend exited (${proc.exitCode}):\n${fs.readFileSync(logFile, "utf8")}`);
    try {
      const r = await fetch(`${base}/api/health`);
      if (r.ok) return;
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  throw new Error(`backend did not become healthy:\n${fs.readFileSync(logFile, "utf8")}`);
}

export default async function globalSetup() {
  if (!fs.existsSync(path.join(FRONTEND, "dist", "index.html"))) {
    throw new Error("frontend/dist is missing: run `npm run build` first");
  }
  root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "flacflow-e2e-")));
  const d = (...p: string[]) => path.join(root, ...p);
  for (const p of ["source", "export/flac", "export/mp3", "export/phone", "archive", "reference", "config"]) {
    fs.mkdirSync(d(p), { recursive: true });
  }

  // sample library (never the user's dev/ folder: --dest is explicit)
  execFileSync("uv", ["run", "--project", "backend", "python", "scripts/make_samples.py", "--dest", d("source")], {
    cwd: REPO,
    stdio: "inherit",
  });

  // reference set for Compare: one sample album as MP3 (tags copied from the FLAC by ffmpeg)
  const ref = d("reference", "Aria Nova - Spectrum");
  fs.mkdirSync(ref, { recursive: true });
  const album = d("source", "Acquisti", "HDtracks", "Aria Nova - Spectrum");
  for (const f of fs.readdirSync(album).filter((n) => n.endsWith(".flac"))) {
    const out = path.join(ref, f.replace(/ \(192kHz24bit\)\.flac$/, ".mp3"));
    execFileSync("ffmpeg", ["-loglevel", "error", "-y", "-i", path.join(album, f), "-vn", "-c:a", "libmp3lame", "-b:a", "192k", "-map_metadata", "0", "-id3v2_version", "3", out]);
  }

  // the purchase poller ignores what changed in the last 30 s: age the sample files
  const old = new Date(Date.now() - 3600_000);
  const age = (p: string) => {
    for (const e of fs.readdirSync(p, { withFileTypes: true })) {
      const q = path.join(p, e.name);
      if (e.isDirectory()) age(q);
      fs.utimesSync(q, old, old);
    }
  };
  age(d("source"));

  const stubLog = d("lrclib-requests.log");
  fs.writeFileSync(stubLog, "");
  stub = await startStub(stubLog);
  const lrclibUrl = `http://127.0.0.1:${(stub.address() as net.AddressInfo).port}`;

  const port = await freePort();
  const baseURL = `http://127.0.0.1:${port}`;
  const logFile = d("backend.log");
  const out = fs.openSync(logFile, "w");
  backend = spawn("uv", ["run", "--project", "backend", "uvicorn", "--app-dir", path.join(FRONTEND, "e2e"), "catalog_app:app", "--host", "127.0.0.1", "--port", String(port)], {
    cwd: REPO,
    stdio: ["ignore", out, out],
    env: {
      ...process.env,
      FLACFLOW_SOURCE: d("source"),
      FLACFLOW_CONFIG: d("config"),
      FLACFLOW_EXPORT_ROOTS: [d("export/flac"), d("export/mp3"), d("export/phone")].join(","),
      FLACFLOW_EXPORT_FLAC: d("export/flac"),
      FLACFLOW_EXPORT_MP3: d("export/mp3"),
      FLACFLOW_ARCHIVE_ROOTS: d("archive"),
      FLACFLOW_REFERENCE_ROOTS: d("reference"),
      FLACFLOW_ALLOWED_HOSTS: "127.0.0.1,localhost",
      FLACFLOW_STATIC: path.join(FRONTEND, "dist"),
      FLACFLOW_LRCLIB_URL: lrclibUrl,
    },
  });
  try {
    await waitHealth(baseURL, backend, logFile);
  } catch (e) {
    await teardown();
    throw e;
  }

  const state: E2EState = {
    baseURL, root, source: d("source"), exportFlac: d("export/flac"), exportMp3: d("export/mp3"),
    exportPhone: d("export/phone"), archive: d("archive"), reference: d("reference"), lrclibUrl, stubLog,
  };
  const stateFile = d("state.json");
  fs.writeFileSync(stateFile, JSON.stringify(state));
  process.env.FLACFLOW_E2E_STATE = stateFile;
  return teardown;
}

async function teardown() {
  if (backend && backend.exitCode === null) {
    backend.kill("SIGTERM");
    await new Promise<void>((resolve) => {
      const t = setTimeout(() => (backend?.kill("SIGKILL"), resolve()), 10_000);
      backend?.once("exit", () => (clearTimeout(t), resolve()));
    });
  }
  stub?.close();
  if (root && !process.env.FLACFLOW_E2E_KEEP) fs.rmSync(root, { recursive: true, force: true });
}
