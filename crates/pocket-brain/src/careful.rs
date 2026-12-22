//! `mode = "careful"`: one model per job.
//!
//! A planner splits the request into steps; for each step an executor answers
//! with a batch, a grounder turns each named target into a box (one call per
//! target, one after another), and after the batch a checker looks at a fresh
//! frame and says done, retry or stuck. Only the checker closes a step.

use pocket_types::{Frame, State};
use serde_json::{json, Value};

use crate::act::{mask_json, Action};
use crate::fast_brain::{Inner, Stuck};
use crate::model::first;

const PLANNER: &str = r#"You plan tasks for Pocket, a device that controls a PC only by looking at its screen
(the screenshot attached) and typing and clicking through a USB keyboard and mouse.
It can't run programs directly: everything goes through the screen, keyboard and mouse.

Task: {task}

Answer with JSON only: {"steps": [{"do": "short instruction", "done_when": "what the screen shows when this step is done"}]}
Use 1 to {max_steps} steps. Prefer keyboard shortcuts you are sure of (Win key to search, Ctrl+L for the address bar)."#;

const EXECUTOR: &str = r#"You drive a PC through a USB keyboard and mouse, looking at the attached screenshot ({w}x{h}).
Whole task: {task}
Current step: {step}
This step is done when: {done_when}
What happened so far on this step: {history}

Answer with JSON only: {"actions": [ ... ], "note": "one short sentence on what you are doing"}
Each action is one of:
  {"click": "the target described in words, as seen on screen", "button": "left|right", "count": 1|2}
  {"type": "text to type"}
  {"press": "ctrl+s"}            (keys joined by +: ctrl, shift, alt, win, enter, tab, esc, f1..f12, letters)
  {"scroll": "down|up", "notches": 3, "at": "optional target in words"}
  {"wait": 500}                  (milliseconds, at most 3000)
At most {max_actions} actions. Describe click targets by their visible text, icon and position.
If the step already looks done, answer {"actions": [], "note": "already done"}.
If text may already have been typed (see what happened so far), look at the screen first and never type it twice."#;

const CHECKER: &str = r#"Look at the screenshot, taken after Pocket acted on a PC.
Step: {step}
Done when: {done_when}
Actions just run: {ran}
Answer with JSON only: {"status": "done" | "retry" | "stuck", "evidence": "what on screen shows it, in one sentence"}
"done" only if the screen clearly shows the done condition. "stuck" if retrying won't help (an error, a login, a missing app)."#;

struct Step {
    what: String,
    done_when: String,
}

fn str_of(v: &Value, k: &str) -> String {
    v.get(k).and_then(Value::as_str).unwrap_or("").to_string()
}

impl Inner {
    async fn settled(&self, after: Option<&Frame>) -> Result<Frame, Stuck> {
        self.p
            .eyes
            .wait_settled(after, self.settle())
            .await
            .ok_or_else(|| Stuck("no frame from the capture".into()))
    }

    pub(crate) async fn careful(&self, task: &str) -> Result<String, Stuck> {
        self.state(State::Thinking, "planning").await;
        let frame = self.settled(None).await?;
        let prompt = PLANNER.replace("{task}", task).replace("{max_steps}", &self.o.max_steps.to_string());
        let plan = self.model.json("planner", &self.o.planner, &prompt, std::slice::from_ref(&frame.jpeg)).await?;
        let steps: Vec<Step> = plan
            .get("steps")
            .and_then(Value::as_array)
            .map(|a| {
                a.iter()
                    .filter(|s| s.get("do").and_then(Value::as_str).is_some())
                    .take(self.o.max_steps)
                    .map(|s| Step {
                        what: str_of(s, "do"),
                        done_when: s
                            .get("done_when")
                            .and_then(Value::as_str)
                            .unwrap_or("the step is visibly complete")
                            .to_string(),
                    })
                    .collect()
            })
            .unwrap_or_default();
        if steps.is_empty() {
            return Err(Stuck("the planner gave no steps".into()));
        }
        // Step words are traced with each step, once its typed text is known and can be masked.
        self.trace(json!({"event": "plan", "steps": steps.len()}));
        let mut batches = 0;
        for (n, step) in steps.iter().enumerate() {
            batches = self.careful_step(task, n + 1, steps.len(), step, batches).await?;
        }
        Ok(format!("{} steps done", steps.len()))
    }

