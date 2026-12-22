//! pocket demo | ai | check | calibrate | run | save | tasks | listen | mcp | journal | export | skills | plugins
//!
//! A config can be named directly (`pocket run pocket.toml ...`) or through a
//! devices file (`pocket run --device office ...`), which maps names to
//! configs so one host can drive several Pockets.

mod ai;
mod app;
mod calibrate;
mod mcp;
mod save;

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{anyhow, bail, Context, Result};
use clap::{Args, Parser, Subcommand};

use app::Pocket;

#[derive(Parser)]
#[command(name = "pocket", version, about = "Pocket V3: sees a PC over HDMI and drives it over USB")]
struct Cli {
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Args, Clone)]
struct Target {
    /// pocket.toml
    config: Option<PathBuf>,
    /// A name from the devices file instead of a config path.
    #[arg(long)]
    device: Option<String>,
    #[arg(long, default_value = "~/.pocket/devices.toml")]
    devices: String,
}

#[derive(Subcommand)]
enum Cmd {
    /// Validate pocket.toml and build every part.
    Check(Target),
    /// Ask the model one small question: does it answer, how fast, and can it see? Needs no board.
    Ai(Target),
    /// List the adapters this build knows.
    Plugins,
    /// List the skill packs pocket.toml can use.
    Skills(Target),
    /// Run one request, or do a saved task again.
    Run {
        #[command(flatten)]
        target: Target,
        #[arg(long, required_unless_present = "task", conflicts_with = "task")]
        text: Option<String>,
        /// A saved task's name (see `pocket tasks`).
        #[arg(long)]
        task: Option<String>,
        /// An input of the saved task, as name=value (repeatable).
        #[arg(long)]
        set: Vec<String>,
        #[arg(long, default_value_t = 180.0)]
        timeout: f64,
        /// Skill pack to use for this task (repeatable).
        #[arg(long)]
        skill: Vec<String>,
    },
    /// Save the last task that worked, as steps to do again.
    Save {
        #[command(flatten)]
        target: Target,
        /// What to call it: letters, digits, - and _.
        #[arg(long)]
        name: String,
        /// A task number from `pocket journal` instead of the last one.
        #[arg(long)]
        from: Option<i64>,
    },
    /// List the saved tasks.
    Tasks(Target),
    /// Check that the pointer lands where Pocket sends it. Presses nothing.
    Calibrate(Target),
    /// Time the [ears] on a recording: what it heard and how long that took.
    #[cfg(feature = "whisper")]
    Hear {
        #[command(flatten)]
        target: Target,
        /// 16 kHz mono WAV files.
        #[arg(long, required = true)]
        wav: Vec<PathBuf>,
    },
    /// Take requests from the [ears] adapter until it closes or Ctrl+C.
    Listen(Target),
    /// Serve Pocket's eyes and hands over MCP (stdio).
    Mcp(Target),
    /// List recent tasks from the journal.
    Journal {
        #[command(flatten)]
        target: Target,
        #[arg(long, default_value_t = 20)]
        limit: u32,
    },
    /// Render a task folder to MP4 (GIF without ffmpeg).
    Export {
        folder: PathBuf,
        #[arg(long, default_value_t = 2.0)]
        fps: f64,
    },
    /// Run a task on a simulated PC with a scripted model: no board, no key.
    Demo {
        /// Seconds each model call takes (a stand-in for Gemini).
        #[arg(long, default_value_t = 0.8)]
        latency: f64,
        #[arg(long, default_value_t = 8.0)]
        fps: f64,
        /// fast (one act call per round) or careful (planner, executor, grounder, checker).
        #[arg(long, default_value = "fast")]
        mode: String,
    },
}

/// How the target was named, to print a command that works.
fn target_words(t: &Target) -> String {
    match (&t.device, &t.config) {
        (Some(d), _) => format!("--device {d}"),
        (None, Some(c)) => c.display().to_string(),
        _ => "pocket.toml".into(),
    }
}

/// 16-bit PCM, mono, 16 kHz: what whisper takes.
#[cfg(feature = "whisper")]
fn read_wav(path: &Path) -> Result<Vec<f32>> {
    let b = std::fs::read(path).with_context(|| path.display().to_string())?;
    let (mut at, mut ok) = (12, false);
    while at + 8 <= b.len() {
        let len = u32::from_le_bytes([b[at + 4], b[at + 5], b[at + 6], b[at + 7]]) as usize;
        let body = &b[(at + 8).min(b.len())..(at + 8 + len).min(b.len())];
        match &b[at..at + 4] {
            b"fmt " if body.len() >= 16 => {
                ok = body[0] == 1 && body[2] == 1 && body[4..8] == 16_000u32.to_le_bytes() && body[14] == 16;
            }
            b"data" if ok => return Ok(body.chunks_exact(2).map(|c| i16::from_le_bytes([c[0], c[1]]) as f32 / 32768.0).collect()),
            _ => {}
        }
        at += 8 + len + (len & 1);
    }
    bail!("{}: needs a 16 kHz mono 16-bit WAV", path.display())
}

