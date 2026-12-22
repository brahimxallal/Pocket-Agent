//! Reads the target PC's own screen, on this machine, with no model call.
//!
//! - [`Ocr`]: text on the screen (PP-OCRv6 on the pure-Rust rten runtime).
//! - [`target`]: the control under a click and the words on it. The gate uses
//!   those words, so a button can't get past the floor by being called
//!   something else.
//! - [`pointer`]: whether the mouse pointer is where it was sent.
//!
//! [`Reader`] puts them behind the `ScreenReader` seam and remembers the last
//! few answers, so asking twice about the same frame costs nothing.

pub mod ocr;
pub mod pixels;
pub mod pointer;
pub mod target;

use std::collections::VecDeque;
use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use pocket_types::{Frame, PointerSeen, ScreenReader, Seen, TextLine, WantsMore};

pub use ocr::{Line, Ocr, OcrOptions};
pub use pixels::{Area, Pixels};
pub use pointer::Pointer;
pub use target::{Target, TargetOptions};

#[derive(Clone, Debug, thiserror::Error)]
#[error("{0}")]
pub struct ReadError(pub String);

type FrameKey = (u32, usize);
/// The frame, the point, and whether the words around were asked for.
type SeenKey = (FrameKey, (i32, i32));

/// The frame and the part of it that was read (None: all of it).
type LinesKey = (FrameKey, Option<(i32, i32, i32, i32)>);

/// A small keep-the-newest cache.
struct Recent<K, V> {
    max: usize,
    items: Mutex<VecDeque<(K, V)>>,
}

impl<K: PartialEq + Clone, V: Clone> Recent<K, V> {
    fn new(max: usize) -> Self {
        Recent { max, items: Mutex::new(VecDeque::new()) }
    }
    fn get(&self, k: &K) -> Option<V> {
        self.items.lock().unwrap().iter().find(|(q, _)| q == k).map(|(_, v)| v.clone())
    }
    fn put(&self, k: K, v: V) {
        let mut g = self.items.lock().unwrap();
        g.push_back((k, v));
        while g.len() > self.max {
            g.pop_front();
        }
    }
}

struct Core {
    ocr: Ocr,
    o: TargetOptions,
    frames: Recent<FrameKey, Option<Arc<Pixels>>>,
    seen: Recent<SeenKey, Seen>,
    lines: Recent<LinesKey, Vec<TextLine>>,
}

impl Core {
    fn pixels(&self, f: &Frame) -> Option<Arc<Pixels>> {
        let key = (f.crc, f.jpeg.len());
        if let Some(p) = self.frames.get(&key) {
            return p;
        }
        let p = Pixels::from_jpeg(&f.jpeg).map(Arc::new);
        self.frames.put(key, p.clone());
        p
    }
}

/// The `ScreenReader` Pocket uses.
#[derive(Clone)]
pub struct Reader {
    core: Arc<Core>,
}

impl Reader {
    pub fn new(ocr: Ocr, o: TargetOptions) -> Reader {
        Reader {
            core: Arc::new(Core { ocr, o, frames: Recent::new(6), seen: Recent::new(32), lines: Recent::new(4) }),
        }
    }

    #[cfg(feature = "embed-models")]
    pub fn embedded() -> Result<Reader, ReadError> {
        Ok(Reader::new(Ocr::embedded(OcrOptions::default())?, TargetOptions::default()))
    }

    async fn off<T: Send + 'static>(&self, f: impl FnOnce(&Core) -> T + Send + 'static) -> Option<T> {
        let core = self.core.clone();
        tokio::task::spawn_blocking(move || f(&core)).await.ok()
    }
}

fn four(a: Area) -> (i32, i32, i32, i32) {
    (a.x0, a.y0, a.x1, a.y1)
}

