//! Notice when Pocket is getting nowhere (DeskDive's repeat and progress guards).
//!
//! A model can click the same dead button forever. Two counts stop that: the
//! same action again and again with nothing to show for it, and several
//! different actions in a row that changed nothing on the screen.

use std::collections::VecDeque;

use pocket_types::{Command, Kind};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct GuardOptions {
    /// The same action may fail to change anything this many times.
    pub same: u32,
    /// Any actions in a row that changed nothing.
    pub idle: u32,
    /// The same action in a row, even when the screen changes each time.
    pub most: u32,
}

impl Default for GuardOptions {
    fn default() -> Self {
        GuardOptions { same: 2, idle: 5, most: 25 }
    }
}

#[derive(Default)]
pub struct Guards {
    pub o: GuardOptions,
    /// What was sent lately and whether it changed the screen.
    past: VecDeque<(String, bool)>,
}

/// Two clicks a few pixels apart are the same click.
fn print(cmd: &Command, size: (u32, u32)) -> String {
    let spot = |x: i32, y: i32| (x * 60 / size.0.max(1) as i32, y * 40 / size.1.max(1) as i32);
    match &cmd.kind {
        Kind::Click { x, y, button, count } => format!("click {:?} {button:?} {count}", spot(*x, *y)),
        Kind::Drag { x1, y1, x2, y2 } => format!("drag {:?} {:?}", spot(*x1, *y1), spot(*x2, *y2)),
        Kind::Scroll { x, y, dx, dy } => format!("scroll {:?} {} {}", spot(*x, *y), dx.signum(), dy.signum()),
        // Not the text itself: only what tells two typings apart.
        Kind::Type { text } => {
            use std::hash::{Hash, Hasher};
            let mut h = std::collections::hash_map::DefaultHasher::new();
            text.hash(&mut h);
            format!("type {:x}", h.finish())
        }
        _ => cmd.line.clone(),
    }
}

impl Guards {
    pub fn new(o: GuardOptions) -> Guards {
        Guards { o, past: VecDeque::new() }
    }

    /// A new task starts with a clean record.
    pub fn clear(&mut self) {
        self.past.clear();
    }

    /// Why this action should not be sent now, or None.
    pub fn stops(&self, cmd: &Command, size: (u32, u32)) -> Option<String> {
        if !cmd.posts_input() || matches!(cmd.kind, Kind::Release { .. }) {
            return None;
        }
        let p = print(cmd, size);
        let run = self.past.iter().rev().take_while(|(q, _)| *q == p).count() as u32;
        let dead = self.past.iter().rev().take_while(|(q, ok)| *q == p && !ok).count() as u32;
        if dead >= self.o.same {
            return Some(format!("no_progress: this did nothing {dead} times in a row; try something else"));
        }
        if run >= self.o.most {
            return Some(format!("no_progress: the same action {run} times in a row"));
        }
        let idle = self.past.iter().rev().take_while(|(_, ok)| !ok).count() as u32;
        (idle >= self.o.idle).then(|| format!("no_progress: the last {idle} actions changed nothing on the screen"))
    }

    /// Remember what became of an action.
    pub fn note(&mut self, cmd: &Command, size: (u32, u32), changed: bool) {
        // Moves and held keys show nothing by nature.
        if matches!(cmd.kind, Kind::Click { .. } | Kind::Drag { .. } | Kind::Scroll { .. } | Kind::Type { .. } | Kind::Press { .. }) {
            self.past.push_back((print(cmd, size), changed));
            while self.past.len() > 40 {
                self.past.pop_front();
            }
        }
    }

    /// After a stop for lack of progress the record starts over: the model was
    /// told, and gets one more run at it.
    pub fn forgive(&mut self) {
        self.past.clear();
    }
}