fn expand(p: &str) -> PathBuf {
    pocket_journal::expand_user(p)
}

fn config_path(t: &Target) -> Result<PathBuf> {
    if let Some(name) = &t.device {
        let file = expand(&t.devices);
        let text = std::fs::read_to_string(&file).with_context(|| format!("no devices file at {}", file.display()))?;
        let doc: toml::Table = toml::from_str(&text).with_context(|| format!("{}", file.display()))?;
        let devices = doc.get("devices").and_then(|d| d.as_table()).cloned().unwrap_or_default();
        let cfg = devices
            .get(name)
            .and_then(|d| d.get("config"))
            .and_then(|c| c.as_str())
            .ok_or_else(|| {
                let known: Vec<&String> = devices.keys().collect();
                anyhow!("{}: no [devices.{name}] with config = \"...\" (known: {known:?})", file.display())
            })?;
        let cfg = expand(cfg);
        return Ok(if cfg.is_absolute() { cfg } else { file.parent().unwrap_or(Path::new(".")).join(cfg) });
    }
    t.config.clone().ok_or_else(|| anyhow!("name a pocket.toml or use --device NAME"))
}

#[tokio::main(flavor = "multi_thread")]
async fn main() {
    tracing_subscriber::fmt()
        .with_writer(std::io::stderr) // stdout belongs to MCP in `pocket mcp`
        .with_env_filter(tracing_subscriber::EnvFilter::try_from_env("POCKET_LOG").unwrap_or_else(|_| "warn".into()))
        .init();
    let code = match go(Cli::parse()).await {
        Ok(c) => c,
        Err(e) => {
            eprintln!("error: {e:#}");
            2
        }
    };
    std::process::exit(code);
}

