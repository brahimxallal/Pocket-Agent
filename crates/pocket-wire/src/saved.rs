//! Saved tasks: a list of steps in a TOML file that Pocket can do again, with
//! different inputs, mostly without asking a model anything.
//!
//! ```toml
//! about = "Send a note in the team chat"
//!
//! [inputs]
//! note = "what to write"
//!
//! [[steps]]
//! click = "Type a message"     # words on the screen
//! [[steps]]
//! type = "{{note}}"
//! [[steps]]
//! click = "Send"
//!
//! [done]
//! shows = "sent"               # words the screen must show at the end
//! ```
//!
//! A step names what is written on the control, never a fixed place, so it
//! still works when the window has moved. Typed text is never saved by itself:
//! it becomes an input, because it may be a password.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use serde::Deserialize;

#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct SavedError(pub String);

#[derive(Clone, Debug, Default, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Step {
    /// The words on the control, or what it looks like when it has none.
    pub click: Option<String>,
    #[serde(rename = "type")]
    pub text: Option<String>,
    pub press: Option<String>,
    /// "down" or "up".
    pub scroll: Option<String>,
    pub notches: Option<u32>,
    /// Milliseconds.
    pub wait: Option<u32>,
    #[serde(default)]
    pub right: bool,
    #[serde(default)]
    pub double: bool,
    /// Where it was last time, x and y from 0 to 1000: only a hint for where to look first.
    pub near: Option<[f64; 2]>,
    /// Words that must be on the screen before the next step.
    pub shows: Option<String>,
}

#[derive(Clone, Debug, Default, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Done {
    /// Words the screen must show; read on this machine.
    pub shows: Option<String>,
    /// What finished looks like, for the model to judge.
    pub when: Option<String>,
}

#[derive(Clone, Debug, Default, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SavedTask {
    #[serde(skip)]
    pub name: String,
    #[serde(default)]
    pub about: String,
    /// Input name to what it is for.
    #[serde(default)]
    pub inputs: BTreeMap<String, String>,
    pub steps: Vec<Step>,
    #[serde(default)]
    pub done: Done,
}

/// A name that is safe as a file name: letters, digits, - and _.
pub fn good_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 60 && name.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

/// Every `{{name}}` in a text.
fn holes(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut rest = text;
    while let Some(i) = rest.find("{{") {
        let Some(j) = rest[i + 2..].find("}}") else { break };
        out.push(rest[i + 2..i + 2 + j].trim().to_string());
        rest = &rest[i + 2 + j + 2..];
    }
    out
}

impl Step {
    fn texts(&mut self) -> impl Iterator<Item = &mut String> {
        [self.click.as_mut(), self.text.as_mut(), self.shows.as_mut()].into_iter().flatten()
    }
}

impl SavedTask {
    pub fn parse(name: &str, text: &str) -> Result<SavedTask, SavedError> {
        let bad = |m: String| SavedError(format!("saved task {name}: {m}"));
        let mut t: SavedTask = toml::from_str(text).map_err(|e| bad(e.to_string().split_whitespace().collect::<Vec<_>>().join(" ")))?;
        t.name = name.to_string();
        if t.steps.is_empty() {
            return Err(bad("it has no steps".into()));
        }
        for (i, s) in t.steps.iter().enumerate() {
            let kinds = [s.click.is_some(), s.text.is_some(), s.press.is_some(), s.scroll.is_some(), s.wait.is_some()];
            if kinds.iter().filter(|k| **k).count() != 1 {
                return Err(bad(format!("step {} needs exactly one of click, type, press, scroll, wait", i + 1)));
            }
            if let Some(k) = &s.press {
                crate::parse(&format!("press {k}")).map_err(|e| bad(format!("step {}: {e}", i + 1)))?;
            }
            if s.scroll.as_deref().is_some_and(|d| d != "down" && d != "up") {
                return Err(bad(format!("step {}: scroll is \"down\" or \"up\"", i + 1)));
            }
        }
        let known: Vec<String> = t.inputs.keys().cloned().collect();
        let mut all: Vec<String> = holes(&t.about);
        for s in &mut t.steps {
            all.extend(s.texts().flat_map(|x| holes(x)));
        }
        if let Some(h) = all.iter().find(|h| !known.contains(h)) {
            return Err(bad(format!("{{{{{h}}}}} is not in [inputs]")));
        }
        Ok(t)
    }

