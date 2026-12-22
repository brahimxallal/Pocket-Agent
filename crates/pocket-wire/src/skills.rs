//! Skill packs: a role for the agent (a helpdesk tech, a reviewer...) as a folder.
//!
//! A pack is an Agent Skills folder (agentskills.io/specification, the format
//! of anthropics/skills and openai/skills): SKILL.md with YAML frontmatter
//! (`name`, `description`, optional `license`, `compatibility`, `metadata`) and
//! the instructions as its body. Pocket adds one optional sidecar,
//! `pocket.toml`, for what the spec's frontmatter can't hold (its `metadata` is
//! strings only):
//!
//! ```toml
//! [policy]
//! max_mode = "dry-run"                 # a pack can only lower the mode
//! deny = ["press win+r", "type *powershell*"]
//! ask  = ["press enter", "click * right*"]
//! ```
//!
//! Only names and descriptions are read at start; a pack's body is read when
//! the pack is used (the spec's "progressive disclosure"). Packs add
//! instructions and rules; they never add code, so loading one runs nothing.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use serde_yaml::Value;

use crate::policy::Policy;
use crate::pystr;

/// About the spec's 5,000-token advice for a SKILL.md body.
pub const MAX_BODY_CHARS: usize = 20_000;

#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct SkillError(pub String);

fn err<T>(msg: impl Into<String>) -> Result<T, SkillError> {
    Err(SkillError(msg.into()))
}

#[derive(Clone, Debug, PartialEq)]
pub struct Skill {
    pub name: String,
    pub description: String,
    pub path: PathBuf,
    pub policy: Policy,
}

impl Skill {
    /// The instructions: SKILL.md after the frontmatter, read now.
    pub fn body(&self) -> Result<String, SkillError> {
        let text = read(&self.path.join("SKILL.md"))?;
        let (_, body) = split(&text, &self.path)?;
        let body = pystr::strip(body);
        if pystr::len(body) > MAX_BODY_CHARS {
            return err(format!(
                "{}: SKILL.md body is over {MAX_BODY_CHARS} characters; move detail to references/",
                self.name
            ));
        }
        Ok(body.to_string())
    }
}

fn read(path: &Path) -> Result<String, SkillError> {
    std::fs::read_to_string(path).map_err(|e| SkillError(format!("{}: {e}", path.display())))
}

fn split<'a>(text: &'a str, at: &Path) -> Result<(serde_yaml::Mapping, &'a str), SkillError> {
    if !text.starts_with("---") {
        return err(format!("{}: SKILL.md must start with YAML frontmatter", at.display()));
    }
    let Some(end) = text[3..].find("\n---").map(|i| i + 3) else {
        return err(format!("{}: SKILL.md frontmatter is not closed", at.display()));
    };
    let meta: Value =
        serde_yaml::from_str(&text[3..end]).map_err(|e| SkillError(format!("{}: frontmatter: {e}", at.display())))?;
    let meta = match meta {
        Value::Mapping(m) => m,
        // Python: `yaml.safe_load(...) or {}` turns empty and falsy values into {}.
        Value::Null => Default::default(),
        Value::Bool(false) => Default::default(),
        Value::Number(n) if n.as_f64() == Some(0.0) => Default::default(),
        Value::String(s) if s.is_empty() => Default::default(),
        Value::Sequence(s) if s.is_empty() => Default::default(),
        _ => return err(format!("{}: frontmatter must be a mapping", at.display())),
    };
    Ok((meta, &text[end + 4..]))
}

fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name.split('-').all(|part| !part.is_empty() && part.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()))
}