async fn go(cli: Cli) -> Result<i32> {
    match cli.cmd {
        Cmd::Plugins => {
            println!("frames: {}", pocket_adapters::registry::FRAMES.join(", "));
            println!("input: {}", pocket_adapters::registry::INPUTS.join(", "));
            println!("brain: pocket (fast, careful), freefall");
            println!("indicators: {}", pocket_adapters::registry::INDICATORS.join(", "));
            println!("ears: stdin{}", if cfg!(feature = "whisper") { ", whisper" } else { " (whisper: build with --features whisper)" });
            Ok(0)
        }
        Cmd::Export { folder, fps } => {
            let out = pocket_journal::export(&folder, None, fps).map_err(|e| anyhow!("{e}"))?;
            println!("{}", out.display());
            Ok(0)
        }
        Cmd::Demo { latency, fps, mode } => demo(latency, fps, &mode).await,
        Cmd::Check(t) => {
            let p = Pocket::load(&config_path(&t)?, &[])?;
            let c = &p.cfg;
            println!(
                "ok: mode={:?} brain={} frames={} input={} indicators={:?} autonomous={} journal={}",
                c.mode,
                c.brain.use_,
                c.frames.use_,
                c.input.use_,
                c.indicators.iter().map(|i| i.use_.as_str()).collect::<Vec<_>>(),
                c.gate.autonomous,
                p.journal.as_ref().map(|j| j.root().display().to_string()).unwrap_or_else(|| "off".into())
            );
            Ok(0)
        }
        Cmd::Ai(t) => {
            let cfg = pocket_wire::config::load(config_path(&t)?).map_err(|e| anyhow!("{e}"))?;
            Ok(i32::from(!ai::run(&cfg).await?))
        }
        Cmd::Skills(t) => {
            let p = Pocket::load(&config_path(&t)?, &[])?;
            for s in p.library.skills.values() {
                let on = if p.cfg.skills.use_.contains(&s.name) { " (on)" } else { "" };
                println!("{}{on}: {}", s.name, s.description);
            }
            Ok(0)
        }
        Cmd::Journal { target, limit } => {
            let p = Pocket::load(&config_path(&target)?, &[])?;
            let Some(j) = &p.journal else {
                println!("the journal is off in this config");
                return Ok(0);
            };
            for t in j.tasks(limit).map_err(|e| anyhow!("{e}"))? {
                println!("{:5}  {:12.12}  {:50.50}  {}", t.id, t.result.as_deref().unwrap_or("running"), t.text, t.folder.display());
            }
            Ok(0)
        }
        Cmd::Save { target, name, from } => {
            let p = Pocket::load(&config_path(&target)?, &[])?;
            let j = p.journal.as_ref().ok_or_else(|| anyhow!("the journal is off, so there is nothing to save from"))?;
            let row = j
                .tasks(200)
                .map_err(|e| anyhow!("{e}"))?
                .into_iter()
                .find(|t| from.map_or(t.result.as_deref() == Some("done") && !t.text.starts_with("fast: "), |id| t.id == id))
                .ok_or_else(|| anyhow!("no task that ended well in the journal; name one with --from"))?;
            if !pocket_wire::saved::good_name(&name) {
                bail!("{name:?}: use letters, digits, - and _");
            }
            let task = save::from_trace(&row.folder, &name, &row.text)?;
            let folder = p.tasks_folder();
            std::fs::create_dir_all(&folder).with_context(|| folder.display().to_string())?;
            let file = folder.join(format!("{name}.toml"));
            if file.exists() {
                bail!("{} is already there; pick another name or delete it first", file.display());
            }
            std::fs::write(&file, pocket_wire::saved::write(&task)).with_context(|| file.display().to_string())?;
            println!("{} steps saved to {}", task.steps.len(), file.display());
            let set: String = task.inputs.keys().map(|k| format!(" --set {k}=\"...\"")).collect();
            println!("Do it again with: pocket run {} --task {name}{set}", target_words(&target));
            Ok(0)
        }
        Cmd::Tasks(t) => {
            let p = Pocket::load(&config_path(&t)?, &[])?;
            let folder = p.tasks_folder();
            let all = pocket_wire::saved::list(&folder);
            if all.is_empty() {
                println!("no saved tasks in {}; run something, then `pocket save`", folder.display());
            }
            for t in all {
                match t {
                    Ok(t) => {
                        let needs = if t.inputs.is_empty() { String::new() } else { format!(" (needs {})", t.inputs.keys().cloned().collect::<Vec<_>>().join(", ")) };
                        println!("{}{needs}: {}, {} steps", t.name, t.about, t.steps.len());
                    }
                    Err(e) => println!("{e}"),
                }
            }
            Ok(0)
        }
        #[cfg(feature = "whisper")]
        Cmd::Hear { target, wav } => {
            let cfg = pocket_wire::config::load(config_path(&target)?).map_err(|e| anyhow!("{e}"))?;
            let spec = cfg.ears.filter(|e| e.use_ == "whisper").ok_or_else(|| anyhow!("add [ears] use = \"whisper\" with a model"))?;
            let o: pocket_brain::ears::whisper::WhisperOptions = spec.options_as("ears").map_err(|e| anyhow!("{e}"))?;
            let ears = pocket_brain::ears::whisper::Listener::new(o).map_err(|e| anyhow!("{e}"))?;
            for file in wav {
                let sound = read_wav(&file)?;
                let mut ms = Vec::new();
                let mut text = String::new();
                for _ in 0..4 {
                    let t = Instant::now();
                    text = ears.hear(&sound);
                    ms.push(t.elapsed().as_secs_f64() * 1000.0);
                }
                ms.remove(0); // the first run warms the caches up
                ms.sort_by(f64::total_cmp);
                println!("{:>5.1} s of sound, {:>5.0} ms: {text}", sound.len() as f64 / 16_000.0, ms[1]);
            }
            Ok(0)
        }
        Cmd::Calibrate(t) => {
            let p = Arc::new(Pocket::load(&config_path(&t)?, &[])?);
            p.start().await?;
            let r = calibrate::run(&p).await;
            p.stop().await;
            r.map(|ok| i32::from(!ok))
        }
        Cmd::Run { target, text, task, set, timeout, skill } => {
            let p = Arc::new(Pocket::load(&config_path(&target)?, &skill)?);
            let saved = match &task {
                Some(name) => {
                    let t = pocket_wire::saved::load(&p.tasks_folder(), name).map_err(|e| anyhow!("{e}"))?;
                    let set = save::inputs(&set)?;
                    t.filled(&set).map_err(|e| anyhow!("{e}"))?;
                    Some((t, set))
                }
                None => None,
            };
            if p.cfg.gate.approvers.iter().any(|a| a == "terminal") {
                answer_here(p.bus.clone());
            }
            let phrase = task.is_none() && matches!(p.fast.match_text(text.as_deref().unwrap_or_default(), (1920, 1080)), Ok(Some(_)));
            let mut said = p.bus.subscribe();
            p.start().await?;
            let t0 = Instant::now();
            let timeout = Duration::from_secs_f64(timeout);
            let r = match saved {
                Some((t, set)) => p.run_saved(t, set, timeout).await,
                None => p.run_task(text.as_deref().unwrap_or_default(), timeout).await,
            };
            p.stop().await;
            let state = r?;
            println!("ended: {} in {:.2} s", state.as_str(), t0.elapsed().as_secs_f64());
            if state != pocket_types::State::Done {
                // The whole reason, not the few words a node has room for.
                let mut why = String::new();
                while let Ok(e) = said.try_recv() {
                    match e {
                        pocket_types::Event::Say(s) if s.starts_with("I stopped") => why = s,
                        pocket_types::Event::State(pocket_types::State::Error, d) if why.is_empty() => why = d,
                        _ => {}
                    }
                }
                println!("why: {}", if why.is_empty() { "no reason given; see the journal" } else { &why });
            }
            if phrase {
                println!("(\"{}\" is a [fast] phrase: it ran with no call to the AI. `pocket ai` tests that link.)", text.as_deref().unwrap_or_default());
            }
            Ok(if state == pocket_types::State::Done { 0 } else { 1 })
        }
        Cmd::Listen(t) => {
            let p = Arc::new(Pocket::load(&config_path(&t)?, &[])?);
            p.start().await?;
            let r = tokio::select! {
                r = p.listen() => r,
                _ = tokio::signal::ctrl_c() => Ok(()),
            };
            p.stop().await;
            r.map(|_| 0)
        }
        Cmd::Mcp(t) => {
            let mut cfg = pocket_wire::config::load(config_path(&t)?).map_err(|e| anyhow!("{e}"))?;
            // The log indicator prints to stdout, which belongs to the MCP client here.
            cfg.indicators.retain(|i| i.use_ != "log");
            let p = Arc::new(Pocket::build(cfg, &[])?);
            p.start().await?;
            let r = mcp::serve(p.clone()).await;
            p.stop().await;
            r.map(|_| 0)
        }
    }
}

