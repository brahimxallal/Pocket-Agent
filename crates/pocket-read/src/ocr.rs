//! Reading text off the screen: PP-OCRv6 (small) on the pure-Rust rten runtime.
//!
//! Two models. The first marks where text is, the second reads one line of it.
//! Both come from PaddleOCR (Apache-2.0), exported to ONNX by RapidOCR
//! (Apache-2.0); see CREDITS.md for the files and their hashes. They read
//! English, French and about 40 more languages in Latin letters, plus Chinese
//! and Japanese. They do not read Arabic: Arabic text comes back as nothing
//! readable, and the gate then treats the button as one it can't read.

use rten::{Model, RunOptions};
use rten_tensor::prelude::*;
use rten_tensor::NdTensor;

use crate::pixels::{Area, Pixels};
use crate::ReadError;

/// One line of text and where it is.
#[derive(Clone, Debug, PartialEq)]
pub struct Line {
    pub text: String,
    /// 0..1: how sure the reader is, averaged over the letters.
    pub conf: f32,
    pub area: Area,
}

#[derive(Clone, Debug)]
pub struct OcrOptions {
    /// Lines read with less than this are dropped.
    pub min_conf: f32,
    /// A pixel counts as text above this.
    pub pixel: f32,
    /// A whole box counts above this.
    pub box_conf: f32,
}

impl Default for OcrOptions {
    fn default() -> Self {
        OcrOptions { min_conf: 0.5, pixel: 0.3, box_conf: 0.5 }
    }
}

const REC_H: usize = 48;
/// The reader model was trained on lines at least this wide.
const REC_MIN_W: usize = 320;
const REC_MAX_W: usize = 2400;

pub struct Ocr {
    det: Model,
    rec: Model,
    alphabet: Vec<String>,
    pub o: OcrOptions,
}

#[cfg(feature = "embed-models")]
static DET: &[u8] = include_bytes!("../models/PP-OCRv6_det_small.onnx");
#[cfg(feature = "embed-models")]
static REC: &[u8] = include_bytes!("../models/PP-OCRv6_rec_small.onnx");
static ALPHABET: &str = include_str!("../models/alphabet.txt");

fn bad(e: impl std::fmt::Display) -> ReadError {
    ReadError(format!("the text reader: {e}"))
}

impl Ocr {
    /// With the models built into this program.
    #[cfg(feature = "embed-models")]
    pub fn embedded(o: OcrOptions) -> Result<Ocr, ReadError> {
        Ocr::with(Model::load_static_slice(DET).map_err(bad)?, Model::load_static_slice(REC).map_err(bad)?, o)
    }

    /// With the two model files in `folder`.
    pub fn from_folder(folder: &std::path::Path, o: OcrOptions) -> Result<Ocr, ReadError> {
        let load = |name: &str| Model::load_file(folder.join(name)).map_err(|e| bad(format!("{name}: {e}")));
        Ocr::with(load("PP-OCRv6_det_small.onnx")?, load("PP-OCRv6_rec_small.onnx")?, o)
    }

    fn with(det: Model, rec: Model, o: OcrOptions) -> Result<Ocr, ReadError> {
        // The model's classes: a blank, the alphabet, a space.
        let mut alphabet = vec![String::new()];
        // Git on Windows may turn line ends into "\r\n"; the letters must not carry the "\r".
        alphabet.extend(ALPHABET.split('\n').map(|c| c.trim_end_matches('\r').to_string()));
        alphabet.push(" ".into());
        Ok(Ocr { det, rec, alphabet, o })
    }

    /// Every line of text in `area` of the picture. `scale` enlarges it first:
    /// small screen text is found better at 2 to 3 times its size.
    pub fn lines(&self, px: &Pixels, area: Area, scale: f32) -> Result<Vec<Line>, ReadError> {
        let boxes = self.boxes(px, area, scale)?;
        let mut out = Vec::with_capacity(boxes.len());
        for b in boxes {
            let (text, conf) = self.read(px, b)?;
            if conf >= self.o.min_conf && !text.trim().is_empty() {
                out.push(Line { text: text.trim().to_string(), conf, area: b });
            }
        }
        Ok(out)
    }

