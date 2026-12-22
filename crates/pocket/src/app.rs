//! Build the parts named in pocket.toml and wire them through the bus.
//!
//! Frames and hands from the adapters, the
//! eyes, the gate (rules, floor, node approvals), the actions layer, the
//! journal, the brain, and optional ears. A request first tries the fast path;
//! anything else goes to the brain. Stop and errors halt everything and let go
//! of every key.

use std::collections::{BTreeMap, HashMap};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{anyhow, Context, Result};
use pocket_adapters::registry;
use pocket_brain::{ears::Ears, Brain, Parts, PolicyRules};
use pocket_eyes::{Eyes, EyesOptions};
use pocket_gate::{plan_rect, ActOptions, Actor, BatchResult, Gate, GateOptions, GuardOptions, Planned, Rules, Screen};
use pocket_journal::Journal;
use pocket_types::{Bus, Event, FrameSource, Indicator, InputSink, Intent, JournalSink, ScreenReader, Session, State};
use pocket_wire::config::PocketConfig;
use pocket_wire::fast::FastPath;
use pocket_wire::saved::{self, SavedTask};
use pocket_wire::skills::Library;
use pocket_wire::Policy;

pub struct Pocket {
    pub cfg: PocketConfig,
    pub bus: Bus,
    pub session: Arc<Session>,
    pub frames: Arc<dyn FrameSource>,
    pub eyes: Arc<Eyes>,
    pub gate: Arc<Gate>,
    pub actor: Arc<Actor>,
    pub journal: Option<Arc<Journal>>,
    pub brain: Arc<dyn Brain>,
    pub indicators: Vec<Arc<dyn Indicator>>,
    pub ears: Option<Arc<dyn Ears>>,
    pub fast: FastPath,
    pub library: Library,
    pub skills: Vec<String>,
    pub recovered: Vec<String>,
    /// Set by every stop: a caller that drives Pocket from outside (MCP) must
    /// look at the screen again before it may act. A look clears it.
    halted: AtomicBool,
    /// That stop came from a person at a node: looking isn't enough, they have to start it again.
    stopped_by_hand: AtomicBool,
}

/// What MCP act and run_task answer while the halt latch is set.
pub const HALTED: &str = "stopped; call look first";
/// The same after a stop on a node.
pub const HALTED_BY_HAND: &str = "a person stopped Pocket on its node; ask them to press Talk or Yes there when it may go on";

fn gate_options(o: &pocket_wire::config::GateOptions) -> Result<GateOptions> {
    Ok(GateOptions {
        autonomous: o.autonomous,
        timeout_s: o.timeout_s,
        approvers: o.approvers.clone(),
        recheck: o.recheck,
        extra_floor: o.extra_floor.clone(),
        unlabeled_clicks: o.unlabeled_clicks.parse().map_err(|e| anyhow!("[gate] {e:?}"))?,
        icons: o.icons.parse().map_err(|e| anyhow!("{e}"))?,
        unknown: o.unknown_buttons.parse().map_err(|e| anyhow!("{e}"))?,
        links: o.links.parse().map_err(|e| anyhow!("{e}"))?,
    })
}

fn eyes_options(o: &pocket_wire::config::EyesOptions) -> Result<EyesOptions> {
    let small = |v: u32, what: &str| u8::try_from(v).map_err(|_| anyhow!("[eyes] {what} must be 0..255"));
    Ok(EyesOptions {
        noise: small(o.noise, "noise")?,
        min_cells: o.min_cells as usize,
        blink_cells: o.blink_cells as usize,
        settle_frames: o.settle_frames as usize,
        fine_noise: small(o.fine_noise, "fine_noise")?,
        big_percent: small(o.big_percent.min(100), "big_percent")?,
    })
}

fn act_options(o: &pocket_wire::config::ActOptions) -> Result<ActOptions> {
    Ok(ActOptions {
        max_frame_age_s: o.max_frame_age_s,
        chunk_chars: o.chunk_chars as usize,
        verify_s: o.verify_s,
        stop_on_no_change: o.stop_on_no_change,
        pointer_check: o.pointer_check.parse().map_err(|e| anyhow!("{e}"))?,
        pointer_s: o.pointer_s,
        hold_typing: o.hold_typing,
        guards: GuardOptions { same: o.same_action, idle: o.idle_actions, most: o.most_repeats },
        pointer_map: o.pointer_map,
    })
}