    async fn careful_step(&self, task: &str, n: usize, total: usize, step: &Step, mut batches: u32) -> Result<u32, Stuck> {
        let mut history: Vec<String> = Vec::new();
        for _ in 0..self.o.tries_per_step {
            batches += 1;
            if batches > self.o.max_batches {
                return Err(Stuck(format!("used {} batches without finishing", self.o.max_batches)));
            }
            self.state(State::Thinking, &format!("step {n}/{total}: {}", first(&step.what, 40))).await;
            let frame = self.settled(None).await?;
            let tail: Vec<String> = history.iter().rev().take(4).rev().cloned().collect();
            let prompt = EXECUTOR
                .replace("{w}", &frame.width.to_string())
                .replace("{h}", &frame.height.to_string())
                .replace("{task}", task)
                .replace("{step}", &step.what)
                .replace("{done_when}", &step.done_when)
                .replace("{history}", &if tail.is_empty() { "nothing yet".into() } else { tail.join("; ") })
                .replace("{max_actions}", &self.o.max_actions.to_string());
            let plan = self.model.json("executor", &self.o.executor, &prompt, std::slice::from_ref(&frame.jpeg)).await?;
            let actions: Vec<Value> = plan.get("actions").and_then(Value::as_array).cloned().unwrap_or_default();
            self.remember_typed(&actions);
            self.trace(json!({"event": "step", "step": n, "do": step.what, "done_when": step.done_when}));
            let note = str_of(&plan, "note");
            self.trace(json!({"event": "execute", "step": n, "actions": actions.iter().map(mask_json).collect::<Vec<_>>(), "note": crate::act::scrub(&note, &crate::act::typed_texts(&actions))}));
            let mut after_from: Option<Frame> = None;
            if !actions.is_empty() {
                let batch = match self.ground_all(&actions[..actions.len().min(self.o.max_actions)], &frame).await {
                    Ok(b) => b,
                    Err(Stuck(e)) => {
                        history.push(e);
                        continue;
                    }
                };
                let res = self.act(batch, &frame, &note, "batch").await;
                history.push(format!("{}{}", res.summary(), if res.error.is_empty() { String::new() } else { format!(" [{}]", res.error) }));
                if res.error.starts_with("declined_by_user") || res.error.starts_with("denied_by_policy") {
                    return Err(Stuck(res.error));
                }
                after_from = res.frame;
            }
            let after = self.settled(after_from.as_ref()).await?;
            let ran = history.last().cloned().unwrap_or_else(|| "none".into());
            let prompt = CHECKER.replace("{step}", &step.what).replace("{done_when}", &step.done_when).replace("{ran}", &ran);
            let check = self.model.json("checker", &self.o.checker, &prompt, std::slice::from_ref(&after.jpeg)).await?;
            let status = str_of(&check, "status");
            let evidence = str_of(&check, "evidence");
            self.trace(json!({"event": "check", "step": n, "status": status, "evidence": evidence}));
            if let Some(j) = &self.p.journal {
                j.frame(&after, &format!("check-{n}"), None);
            }
            match status.as_str() {
                "done" => return Ok(batches),
                "stuck" => return Err(Stuck(format!("step {n}: {}", if evidence.is_empty() { "stuck" } else { &evidence }))),
                _ => history.push(format!("checker: {}", if evidence.is_empty() { "not done yet" } else { &evidence })),
            }
        }
        Err(Stuck(format!("step {n} not done after {} tries", self.o.tries_per_step)))
    }

    /// Each target found in turn.
    async fn ground_all(&self, actions: &[Value], frame: &Frame) -> Result<Vec<pocket_gate::Planned>, Stuck> {
        let mut out = Vec::new();
        for v in actions {
            if !v.is_object() {
                continue;
            }
            let bad = |e: String| Stuck(format!("bad action {}: {e}", first(&mask_json(v).to_string(), 80)));
            let a = Action::from_json(v).map_err(bad)?;
            let point = match (a.needs_point(), a.label()) {
                (true, Some(label)) => Some(self.ground(label, frame).await?),
                _ => None,
            };
            out.push(a.planned(frame, point).map_err(bad)?);
        }
        Ok(out)
    }
}
