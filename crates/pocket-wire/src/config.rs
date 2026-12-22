//! Read pocket.toml once, at the edge, into typed settings.
//!
//! Everything a setup changes (which adapter fills each seam, its options,
//! button meanings) lives in the file. The session states, the safety rules and
//! the wire formats are deliberately not configurable: they are the contract.
//! Unknown sections and options are errors, so a typo never passes silently.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use pocket_types::{Intent, Mode};
use serde::de::DeserializeOwned;
use serde::Deserialize;

use crate::policy::Policy;
use crate::pystr;

/// HID can't act in the background: it is a real keyboard and mouse.
pub const MODES: [&str; 2] = ["dry-run", "drive"];
pub const GESTURES: [&str; 4] = ["hold", "single", "double", "long"];
pub const INTENTS: [&str; 4] = ["no", "stop", "talk", "yes"];
const SECTIONS: [&str; 16] = [
    "mode", "brain", "frames", "input", "indicators", "controls", "policy", "skills", "gate", "journal", "eyes", "act",
    "fast", "ears", "reader", "tasks",
];

#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct ConfigError(pub String);

fn err<T>(msg: impl Into<String>) -> Result<T, ConfigError> {
    Err(ConfigError(msg.into()))
}

/// Which adapter fills a seam, and its own options.
#[derive(Clone, Debug, PartialEq)]
pub struct AdapterSpec {
    pub use_: String,
    pub options: toml::Table,
}

impl AdapterSpec {
    pub fn new(use_: impl Into<String>) -> Self {
        AdapterSpec { use_: use_.into(), options: toml::Table::new() }
    }

    /// The options as the adapter's own type. Give the type
    /// `#[serde(deny_unknown_fields)]` so a typo is an error.
    pub fn options_as<T: DeserializeOwned>(&self, at: &str) -> Result<T, ConfigError> {
        toml::Value::Table(self.options.clone())
            .try_into()
            .map_err(|e| ConfigError(format!("[{at}] use = {}: {}", pystr::repr(&self.use_), one_line(&e.to_string()))))
    }
}

fn one_line(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct SkillsConfig {
    pub paths: Vec<PathBuf>,
    /// Packs on for every task; `pocket run --skill` adds more.
    pub use_: Vec<String>,
}

fn d_gate_timeout() -> f64 {
    30.0
}
fn d_approvers() -> Vec<String> {
    vec!["node-mac".into()]
}
fn d_true() -> bool {
    true
}
fn d_ask() -> String {
    "ask".into()
}
fn d_look() -> String {
    "look".into()
}

/// [gate]: the floor and node approvals.
#[derive(Clone, Debug, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GateOptions {
    #[serde(default)]
    pub autonomous: bool,
    #[serde(default = "d_gate_timeout")]
    pub timeout_s: f64,
    /// Who may answer; "serial-press" adds a wired eyes node. "terminal" asks where `pocket run`
    /// was started, and only works on the simulator: on a real PC the yes comes from a node.
    #[serde(default = "d_approvers")]
    pub approvers: Vec<String>,
    #[serde(default = "d_true")]
    pub recheck: bool,
    /// More globs that always ask, on top of the built-in floor.
    #[serde(default)]
    pub extra_floor: Vec<String>,
    /// In autonomous mode: "ask" or "allow" clicks with no named target.
    #[serde(default = "d_ask")]
    pub unlabeled_clicks: String,
    /// In autonomous mode, a control with no readable words: "look" shows the
    /// model a close-up and nothing else, "ask" asks a person, "allow" clicks.
    #[serde(default = "d_look")]
    pub icons: String,
    /// The same choice for a button whose words are not known to be harmless.
    #[serde(default = "d_look")]
    pub unknown_buttons: String,
    /// The same choice for a link, a menu line or a row whose words are not known to be harmless.
    #[serde(default = "d_look")]
    pub links: String,
}

impl Default for GateOptions {
    fn default() -> Self {
        GateOptions {
            autonomous: false,
            timeout_s: 30.0,
            approvers: d_approvers(),
            recheck: true,
            extra_floor: vec![],
            unlabeled_clicks: d_ask(),
            icons: d_look(),
            unknown_buttons: d_look(),
            links: d_look(),
        }
    }
}

