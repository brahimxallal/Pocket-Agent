//! Waiting for words to show up on the screen.

use std::time::{Duration, Instant};

use pocket_eyes::Eyes;
use pocket_types::{Frame, ScreenReader};

/// Folded, with single spaces and no punctuation: what two readings of the same words share.
pub fn plain(s: &str) -> String {
    let f = crate::screen::fold(s);
    f.split(|c: char| !c.is_alphanumeric()).filter(|w| !w.is_empty()).collect::<Vec<_>>().join(" ")
}

/// Read the screen until `words` stand on it, starting with `from`. A small line can appear
/// without the picture changing much, so the newest frame is read again every second even when
/// nothing seems to move, and once more at the end.
pub async fn wait_for_words(eyes: &Eyes, reader: &dyn ScreenReader, words: &str, from: &Frame, timeout: Duration) -> Option<Frame> {
    let want = format!(" {} ", plain(words));
    if want.trim().is_empty() {
        return Some(from.clone());
    }
    let deadline = Instant::now() + timeout;
    let mut frame = from.clone();
    loop {
        // Joined, so words that run over two lines count too.
        let lines = reader.lines(&frame, None).await.unwrap_or_default();
        let all = lines.iter().map(|l| plain(&l.text)).collect::<Vec<_>>().join(" ");
        if format!(" {all} ").contains(&want) {
            return Some(frame);
        }
        let left = deadline.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return None;
        }
        frame = match eyes.wait_fine_change(&frame, left.min(Duration::from_secs(1))).await {
            Some(f) => f,
            None => eyes.frames.next_frame(Some(Instant::now()), Duration::from_secs(1)).await?,
        };
    }
}
