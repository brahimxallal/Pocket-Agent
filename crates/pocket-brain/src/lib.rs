//! The brains of the Pocket V3 host.
//!
//! - `pocket` (this crate's [`PocketBrain`]): Pocket's own loop. `mode = "fast"`
//!   (the default) makes one "act" call per round and streams, overlaps and
//!   grounds in parallel; `mode = "careful"` gives each job its own model (planner,
//!   executor, grounder, checker) kept for comparison.
//! - `freefall` ([`FreefallBrain`]): Pocket as one more client of a Freefall
//!   server over its v1 WebSocket protocol.
//!
//! Every input goes through the gate (pocket-gate): the brains never touch
//! the raw hands except to release keys.

pub mod act;
pub mod careful;
pub mod closeup;
pub mod ears;
pub mod fast_brain;
pub mod freefall;
pub mod model;
mod replay;
pub mod demo_pc;

use std::collections::BTreeMap;
use std::sync::Arc;

use async_trait::async_trait;
use pocket_eyes::Eyes;
use pocket_gate::{Actor, Decision, Gate, Rules};
use pocket_types::{Bus, JournalSink, Mode, Session};
use pocket_wire::config::AdapterSpec;
use pocket_wire::saved::SavedTask;

pub use fast_brain::{LoopMode, PocketBrain, PocketOptions};
pub use freefall::{FreefallBrain, FreefallOptions};
pub use model::{Model, ModelError, Scripted};

/// A brain: takes requests, plans, and acts through the gate.
#[async_trait]
pub trait Brain: Send + Sync {
    /// Open connections; called once before the first request.
    async fn start(&self) -> Result<(), BrainError>;
    async fn stop(&self);
    /// Start a task. Returns at once; the session shows how it goes.
    async fn ask(&self, text: &str);
    /// Do a saved task again with these inputs. False: this brain can't.
    async fn replay(&self, _task: SavedTask, _inputs: BTreeMap<String, String>) -> bool {
        false
    }
    /// Stop the current task now (the Esc-twice equivalent): cancel it and let go of every key.
    async fn halt(&self);
    /// Answer the pending confirmation, if the brain holds one (Freefall does).
    async fn answer(&self, approved: bool);
}

#[derive(Debug, thiserror::Error)]
#[error("{0}")]
pub struct BrainError(pub String);

/// What a brain works with, built once by the app.
#[derive(Clone)]
pub struct Parts {
    pub session: Arc<Session>,
    pub bus: Bus,
    pub eyes: Arc<Eyes>,
    pub gate: Arc<Gate>,
    /// Runs every batch; its gate is `gate`.
    pub actor: Arc<Actor>,
    pub journal: Option<Arc<dyn JournalSink>>,
}

/// pocket-wire's Policy as the gate's Rules.
pub struct PolicyRules(pub pocket_wire::Policy);

impl Rules for PolicyRules {
    fn decide(&self, line: &str) -> (Decision, String) {
        let (v, rule) = self.0.decide(line);
        let d = match v {
            pocket_wire::Verdict::Deny => Decision::Deny,
            pocket_wire::Verdict::Ask => Decision::Ask,
            pocket_wire::Verdict::Allow => Decision::Allow,
        };
        (d, rule)
    }
    fn max_mode(&self) -> Mode {
        self.0.max_mode
    }
}

/// Build the brain a `[brain]` section names.
pub fn make(spec: &AdapterSpec, mode: Mode, parts: Parts) -> Result<Arc<dyn Brain>, BrainError> {
    match spec.use_.as_str() {
        "pocket" => {
            let o: PocketOptions = spec.options_as("brain").map_err(|e| BrainError(e.to_string()))?;
            Ok(Arc::new(PocketBrain::from_options(o, parts)?))
        }
        "freefall" => {
            let o: FreefallOptions = spec.options_as("brain").map_err(|e| BrainError(e.to_string()))?;
            Ok(Arc::new(FreefallBrain::new(o, mode, parts)?))
        }
        other => Err(BrainError(format!("[brain] unknown use = {other:?}; use pocket or freefall"))),
    }
}