/// On the simulator there is no node to press, so ask in this window.
fn answer_here(bus: pocket_types::Bus) {
    use pocket_types::Event;
    let mut rx = bus.subscribe();
    tokio::spawn(async move {
        while let Ok(e) = rx.recv().await {
            let Event::Ask(a) = e else { continue };
            println!("\nPocket asks: {}\n  why: {}\n  Type y and Enter to allow it, anything else to say no.", a.line, a.why);
            let mut line = String::new();
            let read = tokio::task::spawn_blocking(move || std::io::stdin().read_line(&mut line).map(|_| line)).await;
            let ok = matches!(read, Ok(Ok(l)) if ["y", "yes", "o", "oui"].contains(&l.trim().to_lowercase().as_str()));
            bus.publish(Event::Answer { id: a.id, ok, source: "terminal".into(), digest: a.digest });
        }
    });
}

/// The send-hello task on the brain's simulated PC, with a scripted model and
/// a gate node that approves at once. Prints the timeline and the result.
async fn demo(latency: f64, fps: f64, mode: &str) -> Result<i32> {
    use pocket_brain::model::Scripted;
    use pocket_brain::demo_pc::{run_task, send_hello_model, Rig, RigOptions};
    use pocket_brain::{Brain, PocketBrain, PocketOptions};
    if !(0.0..=30.0).contains(&latency) || !(0.5..=60.0).contains(&fps) {
        bail!("latency 0..30 s, fps 0.5..60");
    }
    let rig = Rig::new(RigOptions {
        fps,
        autonomous: true,
        node: Some((true, true, Duration::from_millis(300))),
        ..Default::default()
    });
    tokio::time::sleep(Duration::from_millis(300)).await;
    let model = Arc::new(Scripted::new(send_hello_model(rig.world.clone()), Duration::from_secs_f64(latency)));
    let brain = PocketBrain::with_model(PocketOptions { mode: mode.into(), ..Default::default() }, model.clone(), rig.parts())
        .map_err(|e| anyhow!("{e}"))?;
    brain.start().await.map_err(|e| anyhow!("{e}"))?;
    let t0 = Instant::now();
    let mut rx = rig.bus.subscribe();
    tokio::spawn(async move {
        while let Ok(e) = rx.recv().await {
            use pocket_types::Event::*;
            let line = match e {
                State(s, d) => format!("{} {d}", s.as_str()),
                Say(s) => format!("says: {s}"),
                Ask(a) => format!("asks the node: {} (code {})", a.line, a.code),
                AskEnd { result, .. } => format!("node answer: {result}"),
                _ => continue,
            };
            println!("{:>7.0} ms  {line}", t0.elapsed().as_secs_f64() * 1000.0);
        }
    });
    println!("Simulated PC at {fps} FPS, model calls take {latency} s, {mode} loop. Task: send hello to the chat");
    let state = run_task(&brain, &rig.bus, &rig.session, "send hello to the chat", Duration::from_secs(120)).await;
    tokio::time::sleep(Duration::from_millis(50)).await;
    let status = rig.world.lock().unwrap().status.clone();
    println!(
        "ended: {} in {:.2} s with {} model calls; the simulated screen says \"{status}\"",
        state.as_str(),
        t0.elapsed().as_secs_f64(),
        model.calls().len()
    );
    brain.stop().await;
    Ok(if state == pocket_types::State::Done { 0 } else { 1 })
}