fn d_journal_folder() -> String {
    "~/.pocket/journal".into()
}

/// [journal]: the write-ahead record. `folder = "off"` keeps nothing, and is
/// refused unless `unsafe_no_journal = true` is set too.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct JournalOptions {
    #[serde(default = "d_journal_folder")]
    pub folder: String,
    /// Typed text is stored as its length only unless this is true.
    #[serde(default)]
    pub keep_typing: bool,
    #[serde(default = "d_true")]
    pub keep_frames: bool,
}

impl Default for JournalOptions {
    fn default() -> Self {
        JournalOptions { folder: d_journal_folder(), keep_typing: false, keep_frames: true }
    }
}

fn d_noise() -> u32 {
    14
}
fn d_min_cells() -> u32 {
    2
}
fn d_blink_cells() -> u32 {
    3
}
fn d_settle() -> u32 {
    2
}
fn d_fine_noise() -> u32 {
    40
}
fn d_big() -> u32 {
    8
}

/// [eyes]: change and settle signals.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EyesOptions {
    /// Brightness levels (0-255) a cell must move to count.
    #[serde(default = "d_noise")]
    pub noise: u32,
    /// Fewer changed cells than this is noise.
    #[serde(default = "d_min_cells")]
    pub min_cells: u32,
    /// A change this small that flips back is a cursor blink.
    #[serde(default = "d_blink_cells")]
    pub blink_cells: u32,
    /// This many quiet frames in a row = settled.
    #[serde(default = "d_settle")]
    pub settle_frames: u32,
    /// The fine grid (for a few typed letters) needs a bigger jump per cell.
    #[serde(default = "d_fine_noise")]
    pub fine_noise: u32,
    /// This much of the screen changing at once (percent) is a new page or a
    /// dialog, so it counts as a click's effect wherever the click was.
    #[serde(default = "d_big")]
    pub big_percent: u32,
}

impl Default for EyesOptions {
    fn default() -> Self {
        EyesOptions { noise: 14, min_cells: 2, blink_cells: 3, settle_frames: 2, fine_noise: 40, big_percent: 8 }
    }
}

fn d_max_age() -> f64 {
    30.0
}
fn d_chunk() -> u32 {
    32
}
fn d_verify() -> f64 {
    1.5
}
fn d_on() -> String {
    "on".into()
}
fn d_pointer() -> f64 {
    0.9
}
fn d_same() -> u32 {
    2
}
fn d_idle() -> u32 {
    5
}
fn d_most() -> u32 {
    25
}

/// [act]: frame-bound action batches.
#[derive(Clone, Debug, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActOptions {
    /// A plan older than this is refused outright.
    #[serde(default = "d_max_age")]
    pub max_frame_age_s: f64,
    #[serde(default = "d_chunk")]
    pub chunk_chars: u32,
    /// How long to wait for an action's change to show.
    #[serde(default = "d_verify")]
    pub verify_s: f64,
    /// True: a click with no visible effect stops the batch.
    #[serde(default)]
    pub stop_on_no_change: bool,
    /// Look for the real pointer on the target before a click: "on" refuses a
    /// click when it went somewhere else, "strict" also when it can't be seen.
    #[serde(default = "d_on")]
    pub pointer_check: String,
    /// How long to wait for the pointer to show up.
    #[serde(default = "d_pointer")]
    pub pointer_s: f64,
    /// Hold back typing when the click before it showed no effect.
    #[serde(default = "d_true")]
    pub hold_typing: bool,
    /// The same action may change nothing this many times.
    #[serde(default = "d_same")]
    pub same_action: u32,
    /// This many actions in a row may change nothing.
    #[serde(default = "d_idle")]
    pub idle_actions: u32,
    /// The same action in a row, even when the screen changes each time.
    #[serde(default = "d_most")]
    pub most_repeats: u32,
    /// [ax, bx, ay, by] from `pocket calibrate`, when the pointer lands off.
    #[serde(default)]
    pub pointer_map: Option<[f64; 4]>,
}

