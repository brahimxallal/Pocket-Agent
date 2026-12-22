//! `pocket calibrate`: does the pointer land where Pocket sends it?
//!
//! It sends the pointer to five places, looks for it in the HDMI picture each
//! time, and presses nothing. When every place is off the same way (overscan
//! in the capture, a stretched resolution), it prints the one line that
//! corrects it.

use std::time::{Duration, Instant};

use anyhow::{anyhow, bail, Result};
use pocket_gate::{mapped, Planned};
use pocket_types::{Mode, PointerSeen};

use crate::app::Pocket;

const PLACES: [(f64, f64); 5] = [(0.2, 0.2), (0.8, 0.2), (0.5, 0.5), (0.2, 0.8), (0.8, 0.8)];

/// The straight line through (sent, seen) pairs: seen = a * sent + b.
pub fn fit(pairs: &[(f64, f64)]) -> Option<(f64, f64)> {
    let n = pairs.len() as f64;
    let (mx, my) = (pairs.iter().map(|p| p.0).sum::<f64>() / n, pairs.iter().map(|p| p.1).sum::<f64>() / n);
    let var: f64 = pairs.iter().map(|p| (p.0 - mx).powi(2)).sum();
    if pairs.len() < 2 || var < 1e-6 {
        return None;
    }
    let a = pairs.iter().map(|p| (p.0 - mx) * (p.1 - my)).sum::<f64>() / var;
    (a > 0.2).then_some((a, my - a * mx))
}

pub async fn run(p: &Pocket) -> Result<bool> {
    let reader = p.gate.screen().reader.ok_or_else(|| anyhow!("turn the [reader] on: it finds the pointer"))?;
    if p.gate.mode_for(p.cfg.mode) == Mode::DryRun {
        bail!("mode is dry-run, so nothing would move; set mode = \"drive\"");
    }
    let mut before = p.eyes.latest(Duration::from_secs(3)).await.ok_or_else(|| anyhow!("no frame from the capture"))?;
    let (w, h) = before.size();
    let spot = |(x, y): (f64, f64)| ((x * w as f64) as i32, (y * h as f64) as i32);
    let map = p.cfg.act.pointer_map; // a correction already in the config is part of what is measured
    let batch: Vec<Planned> = PLACES
        .iter()
        .map(|&q| spot(q))
        .map(|(x, y)| pocket_wire::parse(&format!("move {x} {y}")).map(Planned::new).map_err(|e| anyhow!("{e}")))
        .collect::<Result<_>>()?;
    let ok = p.gate.review(&batch, Some(&before), Mode::Drive).await;
    if !ok.ok {
        bail!("{}", ok.reason);
    }
    println!("picture {w}x{h}\n{:>12}  {:>12}", "sent to", "seen at");
    let (mut xs, mut ys, mut worst, mut from) = (Vec::new(), Vec::new(), 0f64, None);
    for (plan, q) in batch.iter().zip(PLACES) {
        let goal = spot(q);
        let r = p.gate.hands().run(&mapped(&plan.command, (w, h), map), (w, h), Mode::Drive, None).await;
        if !r.ok {
            bail!("the board refused the move: {}", r.error);
        }
        let (start, mut last) = (Instant::now(), Instant::now());
        let mut seen = None;
        while start.elapsed() < Duration::from_secs(2) {
            let Some(f) = p.frames.next_frame(Some(last), Duration::from_secs(1)).await else { break };
            last = f.captured;
            // Asked about the far corner, it says exactly where the tip is, also when it is nearly right.
            let far = spot((if q.0 < 0.6 { 0.97 } else { 0.03 }, if q.1 < 0.6 { 0.97 } else { 0.03 }));
            let got = match reader.pointer(&before, &f, far, from).await {
                PointerSeen::Elsewhere { x, y } => Some((x, y)),
                _ => match reader.pointer(&before, &f, goal, from).await {
                    PointerSeen::OnTarget => Some(goal),
                    _ => None,
                },
            };
            if got.is_some() {
                // Twice in a row, so a frame caught halfway doesn't count.
                if got == seen {
                    before = f;
                    break;
                }
                seen = got;
            }
        }
        from = seen;
        match seen {
            Some((x, y)) => {
                println!("{:>5},{:<6}  {x:>5},{y:<6}", goal.0, goal.1);
                worst = worst.max(((x - goal.0) as f64 / w as f64).abs()).max(((y - goal.1) as f64 / h as f64).abs());
                xs.push((q.0, x as f64 / w as f64));
                ys.push((q.1, y as f64 / h as f64));
            }
            None => println!("{:>5},{:<6}  not found", goal.0, goal.1),
        }
    }
    if xs.len() < 4 {
        println!("The pointer showed up in {} of 5 places. Is it hidden, or is something moving on the screen?", xs.len());
        return Ok(false);
    }
    if worst < 0.01 {
        println!("The pointer lands where it is sent.");
        return Ok(true);
    }
    println!("The pointer is off by up to {:.1}% of the screen.", worst * 100.0);
    println!("First check that the PC shows one screen only and that the capture fills the picture edge to edge.");
    if let (Some((ax, bx)), Some((ay, by))) = (fit(&xs), fit(&ys)) {
        // What was sent already went through the old correction: put the two together.
        let [ox, px, oy, py] = map.unwrap_or([1.0, 0.0, 1.0, 0.0]);
        let (ax, bx, ay, by) = (ax * ox, ax * px + bx, ay * oy, ay * py + by);
        println!("If that is right, put this in pocket.toml and run calibrate again:\n[act]\npointer_map = [{ax:.4}, {bx:.4}, {ay:.4}, {by:.4}]");
    }
    Ok(false)
}
