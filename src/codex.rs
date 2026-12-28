mod passages;
mod session;

use crate::{audio, requests};
use anyhow::{Context, Result, ensure};
use passages::{Section, Window};
use serde_json::{Map, Value, json};
use std::{
    collections::{BTreeMap, VecDeque},
    path::{Path, PathBuf},
    sync::{
        Mutex, MutexGuard,
        atomic::{AtomicBool, Ordering},
    },
};
use uuid::Uuid;

pub fn section_count(ms: f64) -> usize {
    if ms <= 15_000. {
        1
    } else {
        (ms / 14_000.).ceil() as usize
    }
}

#[derive(PartialEq)]
struct Settings {
    path: PathBuf,
    channel: String,
    tuning: [i32; 6],
    capo: i32,
}

struct Progress {
    status: Value,
    sections: BTreeMap<usize, Section>,
    pending: VecDeque<(usize, bool)>,
    retries: usize,
}

impl Progress {
    fn update(&mut self, total: usize, workers: usize) {
        self.status = json!({
            "stage":"Transcribing", "completed":self.sections.len(), "total":total,
            "workers":workers, "retries":self.retries
        });
    }
}

pub struct Job {
    pub id: String,
    settings: Settings,
    stop: AtomicBool,
    progress: Mutex<Progress>,
}

type Request<'a> = dyn Fn(&[f32], &str) -> Result<(String, String)> + Sync + 'a;

fn worker_count(setting: Option<&str>) -> usize {
    match setting {
        None | Some("") => 6,
        Some(value) => value
            .parse::<usize>()
            .ok()
            .filter(|n| (1..=12).contains(n))
            .unwrap_or(1),
    }
}

impl Job {
    pub fn new(
        directory: &Path,
        stems: &Map<String, Value>,
        data: &Value,
        previous: Option<&Job>,
    ) -> Result<Self> {
        ensure!(
            data["sendStem"].as_bool() == Some(true)
                && data.get("startMs").is_none()
                && data.get("endMs").is_none(),
            "Confirm sending the full guitar stem to Codex."
        );
        let part = data["part"].as_str().unwrap_or_default();
        ensure!(
            stems
                .get(part)
                .and_then(|s| s["codexSessions"].as_u64())
                .is_some_and(|n| n > 0),
            "Select a guitar stem."
        );
        let channel = data["channel"].as_str().unwrap_or_default();
        ensure!(matches!(channel, "both" | "0" | "1"), "Choose a channel.");
        let (tuning, capo) = requests::instrument(data)?;
        let settings = Settings {
            path: directory.join("mega").join(format!("{part}.wav")),
            channel: channel.to_owned(),
            tuning,
            capo,
        };
        let mut sections = BTreeMap::new();
        if let Some(job) = previous.filter(|job| job.settings == settings) {
            let progress = job.progress();
            if progress.status["resumable"] == true {
                sections.clone_from(&progress.sections);
            }
        }
        Ok(Self {
            id: Uuid::new_v4().simple().to_string(),
            settings,
            stop: AtomicBool::new(false),
            progress: Mutex::new(Progress {
                status: json!({"stage":"Queued"}),
                sections,
                pending: VecDeque::new(),
                retries: 0,
            }),
        })
    }

    fn progress(&self) -> MutexGuard<'_, Progress> {
        self.progress.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn status(&self) -> Value {
        self.progress().status.clone()
    }

    pub fn stop(&self) {
        self.stop.store(true, Ordering::Release);
    }

    fn stopped(&self) -> bool {
        self.stop.load(Ordering::Acquire)
    }

    pub fn run(&self) {
        let workers = worker_count(std::env::var("FRETLINE_CODEX_WORKERS").ok().as_deref());
        self.execute(workers, &session::request);
    }