    /// Where text is, as boxes in frame pixels, top to bottom then left to right.
    pub fn boxes(&self, px: &Pixels, area: Area, scale: f32) -> Result<Vec<Area>, ReadError> {
        let a = area.clipped(px.w, px.h);
        if a.w() < 4 || a.h() < 4 {
            return Ok(Vec::new());
        }
        // The model needs sides that are multiples of 32.
        let side = |n: i32| (((n as f32 * scale / 32.0).round() as usize).max(1) * 32).min(2048);
        let (w, h) = (side(a.w()), side(a.h()));
        let mut data = vec![0f32; 3 * w * h];
        px.planes(a, w, h, &mut data, w);
        let input = NdTensor::from_data([1, 3, h, w], data);
        let out = self.det.run_one(input.view().into(), None::<RunOptions>).map_err(bad)?;
        let map: NdTensor<f32, 4> = out.try_into().map_err(bad)?;
        let [_, _, mh, mw] = map.shape();
        let probs = map.data().ok_or_else(|| bad("an output with gaps"))?;
        let (sx, sy) = (a.w() as f32 / mw as f32, a.h() as f32 / mh as f32);
        let mut boxes: Vec<Area> = blobs(probs, mw, mh, self.o.pixel, self.o.box_conf)
            .into_iter()
            .map(|b| {
                // The model marks a shrunk core of each line: grow it back.
                let (bw, bh) = (b.w() as f32, b.h() as f32);
                let d = bw * bh * 1.6 / (2.0 * (bw + bh));
                Area::new(
                    a.x0 + ((b.x0 as f32 - d) * sx).floor() as i32,
                    a.y0 + ((b.y0 as f32 - d) * sy).floor() as i32,
                    a.x0 + ((b.x1 as f32 + d) * sx).ceil() as i32,
                    a.y0 + ((b.y1 as f32 + d) * sy).ceil() as i32,
                )
                .clipped(px.w, px.h)
            })
            .filter(|b| b.w() >= 3 && b.h() >= 4)
            .collect();
        boxes.sort_by_key(|b| (b.centre().1 / 8, b.x0));
        Ok(boxes)
    }

    /// Read one line of text.
    pub fn read(&self, px: &Pixels, b: Area) -> Result<(String, f32), ReadError> {
        let b = b.clipped(px.w, px.h);
        let inner = ((REC_H as f32 * b.w() as f32 / b.h().max(1) as f32).ceil() as usize).clamp(8, REC_MAX_W);
        let w = inner.max(REC_MIN_W);
        let mut data = vec![0f32; 3 * w * REC_H];
        px.planes(b, inner, REC_H, &mut data, w);
        let input = NdTensor::from_data([1, 3, REC_H, w], data);
        let out = self.rec.run_one(input.view().into(), None::<RunOptions>).map_err(bad)?;
        let probs: NdTensor<f32, 3> = out.try_into().map_err(bad)?;
        let [_, steps, classes] = probs.shape();
        if classes != self.alphabet.len() {
            return Err(bad(format!("{classes} classes for an alphabet of {}", self.alphabet.len())));
        }
        let flat = probs.data().ok_or_else(|| bad("an output with gaps"))?;
        // CTC: the best class of each step, repeats merged, blanks dropped.
        let (mut text, mut sum, mut n, mut last) = (String::new(), 0f32, 0u32, 0usize);
        for s in 0..steps {
            let row = &flat[s * classes..(s + 1) * classes];
            let (best, p) = row.iter().enumerate().fold((0, f32::MIN), |m, (i, &v)| if v > m.1 { (i, v) } else { m });
            if best != 0 && best != last {
                text.push_str(&self.alphabet[best]);
                sum += p;
                n += 1;
            }
            last = best;
        }
        Ok((text, if n == 0 { 0.0 } else { sum / n as f32 }))
    }
}

/// Connected blobs of `probs > pixel` whose mean is over `mean`, as boxes.
fn blobs(probs: &[f32], w: usize, h: usize, pixel: f32, mean: f32) -> Vec<Area> {
    let mut seen = vec![false; w * h];
    let mut out = Vec::new();
    let mut stack = Vec::new();
    for start in 0..w * h {
        if seen[start] || probs[start] <= pixel {
            continue;
        }
        seen[start] = true;
        stack.push(start);
        let (mut x0, mut y0, mut x1, mut y1) = (w, h, 0, 0);
        let (mut sum, mut n) = (0f32, 0u32);
        while let Some(i) = stack.pop() {
            let (x, y) = (i % w, i / w);
            (x0, y0, x1, y1) = (x0.min(x), y0.min(y), x1.max(x + 1), y1.max(y + 1));
            sum += probs[i];
            n += 1;
            for ny in y.saturating_sub(1)..(y + 2).min(h) {
                for nx in x.saturating_sub(1)..(x + 2).min(w) {
                    let j = ny * w + nx;
                    if !seen[j] && probs[j] > pixel {
                        seen[j] = true;
                        stack.push(j);
                    }
                }
            }
        }
        if n >= 6 && (x1 - x0) >= 3 && (y1 - y0) >= 2 && sum / n as f32 >= mean {
            out.push(Area::new(x0 as i32, y0 as i32, x1 as i32, y1 as i32));
        }
    }
    out
}