/// The program that reads the screen's own words, or None when it is off.
fn reader(o: &pocket_wire::config::ReaderOptions) -> Result<Option<Arc<dyn ScreenReader>>> {
    if !o.enabled {
        tracing::warn!("the [reader] is off: the gate knows a button only by the name the model gives it");
        return Ok(None);
    }
    let r = if o.models.is_empty() {
        pocket_read::Reader::embedded()
    } else {
        let folder = pocket_journal::expand_user(&o.models);
        pocket_read::Ocr::from_folder(&folder, Default::default()).map(|ocr| pocket_read::Reader::new(ocr, Default::default()))
    };
    Ok(Some(Arc::new(r.map_err(|e| anyhow!("[reader] {e}"))?)))
}

impl Pocket {
    /// Build every part. Needs a tokio runtime (the gate listens on the bus).
    pub fn build(cfg: PocketConfig, extra_skills: &[String]) -> Result<Pocket> {
        let bus = Bus::new();
        let session = Session::new(bus.clone());
        let library = Library::new(&cfg.skills.paths).map_err(|e| anyhow!("{e}"))?;
        let mut skills: Vec<String> = cfg.skills.use_.clone();
        for s in extra_skills {
            if !skills.contains(s) {
                skills.push(s.clone());
            }
        }
        let policy: Policy = library.policy_with(&cfg.policy, &skills).map_err(|e| anyhow!("{e}"))?;
        let rules: Arc<dyn Rules> = Arc::new(PolicyRules(policy));
        let frames = registry::build_frames(&cfg.frames).map_err(|e| anyhow!("{e}"))?;
        let hands = registry::build_input(&cfg.input).map_err(|e| anyhow!("{e}"))?;
        let eyes = Arc::new(Eyes::new(frames.clone(), eyes_options(&cfg.eyes)?));
        let gate = Gate::new(hands.clone(), rules, bus.clone(), session.clone(), Some(eyes.clone()),
                             gate_options(&cfg.gate)?);
        gate.set_screen(Screen { reader: reader(&cfg.reader)?, second: None }); // the brain adds the second look
        let journal = match &cfg.journal {
            Some(o) => Some(Arc::new(Journal::open(o.clone()).context("opening the journal")?)),
            None => {
                tracing::warn!("the journal is off (unsafe_no_journal = true): nothing records what was sent to the PC");
                None
            }
        };
        let sink: Option<Arc<dyn JournalSink>> = journal.clone().map(|j| j as Arc<dyn JournalSink>);
        let actor = Arc::new(Actor::new(gate.clone(), eyes.clone(), sink.clone(), cfg.mode, act_options(&cfg.act)?));
        let parts = Parts {
            session: session.clone(),
            bus: bus.clone(),
            eyes: eyes.clone(),
            gate: gate.clone(),
            actor: actor.clone(),
            journal: sink,
        };
        let brain = pocket_brain::make(&cfg.brain, cfg.mode, parts).map_err(|e| anyhow!("{e}"))?;
        let indicators = cfg
            .indicators
            .iter()
            .map(|s| registry::build_indicator(s).map_err(|e| anyhow!("{e}")))
            .collect::<Result<Vec<_>>>()?;
        let fast = FastPath::new(&cfg.fast.phrases, cfg.fast.enabled);
        let ears = match &cfg.ears {
            Some(spec) => {
                let f = fast.clone();
                let wake = spec.options.get("wake").and_then(|w| w.as_str()).unwrap_or("pocket").to_string();
                let quick = move |t: &str| f.is_phrase(t) || pocket_brain::ears::after_wake(t, &wake).is_some_and(|r| f.is_phrase(&r));
                Some(pocket_brain::ears::make(spec, Arc::new(quick)).map_err(|e| anyhow!("{e}"))?)
            }
            None => None,
        };
        let recovered = match &journal {
            Some(j) => j.recover().unwrap_or_default(),
            None => vec![],
        };
        Ok(Pocket {
            cfg,
            bus,
            session,
            frames,
            eyes,
            gate,
            actor,
            journal,
            brain,
            indicators,
            ears,
            fast,
            library,
            skills,
            recovered,
            halted: AtomicBool::new(false),
            stopped_by_hand: AtomicBool::new(false),
        })
    }

    pub fn load(path: &Path, extra_skills: &[String]) -> Result<Pocket> {
        let cfg = pocket_wire::config::load(path).map_err(|e| anyhow!("{e}"))?;
        Pocket::build(cfg, extra_skills)
    }