#[async_trait]
impl ScreenReader for Reader {
    async fn target(&self, frame: &Frame, at: (i32, i32), more: WantsMore) -> Option<Seen> {
        let key = ((frame.crc, frame.jpeg.len()), at);
        if let Some(s) = self.core.seen.get(&key) {
            return Some(s);
        }
        let f = frame.clone();
        let seen = self
            .off(move |c| {
                let px = c.pixels(&f)?;
                match target::read(&c.ocr, &px, at.0, at.1, &c.o, more) {
                    Ok(t) => Some(Seen { text: t.text, word: t.word, around: t.around, control: t.control.map(four), row: t.row, ink: t.ink, area: t.area.map(four) }),
                    Err(e) => {
                        tracing::warn!("{e}");
                        None
                    }
                }
            })
            .await??;
        self.core.seen.put(key, seen.clone());
        Some(seen)
    }

    async fn lines(&self, frame: &Frame, area: Option<(i32, i32, i32, i32)>) -> Option<Vec<TextLine>> {
        let key = ((frame.crc, frame.jpeg.len()), area);
        if let Some(l) = self.core.lines.get(&key) {
            return Some(l);
        }
        let f = frame.clone();
        let lines = self
            .off(move |c| {
                let px = c.pixels(&f)?;
                let whole = area.is_none();
                let a = area.map_or(Area::new(0, 0, px.w as i32, px.h as i32), |a| Area::new(a.0, a.1, a.2, a.3));
                // The whole screen is read at its own size: enlarging it would take seconds.
                let scale = if whole { (1080.0 / px.h as f32).clamp(1.0, 1.5) } else { target::read_scale(&c.o, px.h) };
                c.ocr.lines(&px, a, scale).ok().map(|l| {
                    l.into_iter().map(|l| TextLine { text: l.text, conf: l.conf, area: four(l.area) }).collect::<Vec<_>>()
                })
            })
            .await??;
        self.core.lines.put(key, lines.clone());
        Some(lines)
    }

    async fn pointer(&self, before: &Frame, after: &Frame, to: (i32, i32), from: Option<(i32, i32)>) -> PointerSeen {
        let (a, b) = (before.clone(), after.clone());
        let found = self
            .off(move |c| Some(pointer::find(&*c.pixels(&a)?, &*c.pixels(&b)?, to, from)))
            .await
            .flatten()
            .unwrap_or(Pointer::Unseen);
        match found {
            Pointer::OnTarget => PointerSeen::OnTarget,
            Pointer::Elsewhere { x, y } => PointerSeen::Elsewhere { x, y },
            Pointer::Unseen => PointerSeen::Unseen,
        }
    }

    async fn same(&self, planned: &Frame, now: &Frame, at: (i32, i32), pointer: Option<(i32, i32)>, more: WantsMore) -> bool {
        if planned.crc == now.crc && planned.jpeg.len() == now.jpeg.len() {
            return true;
        }
        let Some(s) = self.target(planned, at, more).await else { return false };
        let area = |a: Option<(i32, i32, i32, i32)>| a.map(|a| Area::new(a.0, a.1, a.2, a.3));
        let t = Target { text: s.text, control: area(s.control), area: area(s.area), ..Default::default() };
        let (a, b) = (planned.clone(), now.clone());
        self.off(move |c| {
            let (a, b) = (c.pixels(&a)?, c.pixels(&b)?);
            target::same(&c.ocr, &a, &b, &t, at, pointer, &c.o).ok()
        })
        .await
        .flatten()
        .unwrap_or(false) // when unsure, it changed
    }

    async fn differs(&self, a: &Frame, b: &Frame, area: (i32, i32, i32, i32)) -> bool {
        if a.crc == b.crc && a.jpeg.len() == b.jpeg.len() {
            return false;
        }
        let (a, b) = (a.clone(), b.clone());
        self.off(move |c| {
            let (Some(a), Some(b)) = (c.pixels(&a), c.pixels(&b)) else { return true };
            pixels::differ(&a, &b, Area::new(area.0, area.1, area.2, area.3))
        })
        .await
        .unwrap_or(true) // when unsure, it changed
    }
}
