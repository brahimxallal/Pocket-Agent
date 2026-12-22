//! Which command lines may run, must be confirmed, or are refused.
//!
//! Rules are glob patterns over the command line as the brain wrote it, after
//! spaces are squeezed and case is folded. They are checked deny first, then
//! ask, then allow (the order Claude Code's permission rules use): the first
//! group with a match decides, and a deny anywhere beats an allow anywhere.
//! Policies only narrow: merging two keeps every deny and ask of both and the
//! lower mode.

use pocket_types::{same_keys, Mode};

use crate::glob::Glob;
use crate::pystr;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Verdict {
    Deny,
    Ask,
    Allow,
}

impl Verdict {
    pub fn as_str(&self) -> &'static str {
        match self {
            Verdict::Deny => "deny",
            Verdict::Ask => "ask",
            Verdict::Allow => "allow",
        }
    }
}

/// A policy table that doesn't hold, with where it came from.
#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct PolicyError(pub String);

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Policy {
    pub deny: Vec<Glob>,
    pub ask: Vec<Glob>,
    /// One list per source; a line must match each.
    pub allow: Vec<Vec<Glob>>,
    pub max_mode: Mode,
}

impl Default for Policy {
    fn default() -> Self {
        Policy { deny: vec![], ask: vec![], allow: vec![vec![Glob::new("*").expect("plain star")]], max_mode: Mode::Drive }
    }
}

fn norm(line: &str) -> String {
    pystr::split(&pystr::lower(line)).join(" ")
}

fn mode_name(v: &toml::Value) -> Option<Mode> {
    match v.as_str()? {
        "dry-run" => Some(Mode::DryRun),
        "drive" => Some(Mode::Drive),
        _ => None,
    }
}

impl Policy {
    /// From deny, ask and allow lists of patterns (normalised here) and a top mode.
    pub fn new(deny: &[&str], ask: &[&str], allow: &[&str], max_mode: Mode) -> Result<Policy, PolicyError> {
        let globs = |v: &[&str]| -> Result<Vec<Glob>, PolicyError> {
            v.iter().map(|p| Glob::new(&norm(p)).map_err(|e| PolicyError(e.to_string()))).collect()
        };
        Ok(Policy { deny: globs(deny)?, ask: globs(ask)?, allow: vec![globs(allow)?], max_mode })
    }

    /// A [policy] table: deny, ask, allow (lists of patterns) and max_mode.
    pub fn parse(raw: &toml::Table, at: &str) -> Result<Policy, PolicyError> {
        let mut unknown: Vec<&str> =
            raw.keys().map(String::as_str).filter(|k| !matches!(*k, "deny" | "ask" | "allow" | "max_mode")).collect();
        if !unknown.is_empty() {
            unknown.sort();
            return Err(PolicyError(format!("{at}: unknown policy key(s) {}", unknown.join(", "))));
        }
        let mut groups: Vec<Vec<Glob>> = Vec::with_capacity(3);
        for key in ["deny", "ask", "allow"] {
            let items: Vec<String> = match raw.get(key) {
                None if key == "allow" => vec!["*".into()],
                None => vec![],
                Some(toml::Value::Array(a)) => {
                    let strings: Option<Vec<String>> = a
                        .iter()
                        .map(|v| v.as_str().filter(|s| !pystr::strip(s).is_empty()).map(str::to_string))
                        .collect();
                    strings.ok_or_else(|| PolicyError(format!("{at}: {key} must be a list of patterns")))?
                }
                Some(_) => return Err(PolicyError(format!("{at}: {key} must be a list of patterns"))),
            };
            let globs = items
                .iter()
                .map(|p| Glob::new(&norm(p)).map_err(|e| PolicyError(format!("{at}: {key}: {e}"))))
                .collect::<Result<Vec<_>, _>>()?;
            groups.push(globs);
        }
        let max_mode = match raw.get("max_mode") {
            None => Mode::Drive,
            Some(v) => mode_name(v).ok_or_else(|| PolicyError(format!("{at}: max_mode must be dry-run or drive")))?,
        };
        let allow = groups.pop().unwrap_or_default();
        let ask = groups.pop().unwrap_or_default();
        let deny = groups.pop().unwrap_or_default();
        Ok(Policy { deny, ask, allow: vec![allow], max_mode })
    }

    /// Both policies at once: every deny and ask of both, every allow list, the lower mode.
    pub fn merge(&self, other: &Policy) -> Policy {
        Policy {
            deny: self.deny.iter().chain(&other.deny).cloned().collect(),
            ask: self.ask.iter().chain(&other.ask).cloned().collect(),
            allow: self.allow.iter().chain(&other.allow).cloned().collect(),
            max_mode: self.max_mode.min(other.max_mode),
        }
    }

    /// The verdict for a line and the rule that matched.
    pub fn decide(&self, line: &str) -> (Verdict, String) {
        let text = norm(line);
        let keys = same_keys(&text);
        // A rule about keys holds however the keys are written.
        let hit = |r: &Glob| r.matches(&text) || keys.as_ref().is_some_and(|k| r.matches(k) || same_keys(r.as_str()).as_ref() == Some(k));
        for (verdict, rules) in [(Verdict::Deny, &self.deny), (Verdict::Ask, &self.ask)] {
            if let Some(rule) = rules.iter().find(|r| hit(r)) {
                return (verdict, rule.as_str().to_string());
            }
        }
        for rules in &self.allow {
            if !rules.iter().any(hit) {
                return (Verdict::Deny, "(outside the allow list)".into());
            }
        }
        (Verdict::Allow, String::new())
    }
}