    /// Start every part, then watch the bus for stops and errors.
    pub async fn start(self: &Arc<Self>) -> Result<()> {
        let gestures: HashMap<String, Intent> = self.cfg.controls.clone();
        for ind in &self.indicators {
            ind.start(self.bus.clone(), gestures.clone()).await.map_err(|e| anyhow!("indicator: {e}"))?;
        }
        self.frames.start().await.map_err(|e| anyhow!("frames: {e}"))?;
        self.gate.start().await.map_err(|e| anyhow!("input: {e}"))?;
        self.brain.start().await.map_err(|e| anyhow!("brain: {e}"))?;
        if let Some(e) = &self.ears {
            e.start().await.map_err(|e| anyhow!("ears: {e}"))?;
        }
        if !self.recovered.is_empty() {
            self.bus.publish(Event::Say(format!(
                "The last run stopped mid-send on {} action(s). I'll look at the screen before doing anything.",
                self.recovered.len()
            )));
        }
        self.start_watching();
        Ok(())
    }

    /// Watch the bus for stops, talk presses, node answers and errors.
    pub fn start_watching(self: &Arc<Self>) {
        let me = Arc::downgrade(self);
        let mut rx = self.bus.subscribe();
        tokio::spawn(async move {
            while let Ok(ev) = rx.recv().await {
                let Some(p) = me.upgrade() else { break };
                match ev {
                    Event::Intent(Intent::Stop) => {
                        p.stopped_by_hand.store(true, Ordering::SeqCst);
                        p.halt().await;
                    }
                    Event::Intent(i @ (Intent::Yes | Intent::No)) => {
                        if i == Intent::Yes {
                            p.stopped_by_hand.store(false, Ordering::SeqCst);
                        }
                        p.brain.answer(i == Intent::Yes).await
                    }
                    Event::Intent(Intent::Talk) => {
                        p.stopped_by_hand.store(false, Ordering::SeqCst);
                        let s = p.session.state().await;
                        if matches!(s, State::Idle | State::Done | State::Error) {
                            p.session.try_to(State::Listening, "").await;
                        }
                    }
                    Event::Error(text) if p.session.state().await.working() => {
                        p.halt().await; // nothing keeps acting after an error
                        p.session.try_to(State::Error, &text).await;
                    }
                    _ => {}
                }
            }
        });
    }

