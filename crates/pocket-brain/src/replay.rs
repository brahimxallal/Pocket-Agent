//! Doing a saved task again.
//!
//! Each step names words on the screen. The text reader finds them on this
//! machine, so a task that worked before runs with no model call. Every action
//! still goes through the gate and the same checks as any other. When a step
//! can't be found or changes nothing, the normal loop takes over from there,
//! knowing what is already done. The model then sees `{{note}}`, not the value:
//! Pocket fills it in itself, after a person has seen where it goes. (An input
//! that names something to click is different: the model has to look for it, so
//! it is told. And whatever is on the screen goes to the model with the picture.)

use std::collections::BTreeMap;
use std::time::Duration;

use pocket_gate::words::{plain, wait_for_words};
use pocket_gate::{plan_rect, Planned, ONE_RISKY};
use pocket_types::{Frame, State, Status, TextLine};
use pocket_wire::saved::{SavedTask, Step};
use serde_json::json;

use crate::act::Action;
use crate::fast_brain::{Inner, Stuck};
use crate::model::first;

/// The line that says `words`: the only one that is exactly it, else the only one that holds it.
/// With `near`, the one closest to it when several fit and it stands close.
fn pick<'a>(lines: &'a [TextLine], words: &str, near: Option<(i32, i32)>, reach: i32) -> Option<&'a TextLine> {
    let want = plain(words);
    if want.is_empty() {
        return None;
    }
    let exact: Vec<&TextLine> = lines.iter().filter(|l| plain(&l.text) == want).collect();
    let holds: Vec<&TextLine> = lines.iter().filter(|l| format!(" {} ", plain(&l.text)).contains(&format!(" {want} "))).collect();
    for found in [exact, holds] {
        match found[..] {
            [] => continue,
            [l] => return Some(l),
            _ => {
                let (x, y) = near?;
                let far = |l: &&TextLine| ((l.area.0 + l.area.2) / 2 - x).abs() + ((l.area.1 + l.area.3) / 2 - y).abs();
                return found.iter().copied().filter(|l| far(l) <= reach).min_by_key(far);
            }
        }
    }
    None
}

/// What a step does, for the history and the check. Only ever called on the
/// saved form, where a typed text is the name of an input.
fn told(s: &Step) -> String {
    match s {
        Step { click: Some(c), .. } => format!("click \"{c}\""),
        Step { text: Some(t), .. } => format!("type \"{t}\""),
        Step { press: Some(k), .. } => format!("press {k}"),
        Step { scroll: Some(d), .. } => format!("scroll {d}"),
        Step { wait: Some(ms), .. } => format!("wait {ms}"),
        _ => String::new(),
    }
}

impl Inner {
    async fn settled_after(&self, after: Option<&Frame>) -> Result<Frame, Stuck> {
        self.p.eyes.wait_settled(after, self.settle()).await.ok_or_else(|| Stuck("no frame from the capture".into()))
    }

    /// Where the words of a step are: close to last time first, then the whole screen, then the model.
    async fn find_words(&self, step: &Step, frame: &Frame) -> Result<(i32, i32), Stuck> {
        let words = step.click.as_deref().unwrap_or_default();
        let (w, h) = (frame.width as i32, frame.height as i32);
        let near = step.near.map(|[x, y]| ((x / 1000.0 * w as f64) as i32, (y / 1000.0 * h as f64) as i32));
        if let Some(reader) = self.p.gate.screen().reader {
            let mut areas = vec![None];
            if let Some((x, y)) = near {
                areas.insert(0, Some((x - w / 8, y - h / 10, x + w / 8, y + h / 10)));
            }
            for area in areas {
                let lines = reader.lines(frame, area).await.unwrap_or_default();
                if let Some(l) = pick(&lines, words, near, w / 12) {
                    return Ok(((l.area.0 + l.area.2) / 2, (l.area.1 + l.area.3) / 2));
                }
            }
        }
        self.ground(words, frame).await
    }

    /// Wait until the words are on the screen.
    async fn wait_words(&self, words: &str, frame: &Frame, timeout: Duration) -> Option<Frame> {
        let reader = self.p.gate.screen().reader?;
        wait_for_words(&self.p.eyes, reader.as_ref(), words, frame, timeout).await
    }

