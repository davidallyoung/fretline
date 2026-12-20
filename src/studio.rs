use crate::{
    analysis, audio, codex, detection,
    http::Error,
    mega,
    requests::{Detection, Request},
    tablature, telemetry,
};
use anyhow::{Result, ensure};
use serde_json::{Map, Value, json};
use std::{
    collections::HashMap,
    fs::{self, File},
    path::{Path, PathBuf},
    sync::{
        Arc, Mutex, OnceLock,
        atomic::{AtomicBool, AtomicUsize, Ordering::SeqCst},
        mpsc,
    },
    thread,
};
use tokio::sync::{Semaphore, watch};
type Stems = Map<String, Value>;

pub struct Track {
    pub dir: PathBuf,
    pub mix: Value,
    pub stems: Mutex<Stems>,
    pub status: watch::Sender<Value>,
    pub codex: Mutex<Option<Arc<codex::Job>>>,
    notes: Mutex<HashMap<Detection, Vec<detection::Note>>>,
    pending: Mutex<bool>,
    temporary: bool,
}

impl Drop for Track {
    fn drop(&mut self) {
        if self.temporary
            && let Err(error) = fs::remove_dir_all(&self.dir)
        {
            eprintln!("Removing temporary track: {error}");
        }
    }
}

fn collect(directory: &Path) -> Result<Stems> {
    let mut stems = Map::new();
    for part in mega::STEMS.into_iter().chain(["left", "center", "right"]) {
        let path = directory.join(format!("{part}.wav"));
        if path.is_file() {
            stems.insert(
                part.to_owned(),
                analysis::describe(&audio::read(&path)?, false)?,
            );
        }
    }
    stems.extend(analysis::catalog(directory)?);
    for (part, info) in &mut stems {
        if matches!(
            part.as_str(),
            "guitar" | "electric-guitar" | "acoustic-guitar" | "left" | "center" | "right"
        ) || info.get("primary").is_some()
        {
            info["codexSessions"] = json!(codex::section_count(
                1000. * info["duration"].as_f64().unwrap()
            ));
        }
    }
    Ok(stems)
}

