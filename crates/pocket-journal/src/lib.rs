//! What Pocket did, written down before it does it.
//!
//! Every input command is written to a SQLite journal before it goes to the
//! hands, then updated with what became of it. After a crash, rows still
//! marked "sending" are the ones whose outcome nobody knows: Pocket marks them
//! "unknown" and looks at the screen instead of sending them again (NOCA calls
//! this reconciliation instead of replay).
//!
//! Each task also gets a folder with the frames before and after every step, a
//! crosshair where each click landed, and trace.jsonl. [`export`] turns a
//! folder into an MP4 (or a GIF when ffmpeg isn't installed). Typed text is
//! masked in the journal unless `keep_typing = true`, so a password the agent
//! typed never sits in a file.

use std::fs::OpenOptions;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard};
use std::time::{SystemTime, UNIX_EPOCH};

use image::{Rgb, RgbImage};
use pocket_types::{Command, Frame, JournalSink, Kind, Status};
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::Value;

pub use pocket_wire::config::JournalOptions;

mod pyjson;

pub const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, text TEXT, folder TEXT, started REAL, ended REAL, result TEXT);
CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY, task INTEGER, seq INTEGER, line TEXT, frame_seq INTEGER,
    status TEXT, error TEXT, sent REAL, done REAL);
";