    /// The inputs that still have no value in `set`.
    pub fn missing(&self, set: &BTreeMap<String, String>) -> Vec<String> {
        self.inputs.keys().filter(|k| !set.contains_key(*k)).cloned().collect()
    }

    /// The same task with its inputs filled in.
    pub fn filled(&self, set: &BTreeMap<String, String>) -> Result<SavedTask, SavedError> {
        if let Some(k) = set.keys().find(|k| !self.inputs.contains_key(*k)) {
            return Err(SavedError(format!("{} takes no input called {k}", self.name)));
        }
        let missing = self.missing(set);
        if !missing.is_empty() {
            return Err(SavedError(format!("{} needs {}: add --set {}=...", self.name, missing.join(", "), missing[0])));
        }
        // One pass over the original text, so a value that looks like {{another}} stays as it is.
        let fill = |text: &str| {
            let (mut out, mut rest) = (String::with_capacity(text.len()), text);
            while let Some(i) = rest.find("{{") {
                let Some(j) = rest[i + 2..].find("}}") else { break };
                out.push_str(&rest[..i]);
                out.push_str(set.get(rest[i + 2..i + 2 + j].trim()).map_or("", String::as_str));
                rest = &rest[i + 2 + j + 2..];
            }
            out + rest
        };
        let mut t = self.clone();
        t.about = fill(&t.about);
        for s in &mut t.steps {
            s.texts().for_each(|x| *x = fill(x));
        }
        t.done.shows = t.done.shows.as_deref().map(fill);
        t.done.when = t.done.when.as_deref().map(fill);
        Ok(t)
    }
}

/// The saved tasks in a folder, by file name.
pub fn list(folder: &Path) -> Vec<Result<SavedTask, SavedError>> {
    let mut files: Vec<PathBuf> = std::fs::read_dir(folder)
        .map(|d| d.flatten().map(|e| e.path()).filter(|p| p.extension().is_some_and(|x| x == "toml")).collect())
        .unwrap_or_default();
    files.sort();
    files.iter().filter_map(|p| p.file_stem().and_then(|s| s.to_str())).map(|n| load(folder, n)).collect()
}

pub fn load(folder: &Path, name: &str) -> Result<SavedTask, SavedError> {
    if !good_name(name) {
        return Err(SavedError(format!("{name:?} is not a task name: use letters, digits, - and _")));
    }
    let path = folder.join(format!("{name}.toml"));
    let text = std::fs::read_to_string(&path).map_err(|_| SavedError(format!("no saved task at {}", path.display())))?;
    SavedTask::parse(name, &text)
}

fn quote(s: &str) -> String {
    toml::Value::String(s.to_string()).to_string()
}

/// Write a task as a file a person will want to edit.
pub fn write(t: &SavedTask) -> String {
    let mut out = format!("about = {}\n", quote(&t.about));
    if !t.inputs.is_empty() {
        out.push_str("\n[inputs]\n");
        t.inputs.iter().for_each(|(k, v)| out.push_str(&format!("{k} = {}\n", quote(v))));
    }
    for s in &t.steps {
        out.push_str("\n[[steps]]\n");
        let mut line = |k: &str, v: String| out.push_str(&format!("{k} = {v}\n"));
        if let Some(v) = &s.click {
            line("click", quote(v));
        }
        if let Some(v) = &s.text {
            line("type", quote(v));
        }
        if let Some(v) = &s.press {
            line("press", quote(v));
        }
        if let Some(v) = &s.scroll {
            line("scroll", quote(v));
        }
        if let Some(v) = s.notches {
            line("notches", v.to_string());
        }
        if let Some(v) = s.wait {
            line("wait", v.to_string());
        }
        if s.right {
            line("right", "true".into());
        }
        if s.double {
            line("double", "true".into());
        }
        if let Some([x, y]) = s.near {
            line("near", format!("[{x:.0}, {y:.0}]"));
        }
        if let Some(v) = &s.shows {
            line("shows", quote(v));
        }
    }
    if t.done != Done::default() {
        out.push_str("\n[done]\n");
        t.done.shows.iter().for_each(|v| out.push_str(&format!("shows = {}\n", quote(v))));
        t.done.when.iter().for_each(|v| out.push_str(&format!("when = {}\n", quote(v))));
    }
    out
}