impl Track {
    pub fn open(dir: PathBuf, temporary: bool) -> Result<Arc<Self>> {
        let mix = analysis::describe(&audio::read(&dir.join("mix.wav"))?, true)?;
        let stems = collect(&dir.join("mega"))?;
        let track = Arc::new(Self {
            dir,
            mix,
            temporary,
            stems: Mutex::new(stems),
            notes: Mutex::default(),
            pending: Mutex::default(),
            codex: Mutex::default(),
            status: watch::channel(Value::Null).0,
        });
        track.finish(Value::Null);
        Ok(track)
    }
    fn finish(&self, tab: Value) {
        let stems = self.stems.lock().unwrap();
        let versions = if stems.is_empty() {
            json!({})
        } else {
            json!({"mega":*stems})
        };
        self.status
            .send_replace(json!({"ready":true,"versions":versions,"tab":tab}));
    }
    fn analyze(&self, request: Request, models: &Path) -> Result<Value> {
        let progress = |stage: &str, value: f64| {
            self.status
                .send_replace(json!({"stage":stage,"progress":(100.*value).round()}));
        };
        if matches!(request, Request::Split)
            || matches!(request, Request::Demo) && !self.stems.lock().unwrap().contains_key("keys")
        {
            progress("Loading separation model", 0.);
            let staging = tempfile::tempdir_in(&self.dir)?;
            let names = telemetry::stage("stems.separate", None, || {
                mega::separate(&self.dir.join("mix.wav"), staging.path(), models, &progress)
            })?;
            ensure!(
                !names.is_empty(),
                "No active instruments found. Try a different recording."
            );
            analysis::split(staging.path(), &progress)?;
            progress("Building waveforms", 1.);
            let stems = collect(staging.path())?;
            let dest = self.dir.join("mega");
            if dest.exists() {
                for entry in fs::read_dir(staging.path())? {
                    let file = entry?;
                    fs::rename(file.path(), dest.join(file.file_name()))?;
                }
            } else {
                fs::rename(staging.path(), &dest)?;
            }
            *self.stems.lock().unwrap() = stems;
        }
        let tab = match request {
            Request::Split => return Ok(Value::Null),
            Request::Demo => match Request::parse(
                &json!({"mode":"tab","part":"keys"}),
                &self.stems.lock().unwrap(),
            )
            .map_err(|_| anyhow::anyhow!("Demo Keys missing"))?
            {
                Request::Tab(tab) => tab,
                _ => unreachable!(),
            },
            Request::Tab(tab) => tab,
        };
        let src = tab.source;
        let primary = self.stems.lock().unwrap()[&src.part]
            .get("primary")
            .is_some();
        let mut notes = self
            .notes
            .lock()
            .unwrap_or_else(|poison| poison.into_inner());
        telemetry::stage(
            "notes.detect",
            Some(notes.contains_key(&src)),
            || -> Result<()> {
                if !notes.contains_key(&src) {
                    let path = self.dir.join("mega").join(format!("{}.wav", src.part));
                    let mono = audio::mono(&path, &src.channel)?;
                    let part = if primary {
                        "electric-guitar"
                    } else {
                        &src.part
                    };
                    let detected =
                        detection::detect(&mono, part, &src.detector, models, &progress)?;
                    notes.insert(src.clone(), detected);
                }
                Ok(())
            },
        )?;
        progress("Finding fingerings", 1.);
        Ok(tablature::make_tab(
            &notes[&src],
            &src.part,
            &src.channel,
            &tab.tuning,
            tab.capo,
            tab.threshold,
            &src.detector,
            &tab.positions,
            primary,
        ))
    }
}

enum Work {
    Analyze(Request),
    Codex(Arc<codex::Job>),
}
type Job = (Arc<Track>, Work);

#[derive(Default)]
struct Activity {
    busy: AtomicUsize,
    codex: AtomicBool,
    ready: OnceLock<Value>,
}
pub struct Studio {
    pub session: PathBuf,
    pub models: PathBuf,
    pub imports: Semaphore,
    pub device: &'static str,
    pub tracks: Mutex<HashMap<String, Arc<Track>>>,
    activity: Arc<Activity>,
    queue: mpsc::SyncSender<Job>,
}

