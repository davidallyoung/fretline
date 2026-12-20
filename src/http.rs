use crate::{
    requests::Request as Analysis,
    studio::{Studio, Track},
    telemetry, youtube,
};
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, FromRequest, Multipart, Path, Query, Request, State},
    http::{Method, StatusCode, header},
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::{delete, get, post},
};
use serde_json::{Value, json};
use std::{collections::HashMap, process::Stdio, sync::Arc, time::Duration};
use tokio::{io::AsyncWriteExt, process::Command, time::timeout};
use tower_http::services::{ServeDir, ServeFile};

type App = Arc<Studio>;
type Data = Result<Json<Value>, Error>;
const LIMIT: usize = 300 * 1024 * 1024;

#[derive(Debug)]
pub struct Error(StatusCode, String);
impl Error {
    pub fn bad(msg: &str) -> Self {
        Self(StatusCode::BAD_REQUEST, msg.into())
    }
    pub fn conflict(msg: &str) -> Self {
        Self(StatusCode::CONFLICT, msg.into())
    }
    pub fn missing(msg: &str) -> Self {
        Self(StatusCode::NOT_FOUND, msg.into())
    }
    fn internal(error: impl std::fmt::Display) -> Self {
        eprintln!("{error}");
        Self(
            StatusCode::INTERNAL_SERVER_ERROR,
            "Processing failed. Check the studio console.".into(),
        )
    }
}
impl IntoResponse for Error {
    fn into_response(self) -> Response {
        (self.0, Json(json!({"error":self.1}))).into_response()
    }
}
async fn local(req: Request, next: Next) -> Result<Response, Error> {
    let host = req
        .headers()
        .get(header::HOST)
        .and_then(|h| h.to_str().ok())
        .and_then(|h| h.split(':').next());
    if !matches!(host, Some("127.0.0.1" | "localhost"))
        || (req.method() != Method::GET
            && req.headers().get("x-fretline").is_none_or(|h| h != "local"))
    {
        return Err(Error(StatusCode::FORBIDDEN, "Access denied.".into()));
    }
    if req
        .headers()
        .get(header::CONTENT_LENGTH)
        .and_then(|h| h.to_str().ok()?.parse::<usize>().ok())
        .is_some_and(|n| n > LIMIT)
    {
        return Err(Error(
            StatusCode::PAYLOAD_TOO_LARGE,
            "The data value transmitted exceeds the capacity limit.".into(),
        ));
    }
    Ok(next.run(req).await)
}