/// One pack folder, checked against the spec.
pub fn load_skill(folder: &Path) -> Result<Skill, SkillError> {
    let text = read(&folder.join("SKILL.md"))?;
    let (meta, _) = split(&text, folder)?;
    let at = folder.display();
    let get = |k: &str| meta.get(Value::String(k.into()));
    let name = match get("name") {
        Some(Value::String(s)) if (1..=64).contains(&pystr::len(s)) && valid_name(s) => s.clone(),
        _ => return err(format!("{at}: name must be 1-64 lowercase letters, digits and single hyphens")),
    };
    let folder_name = folder.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    if name != folder_name {
        return err(format!("{at}: name {} must match the folder name", pystr::repr(&name)));
    }
    let description = match get("description") {
        Some(Value::String(s)) if (1..=1024).contains(&pystr::len(s)) => s.clone(),
        _ => return err(format!("{at}: description must be 1-1024 characters")),
    };
    match get("compatibility") {
        None | Some(Value::Null) => {}
        Some(Value::String(s)) if (1..=500).contains(&pystr::len(s)) => {}
        _ => return err(format!("{at}: compatibility must be 1-500 characters")),
    }
    let metadata_ok = match get("metadata") {
        None => true,
        Some(Value::Mapping(m)) => m.iter().all(|(k, v)| k.is_string() && v.is_string()),
        _ => false,
    };
    if !metadata_ok {
        return err(format!("{at}: metadata must map strings to strings"));
    }
    let mut policy = Policy::default();
    let sidecar = folder.join("pocket.toml");
    if sidecar.exists() {
        let sat = sidecar.display().to_string();
        let raw: toml::Table = toml::from_str(&read(&sidecar)?).map_err(|e| SkillError(format!("{sat}: {e}")))?;
        let mut unknown: Vec<&str> = raw.keys().map(String::as_str).filter(|k| *k != "policy").collect();
        if !unknown.is_empty() {
            unknown.sort();
            return err(format!("{sat}: unknown section(s) {}", unknown.join(", ")));
        }
        let table = match raw.get("policy") {
            None => toml::Table::new(),
            Some(toml::Value::Table(t)) => t.clone(),
            Some(_) => return err(format!("{sat}: [policy] must be a table")),
        };
        policy = Policy::parse(&table, &sat).map_err(|e| SkillError(e.0))?;
    }
    Ok(Skill { name, description, path: folder.to_path_buf(), policy })
}

/// Every pack under the configured folders, by name.
#[derive(Clone, Debug, Default)]
pub struct Library {
    pub skills: BTreeMap<String, Skill>,
}

impl Library {
    pub fn new<P: AsRef<Path>>(folders: &[P]) -> Result<Library, SkillError> {
        let mut skills = BTreeMap::new();
        for base in folders {
            let base = base.as_ref();
            if !base.is_dir() {
                return err(format!("skills folder {} does not exist", base.display()));
            }
            let entries = std::fs::read_dir(base).map_err(|e| SkillError(format!("{}: {e}", base.display())))?;
            let mut subs: Vec<PathBuf> =
                entries.filter_map(|e| e.ok().map(|e| e.path())).filter(|p| p.join("SKILL.md").is_file()).collect();
            subs.sort();
            for sub in subs {
                let skill = load_skill(&sub)?;
                if skills.contains_key(&skill.name) {
                    return err(format!("two packs are named {}", pystr::repr(&skill.name)));
                }
                skills.insert(skill.name.clone(), skill);
            }
        }
        Ok(Library { skills })
    }

    pub fn get(&self, name: &str) -> Result<&Skill, SkillError> {
        self.skills.get(name).ok_or_else(|| {
            let have: Vec<&str> = self.skills.keys().map(String::as_str).collect();
            let have = if have.is_empty() { "none".to_string() } else { have.join(", ") };
            SkillError(format!("no skill pack named {}; have: {have}", pystr::repr(name)))
        })
    }

    /// The global policy narrowed by each named pack's rules.
    pub fn policy_with(&self, base: &Policy, names: &[String]) -> Result<Policy, SkillError> {
        names.iter().try_fold(base.clone(), |p, n| Ok(p.merge(&self.get(n)?.policy)))
    }

    /// The task as the brain gets it: each chosen pack's instructions, then the task.
    pub fn task_text(&self, text: &str, names: &[String]) -> Result<String, SkillError> {
        if names.is_empty() {
            return Ok(text.to_string());
        }
        let mut blocks = Vec::with_capacity(names.len() + 1);
        for name in names {
            let s = self.get(name)?;
            blocks.push(format!("Skill {}:\n{}", s.name, s.body()?));
        }
        blocks.push(format!("Task: {text}"));
        Ok(blocks.join("\n\n"))
    }
}