impl Studio {
    pub fn start(session: PathBuf, models: PathBuf) -> Result<(Arc<Self>, thread::JoinHandle<()>)> {
        let (queue, rx) = mpsc::sync_channel::<Job>(32);
        let activity = Arc::<Activity>::default();
        let app = Arc::new(Self {
            session,
            models: models.clone(),
            device: if mega::cuda() { "CUDA" } else { "CPU" },
            imports: Semaphore::new(2),
            tracks: Mutex::default(),
            activity: activity.clone(),
            queue,
        });
        let demo = app.session.join("demo");
        fs::create_dir_all(&demo)?;
        if !demo.join("mix.wav").exists() {
            let mut tmp = tempfile::NamedTempFile::new_in(&demo)?;
            let input = File::open("assets/NightDrive.br")?;
            std::io::copy(&mut brotli::Decompressor::new(input, 65536), &mut tmp)?;
            tmp.persist_noclobber(demo.join("mix.wav"))?;
        }
        let current = app.session.join("current");
        if current.join("mix.wav").exists() {
            app.tracks
                .lock()
                .unwrap()
                .insert("current".into(), Track::open(current, false)?);
        }
        let demo = Track::open(demo, false)?;
        app.tracks
            .lock()
            .unwrap()
            .insert("demo".into(), demo.clone());
        app.submit(demo, Request::Demo).expect("empty queue");
        let worker = thread::spawn(move || {
            for (track, job) in rx {
                match job {
                    Work::Analyze(request) => {
                        let startup = matches!(request, Request::Demo);
                        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                            track.analyze(request, &models)
                        }))
                        .unwrap_or_else(|_| Err(anyhow::anyhow!("Inference panicked")));
                        let mut pending = track.pending.lock().unwrap();
                        let ready = match result {
                            Ok(tab) => {
                                track.finish(tab);
                                json!({"ready":true})
                            }
                            Err(e) => {
                                eprintln!("{e:#}");
                                let detail = e.to_string();
                                let msg = if detail.starts_with("No active instruments") {
                                    &detail
                                } else if detail.to_lowercase().contains("out of memory") {
                                    "GPU memory is full. Close other GPU apps and try again."
                                } else {
                                    "Processing failed. Check the MVSep Mega download and try again."
                                };
                                let value = json!({"error":msg});
                                track.status.send_replace(value.clone());
                                value
                            }
                        };
                        *pending = false;
                        if startup {
                            let _ = activity.ready.set(ready);
                        }
                    }
                    Work::Codex(job) => {
                        job.run();
                        activity.codex.store(false, SeqCst);
                    }
                }
                drop(track);
                activity.busy.fetch_sub(1, SeqCst);
            }
        });
        Ok((app, worker))
    }

    pub fn ready(&self) -> Option<Value> {
        self.activity.ready.get().cloned()
    }
    pub fn busy(&self) -> bool {
        self.activity.busy.load(SeqCst) > 0 || self.imports.available_permits() < 2
    }
    pub fn get(&self, id: &str) -> Result<Arc<Track>, Error> {
        self.tracks
            .lock()
            .unwrap()
            .get(id)
            .cloned()
            .ok_or_else(|| Error::missing("Track expired. Load the song again."))
    }
    fn enqueue(&self, job: Job) -> Result<(), Error> {
        self.activity.busy.fetch_add(1, SeqCst);
        self.queue.try_send(job).map_err(|_| {
            self.activity.busy.fetch_sub(1, SeqCst);
            Error::conflict("The studio queue is full. Try again shortly.")
        })
    }
    pub fn submit(&self, track: Arc<Track>, request: Request) -> Result<(), Error> {
        let mut pending = track.pending.lock().unwrap();
        if *pending {
            return Err(Error::conflict("This track is already processing."));
        }
        *pending = true;
        let old = track
            .status
            .send_replace(json!({"stage":"Queued","progress":0}));
        self.enqueue((track.clone(), Work::Analyze(request)))
            .inspect_err(|_| {
                track.status.send_replace(old);
                *pending = false;
            })
    }
    pub fn transcribe(&self, track: Arc<Track>, data: Value) -> Result<String, Error> {
        let mut previous = track.codex.lock().unwrap();
        if self.activity.codex.swap(true, SeqCst) {
            return Err(Error::conflict("Codex is already transcribing a stem."));
        }
        let result = (|| {
            let job = Arc::new(
                codex::Job::new(
                    &track.dir,
                    &track.stems.lock().unwrap(),
                    &data,
                    previous.as_deref(),
                )
                .map_err(|e| Error::bad(&e.to_string()))?,
            );
            self.enqueue((track.clone(), Work::Codex(job.clone())))?;
            *previous = Some(job.clone());
            Ok(job.id.clone())
        })();
        if result.is_err() {
            self.activity.codex.store(false, SeqCst);
        }
        result
    }
    pub fn release(&self, id: &str) {
        if !matches!(id, "current" | "demo")
            && let Some(track) = self.tracks.lock().unwrap().remove(id)
        {
            if let Some(job) = track.codex.lock().unwrap().as_ref() {
                job.stop();
            }
            track.status.send_modify(|_| {});
        }
    }
}
impl Drop for Studio {
    fn drop(&mut self) {
        for track in self.tracks.lock().unwrap().values() {
            if let Some(job) = track.codex.lock().unwrap().as_ref() {
                job.stop();
            }
        }
    }
}