#[derive(Debug, thiserror::Error)]
pub enum JournalError {
    #[error("journal database: {0}")]
    Db(#[from] rusqlite::Error),
    #[error("journal files: {0}")]
    Io(#[from] std::io::Error),
    #[error("image: {0}")]
    Image(#[from] image::ImageError),
    #[error("{0}")]
    Other(String),
}

pub type Result<T> = std::result::Result<T, JournalError>;

/// The line as the journal keeps it: typed text as its length unless `keep`.
pub fn masked(cmd: &Command, keep: bool) -> String {
    match &cmd.kind {
        Kind::Type { .. } | Kind::Element { text: Some(_), .. } if !keep => cmd.masked(),
        _ => cmd.line.clone(),
    }
}

fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

/// `~` and `~/...` to the home folder, like Python's expanduser.
pub fn expand_user(path: &str) -> PathBuf {
    let home = || std::env::var_os("HOME").or_else(|| std::env::var_os("USERPROFILE")).map(PathBuf::from);
    if path == "~" {
        if let Some(h) = home() {
            return h;
        }
    } else if let Some(rest) = path.strip_prefix("~/").or_else(|| path.strip_prefix("~\\")) {
        if let Some(h) = home() {
            return h.join(rest);
        }
    }
    PathBuf::from(path)
}

/// `re.sub(r"[^a-z0-9]+", "-", text.lower())[:40].strip("-") or "task"`.
fn slug(text: &str) -> String {
    let mut out = String::new();
    let mut dash = false;
    for c in text.to_lowercase().chars() {
        if c.is_ascii_lowercase() || c.is_ascii_digit() {
            out.push(c);
            dash = false;
        } else if !dash {
            out.push('-');
            dash = true;
        }
    }
    let cut: String = out.chars().take(40).collect();
    let cut = cut.trim_matches('-');
    if cut.is_empty() {
        "task".into()
    } else {
        cut.into()
    }
}

/// One row of the tasks table, newest first from [`Journal::tasks`].
#[derive(Clone, Debug, PartialEq)]
pub struct TaskRow {
    pub id: i64,
    pub text: String,
    pub result: Option<String>,
    pub folder: PathBuf,
}

/// One row of the actions table.
#[derive(Clone, Debug, PartialEq)]
pub struct ActionRow {
    pub id: i64,
    pub task: Option<i64>,
    pub seq: i64,
    pub line: String,
    pub frame_seq: Option<i64>,
    pub status: String,
    pub error: Option<String>,
}

struct Inner {
    db: Connection,
    task: Option<i64>,
    folder: Option<PathBuf>,
    seq: i64,
    step: u32,
}

/// The write-ahead journal. Safe to share between tasks: one lock guards the
/// database and the current task.
pub struct Journal {
    o: JournalOptions,
    root: PathBuf,
    inner: Mutex<Inner>,
}

impl Journal {
    /// Open (or create) `<folder>/pocket.db`.
    pub fn open(options: JournalOptions) -> Result<Journal> {
        let root = expand_user(&options.folder);
        std::fs::create_dir_all(&root)?;
        #[cfg(unix)]
        {
            // The frames show whatever was on the screen: nobody else on this machine needs them.
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(&root, std::fs::Permissions::from_mode(0o700));
        }
        let root = std::fs::canonicalize(&root).unwrap_or(root);
        let db = Connection::open(root.join("pocket.db"))?;
        db.execute_batch(SCHEMA)?;
        Ok(Journal { o: options, root, inner: Mutex::new(Inner { db, task: None, folder: None, seq: 0, step: 0 }) })
    }

    pub fn options(&self) -> &JournalOptions {
        &self.o
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    fn lock(&self) -> MutexGuard<'_, Inner> {
        self.inner.lock().unwrap_or_else(|p| p.into_inner())
    }

    /// Run a read on the database. Keep it short: every write waits on it.
    pub fn with_db<T>(&self, f: impl FnOnce(&Connection) -> T) -> T {
        f(&self.lock().db)
    }

    /// The current task's folder (kept after the task ends).
    pub fn task_folder(&self) -> Option<PathBuf> {
        self.lock().folder.clone()
    }

    /// Rows a crash left at "sending": their outcome is unknown. Never resend them.
    pub fn recover(&self) -> Result<Vec<String>> {
        let g = self.lock();
        let lines: Vec<Option<String>> = g
            .db
            .prepare("SELECT id, line FROM actions WHERE status = 'sending'")?
            .query_map([], |r| r.get(1))?
            .collect::<rusqlite::Result<_>>()?;
        if !lines.is_empty() {
            g.db.execute(
                "UPDATE actions SET status = 'unknown', error = 'host stopped mid-send' WHERE status = 'sending'",
                [],
            )?;
        }
        Ok(lines.into_iter().map(Option::unwrap_or_default).collect())
    }

    /// A new task: its row and its folder, `tasks/<local time>-<slug>`.
    pub fn start_task(&self, text: &str) -> Result<PathBuf> {
        let stamp = chrono::Local::now().format("%Y%m%d-%H%M%S");
        let folder = self.root.join("tasks").join(format!("{stamp}-{}", slug(text)));
        std::fs::create_dir_all(&folder)?;
        {
            let mut g = self.lock();
            g.db.execute(
                "INSERT INTO tasks (text, folder, started) VALUES (?1, ?2, ?3)",
                params![text, folder.to_string_lossy(), now()],
            )?;
            g.task = Some(g.db.last_insert_rowid());
            g.folder = Some(folder.clone());
            g.seq = 0;
            g.step = 0;
        }
        self.write_trace(&serde_json::json!({"event": "task", "text": text}))?;
        Ok(folder)
    }

    pub fn end_task(&self, result: &str) -> Result<()> {
        let Some(task) = self.lock().task else { return Ok(()) };
        self.lock().db.execute("UPDATE tasks SET ended = ?1, result = ?2 WHERE id = ?3", params![now(), result, task])?;
        self.write_trace(&serde_json::json!({"event": "end", "result": result}))?;
        self.lock().task = None;
        Ok(())
    }

    /// One line of trace.jsonl in the task folder, `t` first, written the way
    /// Python's json.dumps writes it. Nothing before the first task.
    pub fn write_trace(&self, record: &Value) -> Result<()> {
        let Some(folder) = self.lock().folder.clone() else { return Ok(()) };
        let t = (now() * 1000.0).round() / 1000.0;
        let line = pyjson::record_line(t, record);
        let mut fh = OpenOptions::new().create(true).append(true).open(folder.join("trace.jsonl"))?;
        fh.write_all(line.as_bytes())?;
        Ok(())
    }

    /// Write the row for a command about to be sent. It is on disk before a
    /// single key goes out.
    pub fn record_before(&self, cmd: &Command, frame: Option<&Frame>) -> Result<i64> {
        let mut g = self.lock();
        g.seq += 1;
        let (task, seq) = (g.task, g.seq);
        g.db.execute(
            "INSERT INTO actions (task, seq, line, frame_seq, status, sent) VALUES (?1, ?2, ?3, ?4, 'sending', ?5)",
            params![task, seq, masked(cmd, self.o.keep_typing), frame.map(|f| f.seq), now()],
        )?;
        Ok(g.db.last_insert_rowid())
    }

    /// What became of a row: a status (sent, confirmed, unknown...) and any error.
    pub fn record_after(&self, row: i64, status: &str, error: &str) -> Result<()> {
        self.lock().db.execute(
            "UPDATE actions SET status = ?1, error = ?2, done = ?3 WHERE id = ?4",
            params![status, error, now(), row],
        )?;
        Ok(())
    }

    /// Save one frame into the task folder, with a crosshair at `point` (frame
    /// pixels). Returns the file name, or None with no task or keep_frames off.
    /// A frame that won't decode is kept as it came, without the crosshair.
    pub fn save_frame(&self, frame: &Frame, tag: &str, point: Option<(f64, f64)>) -> Result<Option<String>> {
        let (folder, step) = {
            let mut g = self.lock();
            let Some(folder) = g.folder.clone().filter(|_| self.o.keep_frames) else { return Ok(None) };
            g.step += 1;
            (folder, g.step)
        };
        let name = format!("{step:04}-{tag}.jpg");
        let data = point.and_then(|p| crosshair(&frame.jpeg, p).ok()).unwrap_or_else(|| frame.jpeg.to_vec());
        std::fs::write(folder.join(&name), data)?;
        Ok(Some(name))
    }

    /// The newest tasks: id, text, result, folder.
    pub fn tasks(&self, limit: u32) -> Result<Vec<TaskRow>> {
        let g = self.lock();
        let mut stmt = g.db.prepare("SELECT id, text, result, folder FROM tasks ORDER BY id DESC LIMIT ?1")?;
        let rows = stmt.query_map([limit], |r| {
            Ok(TaskRow {
                id: r.get(0)?,
                text: r.get::<_, Option<String>>(1)?.unwrap_or_default(),
                result: r.get(2)?,
                folder: PathBuf::from(r.get::<_, Option<String>>(3)?.unwrap_or_default()),
            })
        })?;
        Ok(rows.collect::<rusqlite::Result<Vec<_>>>()?)
    }

    /// Every action row, oldest first.
    pub fn actions(&self) -> Result<Vec<ActionRow>> {
        let g = self.lock();
        let mut stmt = g.db.prepare("SELECT id, task, seq, line, frame_seq, status, error FROM actions ORDER BY id")?;
        let rows = stmt.query_map([], |r| {
            Ok(ActionRow {
                id: r.get(0)?,
                task: r.get(1)?,
                seq: r.get::<_, Option<i64>>(2)?.unwrap_or_default(),
                line: r.get::<_, Option<String>>(3)?.unwrap_or_default(),
                frame_seq: r.get(4)?,
                status: r.get::<_, Option<String>>(5)?.unwrap_or_default(),
                error: r.get(6)?,
            })
        })?;
        Ok(rows.collect::<rusqlite::Result<Vec<_>>>()?)
    }

    /// The status of one action row.
    pub fn status_of(&self, row: i64) -> Result<Option<String>> {
        let g = self.lock();
        Ok(g.db.query_row("SELECT status FROM actions WHERE id = ?1", [row], |r| r.get(0)).optional()?)
    }
}

impl JournalSink for Journal {
    /// The row id, or -1 when the row could not be written: then the caller
    /// must not send the command, since nothing would record it.
    fn before(&self, cmd: &Command, frame: Option<&Frame>) -> i64 {
        self.record_before(cmd, frame).unwrap_or(-1)
    }

    fn after(&self, row: i64, status: Status, error: &str) {
        let _ = self.record_after(row, status.as_str(), error);
    }

    fn frame(&self, frame: &Frame, tag: &str, point: Option<(i32, i32)>) {
        let _ = self.save_frame(frame, tag, point.map(|(x, y)| (x as f64, y as f64)));
    }

    fn trace(&self, record: Value) {
        let _ = self.write_trace(&record);
    }
}

/// The JPEG with a yellow-on-black ring and cross at `p`, re-encoded at quality 85.
fn crosshair(jpeg: &[u8], p: (f64, f64)) -> Result<Vec<u8>> {
    let mut img = image::load_from_memory_with_format(jpeg, image::ImageFormat::Jpeg)?.to_rgb8();
    let r = 8.max(img.width() / 80) as f64;
    for (w, colour) in [(5.0, Rgb([0, 0, 0])), (2.0, Rgb([255, 214, 0]))] {
        ring(&mut img, p, r, w, colour);
        bar(&mut img, (p.0 - 2.0 * r, p.1), (p.0 + 2.0 * r, p.1), w, colour);
        bar(&mut img, (p.0, p.1 - 2.0 * r), (p.0, p.1 + 2.0 * r), w, colour);
    }
    let mut out = Vec::new();
    image::codecs::jpeg::JpegEncoder::new_with_quality(&mut out, 85).encode_image(&img)?;
    Ok(out)
}

fn put(img: &mut RgbImage, x: i64, y: i64, c: Rgb<u8>) {
    if x >= 0 && y >= 0 && (x as u32) < img.width() && (y as u32) < img.height() {
        img.put_pixel(x as u32, y as u32, c);
    }
}

/// A circle outline `w` pixels thick, drawn inward from radius `r` (as PIL does).
fn ring(img: &mut RgbImage, p: (f64, f64), r: f64, w: f64, c: Rgb<u8>) {
    let (x0, x1) = ((p.0 - r - 1.0).floor() as i64, (p.0 + r + 1.0).ceil() as i64);
    let (y0, y1) = ((p.1 - r - 1.0).floor() as i64, (p.1 + r + 1.0).ceil() as i64);
    for y in y0..=y1 {
        for x in x0..=x1 {
            let d = ((x as f64 - p.0).powi(2) + (y as f64 - p.1).powi(2)).sqrt();
            if d <= r + 0.5 && d > r + 0.5 - w {
                put(img, x, y, c);
            }
        }
    }
}

/// A horizontal or vertical line `w` pixels wide.
fn bar(img: &mut RgbImage, a: (f64, f64), b: (f64, f64), w: f64, c: Rgb<u8>) {
    let half = ((w - 1.0) / 2.0).floor() as i64;
    let wi = w as i64;
    if a.1 == b.1 {
        let y = a.1.round() as i64 - half;
        for x in a.0.round() as i64..=b.0.round() as i64 {
            for dy in 0..wi {
                put(img, x, y + dy, c);
            }
        }
    } else {
        let x = a.0.round() as i64 - half;
        for y in a.1.round() as i64..=b.1.round() as i64 {
            for dx in 0..wi {
                put(img, x + dx, y, c);
            }
        }
    }
}

/// Frames in a task folder, in order: `NNNN-<tag>.jpg`.
pub fn frames_in(folder: &Path) -> Result<Vec<PathBuf>> {
    let mut frames: Vec<PathBuf> = std::fs::read_dir(folder)?
        .filter_map(|e| e.ok().map(|e| e.path()))
        .filter(|p| {
            let name = p.file_name().and_then(|n| n.to_str()).unwrap_or("");
            let b = name.as_bytes();
            b.len() >= 9 && b[..4].iter().all(u8::is_ascii_digit) && b[4] == b'-' && name.ends_with(".jpg")
        })
        .collect();
    frames.sort();
    Ok(frames)
}

/// The full path of a program on PATH, if any.
pub fn which(program: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    let names: Vec<String> =
        if cfg!(windows) { vec![format!("{program}.exe"), program.to_string()] } else { vec![program.to_string()] };
    std::env::split_paths(&path).flat_map(|dir| names.iter().map(move |n| dir.join(n))).find(|p| is_executable(p))
}

#[cfg(unix)]
fn is_executable(p: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    p.metadata().map(|m| m.is_file() && m.permissions().mode() & 0o111 != 0).unwrap_or(false)
}

#[cfg(not(unix))]
fn is_executable(p: &Path) -> bool {
    p.is_file()
}

/// Render a task folder's frames to an MP4 with ffmpeg, or a GIF without it.
pub fn export(folder: &Path, out: Option<&Path>, fps: f64) -> Result<PathBuf> {
    match which("ffmpeg") {
        Some(ffmpeg) => export_mp4(&ffmpeg, folder, out, fps),
        None => export_gif(folder, out, fps),
    }
}

fn absolute(p: &Path) -> PathBuf {
    if p.is_absolute() {
        p.to_path_buf()
    } else {
        std::env::current_dir().map(|d| d.join(p)).unwrap_or_else(|_| p.to_path_buf())
    }
}

/// ffmpeg's concat demuxer over the frames, each shown 1/fps seconds.
pub fn export_mp4(ffmpeg: &Path, folder: &Path, out: Option<&Path>, fps: f64) -> Result<PathBuf> {
    let folder = absolute(folder);
    let frames = frames_in(&folder)?;
    let last = frames.last().ok_or_else(|| JournalError::Other(format!("no frames in {}", folder.display())))?;
    let target = out.map(absolute).unwrap_or_else(|| folder.join("run.mp4"));
    let listing = folder.join("frames.txt");
    let name = |p: &PathBuf| p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let mut text: String = frames.iter().map(|f| format!("file '{}'\nduration {:.3}\n", name(f), 1.0 / fps)).collect();
    text.push_str(&format!("file '{}'\n", name(last)));
    std::fs::write(&listing, text)?;
    let status = std::process::Command::new(ffmpeg)
        .args(["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i"])
        .arg(&listing)
        .args(["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-pix_fmt", "yuv420p"])
        .arg(&target)
        .current_dir(&folder)
        .status();
    let _ = std::fs::remove_file(&listing);
    match status {
        Ok(s) if s.success() => Ok(target),
        Ok(s) => Err(JournalError::Other(format!("ffmpeg failed: {s}"))),
        Err(e) => Err(e.into()),
    }
}

/// An animated GIF of the frames, looping, each shown 1/fps seconds.
pub fn export_gif(folder: &Path, out: Option<&Path>, fps: f64) -> Result<PathBuf> {
    use image::codecs::gif::{GifEncoder, Repeat};
    use image::{Delay, Frame as GifFrame};
    let frames = frames_in(folder)?;
    if frames.is_empty() {
        return Err(JournalError::Other(format!("no frames in {}", folder.display())));
    }
    let target = out.map(Path::to_path_buf).unwrap_or_else(|| folder.join("run.gif"));
    let file = std::fs::File::create(&target)?;
    let mut enc = GifEncoder::new_with_speed(std::io::BufWriter::new(file), 10);
    enc.set_repeat(Repeat::Infinite)?;
    let delay = Delay::from_numer_denom_ms((1000.0 / fps) as u32, 1);
    for f in &frames {
        let img = image::load_from_memory_with_format(&std::fs::read(f)?, image::ImageFormat::Jpeg)?.to_rgba8();
        enc.encode_frame(GifFrame::from_parts(img, 0, 0, delay))?;
    }
    Ok(target)
}