    fn execute(&self, workers: usize, request: &Request) {
        let result = if self.stopped() {
            Ok(None)
        } else {
            self.transcribe(workers, request)
        };
        let mut progress = self.progress();
        let resumable = !progress.sections.is_empty();
        progress.status = match result {
            Ok(Some(status)) => status,
            Ok(None) => json!({"stopped":true,"resumable":resumable}),
            Err(e) => json!({"error":e.to_string(),"resumable":resumable}),
        };
    }

    fn transcribe(&self, workers: usize, request: &Request) -> Result<Option<Value>> {
        const INVALID: &str = "Could not transcribe this stem. Check your audio and Codex setup.";
        let path = &self.settings.path;
        let channel = &self.settings.channel;
        if channel == "1" {
            ensure!(
                hound::WavReader::open(path)
                    .context(INVALID)?
                    .spec()
                    .channels
                    > 1,
                "Choose an available channel."
            );
        }
        let samples = audio::mono(path, channel).context(INVALID)?;
        ensure!(
            samples.len() >= 22050,
            "Choose a guitar stem at least half a second long."
        );
        let windows = Window::for_song((samples.len() * 1000).div_ceil(44100));
        let total = windows.len();
        let mut progress = self.progress();
        progress.pending = (0..total)
            .filter(|i| !progress.sections.contains_key(i))
            .map(|i| (i, false))
            .collect();
        let workers = workers.min(progress.pending.len());
        progress.update(total, workers);
        drop(progress);

        let work = || -> Result<()> {
            while !self.stopped() {
                let Some((i, retry)) = self.progress().pending.pop_front() else {
                    break;
                };
                let window = &windows[i];
                let section = if let Some(clip) = window.extract(&samples) {
                    if self.stopped() {
                        break;
                    }
                    let (answer, model) = request(&clip, &window.prompt(&self.settings))?;
                    let Ok(groups) = window.parse(&answer, &self.settings) else {
                        // Bad notes affect only this window. Give untouched windows priority.
                        if !retry {
                            let mut progress = self.progress();
                            progress.pending.push_back((i, true));
                            progress.retries += 1;
                            progress.update(total, workers);
                        }
                        continue;
                    };
                    Section {
                        groups,
                        model: Some(model),
                    }
                } else {
                    Section::default()
                };
                let mut progress = self.progress();
                progress.sections.insert(i, section);
                progress.update(total, workers);
            }
            Ok(())
        };
        std::thread::scope(|scope| -> Result<()> {
            let handles: Vec<_> = (0..workers)
                .map(|_| {
                    scope.spawn(|| {
                        let result = work();
                        if result.is_err() {
                            self.stop();
                        }
                        result
                    })
                })
                .collect();
            for handle in handles {
                handle.join().map_err(|_| anyhow::anyhow!(INVALID))??;
            }
            Ok(())
        })?;
        let mut progress = self.progress();
        if self.stopped() && progress.sections.len() != total {
            return Ok(None);
        }
        let missing: Vec<_> = (0..total)
            .filter(|i| !progress.sections.contains_key(i))
            .map(|i| i + 1)
            .collect();
        // Keep validated sections for Resume. Empty placeholders preserve the
        // original window boundaries without treating gaps as successful silence.
        let sections: Vec<_> = if missing.is_empty() {
            std::mem::take(&mut progress.sections).into_values().collect()
        } else {
            (0..total)
                .map(|i| progress.sections.get(&i).cloned().unwrap_or_default())
                .collect()
        };
        drop(progress);
        let groups = passages::join(&windows, &sections);
        ensure!(
            !groups.is_empty() || missing.is_empty(),
            passages::INVALID_NOTES
        );
        ensure!(
            !groups.is_empty(),
            "Codex found no clear notes on this stem."
        );
        let mut models: Vec<_> = sections.iter().filter_map(|s| s.model.as_deref()).collect();
        models.sort_unstable();
        models.dedup();
        let mut status = json!({"ready":true,"groups":groups,"model":models.join(", ")});
        if !missing.is_empty() {
            status["missing"] = json!(missing);
            status["resumable"] = json!(true);
        }
        Ok(Some(status))
    }
}

#[cfg(test)]
mod tests;