    /// What to tell a caller that may not act now.
    pub fn halted_why(&self) -> Option<&'static str> {
        if self.stopped_by_hand.load(Ordering::SeqCst) {
            return Some(HALTED_BY_HAND);
        }
        self.halted.load(Ordering::SeqCst).then_some(HALTED)
    }

    /// Clear the halt latch: the caller has seen the screen as it is now. A person's own stop stays.
    pub fn resume(&self) {
        self.halted.store(false, Ordering::SeqCst);
    }

    /// Stop the task and let go of every key.
    pub async fn halt(&self) {
        self.halted.store(true, Ordering::SeqCst); // first: nothing new starts from here on
        self.brain.halt().await;
        let _ = self.gate.release_all().await;
    }

    /// Stop in reverse order. Keys are released whatever else fails.
    pub async fn stop(&self) {
        let _ = self.gate.release_all().await;
        if let Some(e) = &self.ears {
            e.stop().await;
        }
        self.brain.stop().await;
        self.gate.stop().await;
        self.frames.stop().await;
        for ind in self.indicators.iter().rev() {
            ind.stop().await;
        }
    }

    /// Run a fast-path phrase with no model call. None when the text isn't one.
    pub async fn try_fast(&self, text: &str) -> Result<Option<(BatchResult, Duration)>> {
        if !matches!(self.session.state().await, State::Idle | State::Done | State::Error | State::Listening) {
            return Ok(None);
        }
        let Some(frame) = self.frames.next_frame(None, Duration::from_secs(2)).await else { return Ok(None) };
        let Some(m) = self.fast.match_text(text, frame.size()).map_err(|e| anyhow!("{e}"))? else {
            return Ok(None);
        };
        let t0 = Instant::now();
        self.session.try_to(State::Thinking, &format!("fast: {}", m.phrase)).await;
        self.session.try_to(State::Acting, &m.phrase).await;
        if let Some(j) = &self.journal {
            let _ = j.start_task(&format!("fast: {}", m.phrase)); // not the words: "type ..." may be private
        }
        let batch: Vec<Planned> = m
            .commands
            .iter()
            .map(|c| Planned::new(c.clone()).rect(plan_rect(c, &frame)))
            .collect();
        let res = self.actor.run(&batch, &frame).await;
        let took = t0.elapsed();
        if let Some(j) = &self.journal {
            j.trace(serde_json::json!({"event": "fast", "phrase": m.phrase, "ms": took.as_millis() as u64,
                                       "summary": res.summary()}));
            let _ = j.end_task(if res.ok { "done" } else { &res.error });
        }
        if res.ok {
            self.session.try_to(State::Done, &m.phrase).await;
        } else {
            let e: String = res.error.chars().take(60).collect();
            self.session.try_to(State::Error, &e).await;
        }
        Ok(Some((res, took)))
    }

    /// The folder with the saved tasks.
    pub fn tasks_folder(&self) -> std::path::PathBuf {
        pocket_journal::expand_user(&self.cfg.tasks.to_string_lossy())
    }

    /// "run send-note", said or typed: a saved task that needs no inputs.
    fn spoken_task(&self, text: &str) -> Option<SavedTask> {
        let t = text.trim().trim_end_matches(['.', '!', '?']).to_lowercase();
        let name = ["run ", "lance ", "do "].iter().find_map(|p| t.strip_prefix(p))?.trim().replace(' ', "-");
        saved::load(&self.tasks_folder(), &name).ok().filter(|t| t.inputs.is_empty())
    }

    /// Run one request to its end state.
    pub async fn run_task(&self, text: &str, timeout: Duration) -> Result<State> {
        if self.try_fast(text).await?.is_some() {
            return Ok(self.session.state().await);
        }
        if let Some(t) = self.spoken_task(text) {
            return self.run_saved(t, BTreeMap::new(), timeout).await;
        }
        let task = self.library.task_text(text, &self.skills).map_err(|e| anyhow!("{e}"))?;
        let rx = self.bus.subscribe();
        if let Some(j) = &self.journal {
            let _ = j.start_task(text);
        }
        self.brain.ask(&task).await;
        self.ended(rx, timeout).await
    }

    /// Do a saved task again, with these inputs.
    pub async fn run_saved(&self, task: SavedTask, inputs: BTreeMap<String, String>, timeout: Duration) -> Result<State> {
        task.filled(&inputs).map_err(|e| anyhow!("{e}"))?; // say what is missing before anything starts
        let rx = self.bus.subscribe();
        if let Some(j) = &self.journal {
            let _ = j.start_task(&format!("saved: {}", task.name)); // not the inputs: they may be private
        }
        if !self.brain.replay(task, inputs).await {
            return Err(anyhow!("this brain can't do saved tasks; use [brain] use = \"pocket\""));
        }
        self.ended(rx, timeout).await
    }

    async fn ended(&self, mut rx: tokio::sync::broadcast::Receiver<Event>, timeout: Duration) -> Result<State> {
        let ended = tokio::time::timeout(timeout, async {
            loop {
                match rx.recv().await {
                    Ok(Event::State(s, _)) if s.ended() => return s,
                    Ok(_) => {}
                    Err(tokio::sync::broadcast::error::RecvError::Lagged(_)) => {
                        let s = self.session.state().await;
                        if s.ended() {
                            return s;
                        }
                    }
                    Err(_) => return State::Error,
                }
            }
        })
        .await;
        let state = match ended {
            Ok(s) => s,
            Err(_) => {
                self.halt().await;
                if let Some(j) = &self.journal {
                    let _ = j.end_task("timeout");
                }
                return Err(anyhow!("the task took longer than {} s, so I stopped it", timeout.as_secs()));
            }
        };
        if let Some(j) = &self.journal {
            let _ = j.end_task(state.as_str());
        }
        Ok(state)
    }

    /// Run requests as the ears hear them, until they close.
    pub async fn listen(&self) -> Result<()> {
        let ears = self.ears.clone().ok_or_else(|| anyhow!("add an [ears] table to pocket.toml (use = \"whisper\" or \"stdin\")"))?;
        while let Some(text) = ears.heard().await {
            // With a wake word, talk in the room is not a request; after a press on Talk everything is.
            let asked = self.session.state().await == State::Listening;
            let text = match ears.wake().map(|w| pocket_brain::ears::after_wake(&text, w)) {
                Some(Some(rest)) => rest,
                Some(None) if !asked => continue,
                _ => text,
            };
            self.bus.publish(Event::Say(format!("heard: {text}")));
            if let Err(e) = self.run_task(&text, Duration::from_secs(180)).await {
                self.bus.publish(Event::Say(e.to_string()));
            }
        }
        Ok(())
    }
}