    pub(crate) async fn replay(&self, raw: &SavedTask, set: &BTreeMap<String, String>) -> Result<String, Stuck> {
        let t = raw.filled(set).map_err(|e| Stuck(e.0))?;
        self.remember_typed(&set.values().map(|x| json!({"type": x})).collect::<Vec<_>>());
        self.remember_typed(&t.steps.iter().filter_map(|s| s.text.as_ref()).map(|x| json!({"type": x})).collect::<Vec<_>>());
        let mut frame = self.settled_after(None).await?;
        let mut i = 0;
        let mut why = String::new();
        while i < t.steps.len() {
            self.state(State::Thinking, &format!("{} {}/{}", t.name, i + 1, t.steps.len())).await;
            // A click and the typing after it go out as one batch, so they are approved once.
            let mut batch = Vec::new();
            let mut end = i;
            while end < t.steps.len() && (end == i || t.steps[end].click.is_none()) && batch.len() < self.o.max_actions {
                let s = &t.steps[end];
                let action = match s {
                    Step { click: Some(c), .. } => Action::Click { label: c.clone(), bbox: None, right: s.right, double: s.double },
                    Step { text: Some(x), .. } => Action::Type { text: x.clone() },
                    Step { press: Some(k), .. } => Action::Press { keys: k.clone() },
                    Step { scroll: Some(d), .. } => {
                        Action::Scroll { down: d == "down", notches: s.notches.unwrap_or(3).clamp(1, 15) as i32, label: String::new(), bbox: None }
                    }
                    _ => Action::Wait { ms: s.wait.unwrap_or(0).min(10_000) },
                };
                let point = match s.click {
                    Some(_) => match self.find_words(s, &frame).await {
                        Ok(p) => Some(p),
                        Err(Stuck(e)) => {
                            why = e;
                            break;
                        }
                    },
                    // A scroll goes where it went last time: the list under it, not the middle of the page.
                    None => s.near.map(|[x, y]| ((x / 1000.0 * frame.width as f64) as i32, (y / 1000.0 * frame.height as f64) as i32)),
                };
                let p = action.planned(&frame, point).map_err(Stuck)?;
                let rect = plan_rect(&p.command, &frame);
                batch.push(Planned { rect, ..p });
                end += 1;
                if s.shows.is_some() {
                    break;
                }
            }
            if batch.is_empty() {
                break;
            }
            let res = self.act(batch, &frame, &t.name, "saved").await;
            if res.error.starts_with("declined_by_user") || res.error.starts_with("denied_by_policy") {
                return Err(Stuck(res.error));
            }
            let ran = res.outcomes.iter().take_while(|o| matches!(o.status, Status::Sent | Status::Confirmed)).count();
            let seen = res.frame.clone();
            if res.error == ONE_RISKY && ran > 0 {
                i += ran; // approved up to there; the rest goes out as a batch of its own
                frame = self.settled_after(seen.as_ref()).await?;
                continue;
            }
            if !res.ok {
                i += ran;
                why = res.error;
                break;
            }
            if let (Some(c), false) = (raw.steps[i].click.as_deref(), self.p.actor.landed()) {
                why = format!("the click on \"{c}\" changed nothing");
                break;
            }
            i = end;
            frame = self.settled_after(seen.as_ref()).await?;
            if let Some(words) = t.steps[i - 1].shows.as_deref() {
                match self.wait_words(words, &frame, Duration::from_secs(8)).await {
                    Some(f) => frame = f,
                    None => {
                        // As it was saved: an input's name, not its value.
                        why = format!("\"{}\" did not show up", raw.steps[i - 1].shows.as_deref().unwrap_or_default());
                        break;
                    }
                }
            }
        }
        self.trace(json!({"event": "replayed", "task": t.name, "steps": t.steps.len(), "done": i, "why": why}));
        if i == t.steps.len() && why.is_empty() {
            if let Some(words) = t.done.shows.as_deref() {
                match self.wait_words(words, &frame, Duration::from_secs(8)).await {
                    Some(_) => return Ok(format!("the screen shows \"{words}\"")),
                    None => why = format!("\"{}\" did not show up at the end", raw.done.shows.as_deref().unwrap_or_default()),
                }
            } else if t.done.when.is_none() && !self.o.check {
                return Ok(format!("{} steps done", t.steps.len()));
            }
        }
        // The normal loop finishes it, or only checks it when every step ran. It works from the task as
        // it was saved, with the names of the inputs in place of their values.
        let goal = raw.done.when.as_ref().map(|w| format!("\nIt is finished when: {w}")).unwrap_or_default();
        let left = &raw.steps[i..];
        let mut task = if raw.about.is_empty() { raw.name.replace(['-', '_'], " ") } else { raw.about.clone() };
        task.push_str(&goal);
        if !left.is_empty() {
            let steps: Vec<String> = left.iter().map(told).collect();
            task.push_str(&format!("\nSteps left, as they went last time: {}", steps.join("; ")));
        }
        if !set.is_empty() {
            task.push_str("\nWrite an input as {{its name}} in a \"type\" action, exactly like that; the real text is filled in for you.");
        }
        let did: Vec<String> = raw.steps[..i].iter().map(told).collect();
        if !why.is_empty() {
            self.say(&format!("{}: {}. I'll go on by looking at the screen.", raw.name, first(&why, 80)));
        }
        self.fast_from(&task, did, why, left.is_empty(), set.clone()).await
    }
}
