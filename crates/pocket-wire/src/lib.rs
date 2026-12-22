//! Pocket V3 wire formats and settings.
//!
//! Command lines, HID packing, rules, the phrase table, the config and skill packs.

pub mod commands;
pub mod config;
pub mod fast;
pub mod glob;
pub mod hid;
pub mod policy;
pub mod pystr;
pub mod saved;
pub mod skills;
mod unicode;

pub use commands::{parse, BadCommand};
pub use config::{ConfigError, PocketConfig};
pub use fast::{FastMatch, FastPath};
pub use hid::{pack, pack_v3, Compiler, Step, Timing, Unsupported};
pub use policy::{Policy, Verdict};
pub use skills::{Library, Skill, SkillError};
/// The toml crate, for `Policy::parse` and adapter options.
pub use toml;