impl Default for ActOptions {
    fn default() -> Self {
        ActOptions {
            max_frame_age_s: d_max_age(),
            chunk_chars: d_chunk(),
            verify_s: d_verify(),
            stop_on_no_change: false,
            pointer_check: d_on(),
            pointer_s: d_pointer(),
            hold_typing: true,
            same_action: d_same(),
            idle_actions: d_idle(),
            most_repeats: d_most(),
            pointer_map: None,
        }
    }
}

/// [reader]: reading the words on the screen, on this machine.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReaderOptions {
    #[serde(default = "d_true")]
    pub enabled: bool,
    /// A folder with the two text models; empty uses the ones built in.
    #[serde(default)]
    pub models: String,
    /// Without the reader the gate has only the model's word for what a button
    /// is. Autonomous mode is refused then, unless this is true.
    #[serde(default)]
    pub unsafe_no_reader: bool,
}

impl Default for ReaderOptions {
    fn default() -> Self {
        ReaderOptions { enabled: true, models: String::new(), unsafe_no_reader: false }
    }
}

/// [fast]: the phrase table. Extra phrases keep the file's order.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FastOptions {
    pub enabled: bool,
    pub phrases: Vec<(String, Vec<String>)>,
}

impl Default for FastOptions {
    fn default() -> Self {
        FastOptions { enabled: true, phrases: vec![] }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct PocketConfig {
    pub mode: Mode,
    pub brain: AdapterSpec,
    pub frames: AdapterSpec,
    pub input: AdapterSpec,
    pub indicators: Vec<AdapterSpec>,
    /// Gesture ("hold", "single", "double", "long") to intent.
    pub controls: HashMap<String, Intent>,
    pub policy: Policy,
    pub skills: SkillsConfig,
    pub gate: GateOptions,
    /// None when `folder = "off"`.
    pub journal: Option<JournalOptions>,
    pub eyes: EyesOptions,
    pub act: ActOptions,
    pub fast: FastOptions,
    pub ears: Option<AdapterSpec>,
    pub reader: ReaderOptions,
    /// [tasks] folder: where `pocket save` keeps tasks to do again.
    pub tasks: PathBuf,
}

fn py_value(v: &toml::Value) -> String {
    match v {
        toml::Value::String(s) => pystr::repr(s),
        other => other.to_string(),
    }
}

fn spec(raw: &toml::Value, at: &str) -> Result<AdapterSpec, ConfigError> {
    let Some(t) = raw.as_table() else { return err(format!("[{at}] needs use = \"<adapter name>\"")) };
    match t.get("use").and_then(toml::Value::as_str) {
        Some(u) if !u.is_empty() => {
            let options = t.iter().filter(|(k, _)| *k != "use").map(|(k, v)| (k.clone(), v.clone())).collect();
            Ok(AdapterSpec { use_: u.to_string(), options })
        }
        _ => err(format!("[{at}] needs use = \"<adapter name>\"")),
    }
}

/// Check option names against the allowed list, then read the typed table.
fn options<T: DeserializeOwned>(raw: &toml::Table, at: &str, allowed: &[&str]) -> Result<T, ConfigError> {
    let mut unknown: Vec<&str> = raw.keys().map(String::as_str).filter(|k| !allowed.contains(k)).collect();
    if !unknown.is_empty() {
        unknown.sort();
        let mut names = allowed.to_vec();
        names.sort();
        return err(format!("[{at}] unknown option(s) {}; allowed: {}", unknown.join(", "), names.join(", ")));
    }
    toml::Value::Table(raw.clone()).try_into().map_err(|e| ConfigError(format!("[{at}] {}", one_line(&e.to_string()))))
}

fn string_list(v: Option<&toml::Value>) -> Option<Vec<String>> {
    match v {
        None => Some(vec![]),
        Some(toml::Value::Array(a)) => a.iter().map(|x| x.as_str().map(str::to_string)).collect(),
        Some(_) => None,
    }
}

fn fast_phrases(raw: &toml::Value) -> Result<Vec<(String, Vec<String>)>, ConfigError> {
    let Some(t) = raw.as_table() else { return err("[fast] phrases is a table: \"words\" = [\"command line\", ...]") };
    t.iter()
        .map(|(k, v)| match string_list(Some(v)).filter(|_| v.is_array()) {
            Some(lines) => Ok((k.clone(), lines)),
            None => err(format!("[fast] {} must be a list of command lines", pystr::repr(k))),
        })
        .collect()
}

/// A parsed pocket.toml table, checked. Skill paths are kept as written;
/// [`load`] resolves them against the file's folder.
pub fn parse(raw: &toml::Table) -> Result<PocketConfig, ConfigError> {
    let mut unknown: Vec<&str> = raw.keys().map(String::as_str).filter(|k| !SECTIONS.contains(k)).collect();
    if !unknown.is_empty() {
        unknown.sort();
        return err(format!("unknown section(s): {}", unknown.join(", ")));
    }
    let mode = match raw.get("mode") {
        None => Mode::DryRun,
        Some(toml::Value::String(s)) if s == "dry-run" => Mode::DryRun,
        Some(toml::Value::String(s)) if s == "drive" => Mode::Drive,
        Some(v) => return err(format!("mode must be one of {}, not {}", MODES.join(", "), py_value(v))),
    };
    for required in ["brain", "frames", "input"] {
        if !raw.contains_key(required) {
            return err(format!("missing [{required}]"));
        }
    }
    let indicators = match raw.get("indicators") {
        None => vec![],
        Some(toml::Value::Array(a)) => a.clone(),
        Some(_) => return err("indicators must be a list: use [[indicators]]"),
    };
    let controls_raw = match raw.get("controls") {
        None => toml::Table::new(),
        Some(toml::Value::Table(t)) => t.clone(),
        Some(_) => return err("[controls] maps a gesture to an intent"),
    };
    let mut controls = HashMap::new();
    for (gesture, intent) in &controls_raw {
        if !GESTURES.contains(&gesture.as_str()) {
            return err(format!("[controls] unknown gesture {}; use {}", pystr::repr(gesture), GESTURES.join(", ")));
        }
        let parsed = match intent.as_str() {
            Some("talk") => Intent::Talk,
            Some("stop") => Intent::Stop,
            Some("yes") => Intent::Yes,
            Some("no") => Intent::No,
            _ => {
                return err(format!("[controls] {gesture} = {}; intents are {}", py_value(intent), INTENTS.join(", ")))
            }
        };
        controls.insert(gesture.clone(), parsed);
    }
    // A long press on any node stops the agent unless the file maps it to something else:
    // with no [controls] a node could otherwise never stop anything.
    controls.entry("long".to_string()).or_insert(Intent::Stop);
    let policy_raw = match raw.get("policy") {
        None => toml::Table::new(),
        Some(toml::Value::Table(t)) => t.clone(),
        Some(_) => return err("[policy] is a table: deny, ask, allow, max_mode"),
    };
    let skills_raw = match raw.get("skills") {
        None => toml::Table::new(),
        Some(toml::Value::Table(t)) if t.keys().all(|k| k == "paths" || k == "use") => t.clone(),
        Some(_) => return err("[skills] takes paths = [...] and use = [...]"),
    };
    let mut skill_lists = Vec::with_capacity(2);
    for key in ["paths", "use"] {
        match string_list(skills_raw.get(key)) {
            Some(v) => skill_lists.push(v),
            None => return err(format!("[skills] {key} must be a list of strings")),
        }
    }
    let mut tables: HashMap<&str, toml::Table> = HashMap::new();
    for table in ["gate", "journal", "eyes", "act", "fast", "reader"] {
        match raw.get(table) {
            None => {
                tables.insert(table, toml::Table::new());
            }
            Some(toml::Value::Table(t)) => {
                tables.insert(table, t.clone());
            }
            Some(_) => return err(format!("[{table}] must be a table")),
        }
    }
    let brain = spec(&raw["brain"], "brain")?;
    let frames = spec(&raw["frames"], "frames")?;
    let input = spec(&raw["input"], "input")?;
    let indicators = indicators
        .iter()
        .enumerate()
        .map(|(i, item)| spec(item, &format!("indicators {}", i + 1)))
        .collect::<Result<Vec<_>, _>>()?;
    let ears = raw.get("ears").map(|e| spec(e, "ears")).transpose()?;
    let policy = Policy::parse(&policy_raw, "[policy]").map_err(|e| ConfigError(e.0))?;

    let gate: GateOptions = options(
        &tables["gate"],
        "gate",
        &["autonomous", "timeout_s", "approvers", "recheck", "extra_floor", "unlabeled_clicks", "icons", "unknown_buttons", "links"],
    )?;
    for (name, v) in [("icons", &gate.icons), ("unknown_buttons", &gate.unknown_buttons), ("links", &gate.links)] {
        if !["look", "ask", "allow"].contains(&v.as_str()) {
            return err(format!("[gate] {name} is look, ask or allow"));
        }
    }
    let reader: ReaderOptions = options(&tables["reader"], "reader", &["enabled", "models", "unsafe_no_reader"])?;
    if gate.autonomous && mode == Mode::Drive && !reader.enabled && !reader.unsafe_no_reader {
        return err("[gate] autonomous = true needs the [reader]: without it a risky button is only as safe as the \
                    model's name for it; add unsafe_no_reader = true to [reader] if you really mean it");
    }
    let real = !["sim", "fake"].contains(&input.use_.as_str());
    if real && gate.approvers.iter().any(|a| a == "terminal") {
        return err("[gate] approvers: \"terminal\" is for the simulator; a real PC needs a node, where no program can press for you");
    }
    if gate.unlabeled_clicks != "ask" && gate.unlabeled_clicks != "allow" {
        return err("[gate] unlabeled_clicks is ask or allow");
    }
    let mut jraw = tables["journal"].clone();
    let unsafe_no_journal = match jraw.remove("unsafe_no_journal") {
        None => false,
        Some(toml::Value::Boolean(b)) => b,
        Some(_) => return err("[journal] unsafe_no_journal is true or false"),
    };
    let journal = if jraw.get("folder").and_then(toml::Value::as_str) == Some("off") {
        // No write-ahead record: after a crash nobody knows what reached the PC.
        if !unsafe_no_journal {
            return err("[journal] folder = \"off\" keeps no record of what was sent; \
                        add unsafe_no_journal = true if you really mean it");
        }
        None
    } else {
        Some(options(&jraw, "journal", &["folder", "keep_typing", "keep_frames", "unsafe_no_journal"])?)
    };
    let eyes = options(&tables["eyes"], "eyes", &["noise", "min_cells", "blink_cells", "settle_frames", "fine_noise", "big_percent"])?;
    let act: ActOptions = options(
        &tables["act"],
        "act",
        &[
            "max_frame_age_s", "chunk_chars", "verify_s", "stop_on_no_change", "pointer_check", "pointer_s", "hold_typing",
            "same_action", "idle_actions", "most_repeats", "pointer_map",
        ],
    )?;
    if !["on", "strict", "off"].contains(&act.pointer_check.as_str()) {
        return err("[act] pointer_check is on, strict or off");
    }
    if act.same_action == 0 || act.idle_actions == 0 || act.most_repeats == 0 {
        return err("[act] same_action, idle_actions and most_repeats must be above 0");
    }
    if act.pointer_map.is_some_and(|[ax, bx, ay, by]| ![ax, ay].iter().all(|a| (0.5..=2.0).contains(a)) || ![bx, by].iter().all(|b| (-0.5..=0.5).contains(b))) {
        return err("[act] pointer_map is the line `pocket calibrate` prints: [ax, bx, ay, by]");
    }
    let tasks = match raw.get("tasks") {
        None => PathBuf::from("~/.pocket/tasks"),
        Some(toml::Value::Table(t)) if t.keys().all(|k| k == "folder") => match t.get("folder") {
            None => PathBuf::from("~/.pocket/tasks"),
            Some(toml::Value::String(s)) if !s.is_empty() => PathBuf::from(s),
            Some(_) => return err("[tasks] folder is a path"),
        },
        Some(_) => return err("[tasks] takes folder"),
    };
    let fraw = &tables["fast"];
    let mut extra: Vec<&str> = fraw.keys().map(String::as_str).filter(|k| *k != "enabled" && *k != "phrases").collect();
    if !extra.is_empty() {
        extra.sort();
        return err(format!("[fast] takes enabled and phrases, not {}", extra.join(", ")));
    }
    let enabled = match fraw.get("enabled") {
        None => true,
        Some(toml::Value::Boolean(b)) => *b,
        Some(_) => return err("[fast] enabled is true or false"),
    };
    let phrases = fraw.get("phrases").map(fast_phrases).transpose()?.unwrap_or_default();

    let use_ = skill_lists.pop().unwrap_or_default();
    let paths = skill_lists.pop().unwrap_or_default().into_iter().map(PathBuf::from).collect();
    Ok(PocketConfig {
        mode,
        brain,
        frames,
        input,
        indicators,
        controls,
        policy,
        skills: SkillsConfig { paths, use_ },
        gate,
        journal,
        eyes,
        act,
        fast: FastOptions { enabled, phrases },
        ears,
        reader,
        tasks,
    })
}

/// Only [fast] phrases, read in file order (a toml::Table sorts its keys).
#[derive(Deserialize)]
struct PhraseOrder {
    #[serde(default)]
    fast: Option<FastOrder>,
}

#[derive(Deserialize)]
struct FastOrder {
    #[serde(default)]
    phrases: Option<OrderedKeys>,
}

struct OrderedKeys(Vec<String>);

impl<'de> Deserialize<'de> for OrderedKeys {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct V;
        impl<'de> serde::de::Visitor<'de> for V {
            type Value = OrderedKeys;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a table")
            }
            fn visit_map<A: serde::de::MapAccess<'de>>(self, mut m: A) -> Result<OrderedKeys, A::Error> {
                let mut keys = Vec::new();
                while let Some((k, _)) = m.next_entry::<String, serde::de::IgnoredAny>()? {
                    keys.push(k);
                }
                Ok(OrderedKeys(keys))
            }
        }
        d.deserialize_map(V)
    }
}