async fn body(req: Request) -> Result<Value, Error> {
    Json::<Value>::from_request(req, &())
        .await
        .map(|j| j.0)
        .map_err(|e| Error(e.status(), "Expected a JSON request.".into()))
}
async fn load(State(app): State<App>, req: Request) -> Data {
    let _slot = app.imports.acquire().await.map_err(Error::internal)?;
    let key = uuid::Uuid::new_v4().simple().to_string();
    let dir = app.session.join(&key);
    let guard = tempfile::Builder::new()
        .prefix(&key)
        .rand_bytes(0)
        .tempdir_in(&app.session)
        .map_err(Error::internal)?;
    let source = dir.join("source");
    let title = if req
        .headers()
        .get(header::CONTENT_TYPE)
        .is_some_and(|h| h.as_bytes().starts_with(b"application/json"))
    {
        let data = body(req).await?;
        Some(
            youtube::fetch(data["url"].as_str().unwrap_or(""), &source, &app.models)
                .await
                .map_err(|e| Error::bad(&e.to_string()))?,
        )
    } else {
        let missing = || Error::bad("Select an audio file first.");
        let mut form = Multipart::from_request(req, &())
            .await
            .map_err(|_| missing())?;
        loop {
            let mut field = form
                .next_field()
                .await
                .map_err(|_| missing())?
                .ok_or_else(missing)?;
            if field.name() != Some("file") || field.file_name().is_none() {
                continue;
            }
            let mut file = tokio::fs::File::create(&source)
                .await
                .map_err(Error::internal)?;
            while let Some(chunk) = field
                .chunk()
                .await
                .map_err(|e| Error(e.status(), e.body_text()))?
            {
                file.write_all(&chunk).await.map_err(Error::internal)?;
            }
            file.flush().await.map_err(Error::internal)?;
            break;
        }
        None
    };
    let mix = dir.join("mix.wav");
    let invalid = || Error::bad("Could not read that song. Try a WAV, MP3, FLAC or M4A file.");
    let mut ffmpeg = Command::new(app.models.join("ffmpeg.exe"));
    #[cfg(windows)]
    ffmpeg.creation_flags(0x08000000);
    let result = timeout(
        Duration::from_secs(120),
        ffmpeg
            .kill_on_drop(true)
            .stderr(Stdio::null())
            .args([
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "wav,mp3,flac,mov,mp4,m4a,3gp,3g2,mj2,aac,ogg,aiff,matroska,webm",
                "-i",
            ])
            .arg(&source)
            .args(["-map", "0:a:0", "-ac", "2", "-ar", "44100", "-t", "601"])
            .arg(&mix)
            .status(),
    )
    .await
    .map_err(|_| invalid())?
    .map_err(Error::internal)?;
    if !result.success() {
        return Err(invalid());
    }
    std::fs::remove_file(source).map_err(Error::internal)?;
    let frames = hound::WavReader::open(&mix)
        .map_err(|_| invalid())?
        .duration();
    if !(44100..=600 * 44100).contains(&frames) {
        return Err(Error::bad(
            "Choose a song between 1 second and 10 minutes long.",
        ));
    }
    let track = tokio::task::spawn_blocking(move || Track::open(dir, true))
        .await
        .map_err(Error::internal)?
        .map_err(Error::internal)?;
    let _ = guard.keep();
    let response = json!({"id":key,"mix":track.mix,"title":title});
    app.tracks.lock().unwrap().insert(key, track);
    Ok(Json(response))
}
async fn run(
    State(app): State<App>,
    Path(id): Path<String>,
    req: Request,
) -> Result<impl IntoResponse, Error> {
    let data = body(req).await?;
    let track = app.get(&id)?;
    let request = Analysis::parse(&data, &track.stems.lock().unwrap())?;
    app.submit(track, request)?;
    Ok((StatusCode::ACCEPTED, Json(json!({}))))
}
async fn status(
    State(app): State<App>,
    Path(id): Path<String>,
    Query(query): Query<HashMap<String, String>>,
) -> Data {
    let mut state = app.get(&id)?.status.subscribe();
    if query.get("wait").is_some_and(|s| s == "1") {
        let _ = timeout(
            Duration::from_millis(350),
            state.wait_for(|v| v.get("stage").is_none()),
        )
        .await;
        app.get(&id)?;
    }
    Ok(Json(state.borrow().clone()))
}
async fn audio(track: Arc<Track>, part: Option<String>, req: Request) -> Result<Response, Error> {
    let file = if let Some(part) = part {
        if !track.stems.lock().unwrap().contains_key(&part) {
            return Err(Error::missing("Unknown stem."));
        }
        track.dir.join("mega").join(format!("{part}.wav"))
    } else {
        track.dir.join("mix.wav")
    };
    let mut response = ServeFile::new(file)
        .try_call(req)
        .await
        .map_err(Error::internal)?
        .into_response();
    response
        .headers_mut()
        .insert(header::CONTENT_TYPE, "audio/wav".parse().unwrap());
    response.extensions_mut().insert(track);
    Ok(response)
}
fn song(app: &Studio, resume: bool) -> Data {
    let saved = resume && app.tracks.lock().unwrap().contains_key("current");
    let id = if saved { "current" } else { "demo" };
    let mut value = json!({"id":id,"mix":app.get(id)?.mix,"diagnostics":telemetry::managed(),"device":app.device});
    if saved {
        value["title"] = json!("Saved song")
    }
    Ok(Json(value))
}
async fn codex(
    State(app): State<App>,
    Path(id): Path<String>,
    req: Request,
) -> Result<impl IntoResponse, Error> {
    let data = body(req).await?;
    let job = app.transcribe(app.get(&id)?, data)?;
    Ok((StatusCode::ACCEPTED, Json(json!({"job":job}))))
}
async fn job(
    State(app): State<App>,
    Path((id, key)): Path<(String, String)>,
    method: Method,
) -> Data {
    let track = app.get(&id)?;
    let current = track.codex.lock().unwrap();
    let job = current
        .as_ref()
        .filter(|j| j.id == key)
        .ok_or_else(|| Error::missing("This Codex session is no longer available."))?;
    if method == Method::DELETE {
        job.stop();
    }
    Ok(Json(job.status()))
}
async fn readiness(State(app): State<App>) -> impl IntoResponse {
    let value = app
        .ready()
        .unwrap_or_else(|| json!({"stage":"Preparing Night Drive"}));
    let status = if value["ready"] == true {
        StatusCode::OK
    } else {
        StatusCode::SERVICE_UNAVAILABLE
    };
    (status, Json(value))
}

async fn release(State(app): State<App>, Path(id): Path<String>) -> Json<Value> {
    app.release(&id);
    Json(json!({}))
}

async fn mix(
    State(app): State<App>,
    Path(id): Path<String>,
    req: Request,
) -> Result<Response, Error> {
    audio(app.get(&id)?, None, req).await
}

async fn stem(
    State(app): State<App>,
    Path((id, part)): Path<(String, String)>,
    req: Request,
) -> Result<Response, Error> {
    audio(app.get(&id)?, Some(part), req).await
}

pub fn router(app: App) -> Router {
    Router::new()
        .route_service("/", ServeFile::new("static/index.html"))
        .nest_service("/static", ServeDir::new("static"))
        .route(
            "/demo",
            get(|State(app): State<App>| async move { song(&app, false) }),
        )
        .route(
            "/resume",
            get(|State(app): State<App>| async move { song(&app, true) }),
        )
        .route("/ready", get(readiness))
        .route(
            "/busy",
            get(|State(app): State<App>| async move { Json(json!({"busy":app.busy()})) }),
        )
        .route("/track/{id}", delete(release))
        .route("/audio/{id}/mix", get(mix))
        .route("/audio/{id}/mega/{part}", get(stem))
        .route("/load", post(load))
        .route("/run/{id}", post(run))
        .route("/status/{id}", get(status))
        .route("/codex/{id}", post(codex))
        .route("/codex/{id}/{key}", get(job).delete(job))
        .route(
            "/ui-timing",
            post(telemetry::ui).layer(DefaultBodyLimit::max(1024)),
        )
        .route("/playback-error", post(telemetry::playback_error))
        .fallback(|| async { Error::missing("The requested URL was not found on the server.") })
        .layer(DefaultBodyLimit::max(LIMIT))
        .layer(middleware::from_fn(telemetry::http))
        .layer(middleware::from_fn(local))
        .with_state(app)
}