/// pocket.toml text. Relative skill paths resolve against `base` when given.
pub fn parse_str(text: &str, base: Option<&Path>) -> Result<PocketConfig, ConfigError> {
    parse_text(text, base, "pocket.toml")
}

fn parse_text(text: &str, base: Option<&Path>, name: &str) -> Result<PocketConfig, ConfigError> {
    let raw: toml::Table = toml::from_str(text).map_err(|e| ConfigError(format!("{name}: {}", one_line(&e.to_string()))))?;
    let mut cfg = parse(&raw)?;
    if let Ok(PhraseOrder { fast: Some(FastOrder { phrases: Some(OrderedKeys(order)) }) }) = toml::from_str(text) {
        let mut by_key: HashMap<String, Vec<String>> = cfg.fast.phrases.drain(..).collect();
        cfg.fast.phrases = order.into_iter().filter_map(|k| by_key.remove(&k).map(|v| (k, v))).collect();
    }
    if let Some(base) = base {
        for p in cfg.skills.paths.iter_mut() {
            if p.is_relative() {
                *p = base.join(&*p);
            }
        }
    }
    Ok(cfg)
}

/// Read and check pocket.toml. Skill folders are relative to the config
/// file, not to wherever pocket was started.
pub fn load(path: impl AsRef<Path>) -> Result<PocketConfig, ConfigError> {
    let path = path.as_ref();
    let text = std::fs::read_to_string(path).map_err(|e| ConfigError(format!("{}: {e}", path.display())))?;
    let full = std::fs::canonicalize(path).unwrap_or_else(|_| {
        std::env::current_dir().map(|d| d.join(path)).unwrap_or_else(|_| path.to_path_buf())
    });
    let base = full.parent().map(Path::to_path_buf).unwrap_or_default();
    parse_text(&text, Some(&base), &path.display().to_string())
}
