use anyhow::{Context, Result, ensure};
use axum::{
    Json,
    extract::{MatchedPath, Request},
    http::{HeaderMap, StatusCode},
    middleware::Next,
    response::Response,
};
use serde_json::{Value, json};
use std::{
    env,
    io::{BufRead, BufReader, Write},
    net::{SocketAddr, TcpStream},
    sync::{
        OnceLock,
        mpsc::{self, SyncSender},
    },
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};
use url::Url;
use uuid::Uuid;

static EXPORTER: OnceLock<SyncSender<(&'static str, Vec<u8>)>> = OnceLock::new();

pub fn managed() -> bool {
    EXPORTER.get().is_some()
}

fn address(endpoint: &str) -> Result<SocketAddr> {
    const LOCAL: &str = "Fretline requires a local Aspire OTLP HTTP endpoint.";
    let url = Url::parse(endpoint).context(LOCAL)?;
    ensure!(
        url.scheme() == "http"
            && url.username().is_empty()
            && url.password().is_none()
            && url.query().is_none()
            && url.fragment().is_none()
            && url.path() == "/",
        LOCAL
    );
    let host = match url.host_str() {
        Some("localhost" | "127.0.0.1") => "127.0.0.1",
        Some("[::1]") => "::1",
        _ => anyhow::bail!(LOCAL),
    };
    Ok(SocketAddr::new(
        host.parse()?,
        url.port_or_known_default().context(LOCAL)?,
    ))
}

pub fn configure() -> Result<()> {
    if env::var("FRETLINE_ASPIRE").as_deref() != Ok("1") {
        return Ok(());
    }
    let addr = address(&env::var("OTEL_EXPORTER_OTLP_ENDPOINT").unwrap_or_default())?;
    let mut headers = String::new();
    let raw = env::var("OTEL_EXPORTER_OTLP_HEADERS").unwrap_or_default();
    for field in raw.split(',') {
        if let Some((name, value)) = field.split_once('=')
            && name.trim().eq_ignore_ascii_case("x-otlp-api-key")
        {
            let key = axum::http::HeaderValue::from_str(value.trim())?;
            headers = format!("x-otlp-api-key: {}\r\n", key.to_str()?);
        }
    }
    let service = env::var("OTEL_SERVICE_NAME").unwrap_or_else(|_| "studio".to_owned());
    let mut resource = Message::default();
    resource.attribute(1, "service.name", &service);
    if let Ok(attrs) = env::var("OTEL_RESOURCE_ATTRIBUTES") {
        for field in attrs.split(',') {
            if let Some((name, value)) = field.split_once('=')
                && matches!(name, "service.instance.id" | "service.namespace")
            {
                resource.attribute(1, name, value);
            }
        }
    }
    let (tx, rx) = mpsc::sync_channel::<(&'static str, Vec<u8>)>(256);
    std::thread::Builder::new()
        .name("aspire".into())
        .spawn(move || {
            let mut warned = false;
            while let Ok((signal, payload)) = rx.recv() {
                let data = envelope(&resource, &payload);
                if post(addr, &headers, signal, &data).is_err() && !warned {
                    eprintln!("Could not export local Aspire diagnostics.");
                    warned = true;
                }
            }
        })?;
    let _ = EXPORTER.set(tx);
    Ok(())
}

fn post(addr: SocketAddr, headers: &str, signal: &str, data: &[u8]) -> Result<()> {
    let limit = Duration::from_secs(1);
    let mut stream = TcpStream::connect_timeout(&addr, limit)?;
    stream.set_read_timeout(Some(limit))?;
    stream.set_write_timeout(Some(limit))?;
    write!(
        stream,
        "POST /v1/{signal} HTTP/1.1\r\nHost: {addr}\r\n{headers}Content-Type: application/x-protobuf\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        data.len()
    )?;
    stream.write_all(data)?;
    let mut status = String::new();
    BufReader::new(stream).read_line(&mut status)?;
    ensure!(
        status.split_ascii_whitespace().nth(1) == Some("200"),
        "Collector rejected telemetry"
    );
    Ok(())
}

#[derive(Default)]
struct Message(Vec<u8>);
impl Message {
    fn varint(&mut self, mut n: usize) {
        while n >= 128 {
            self.0.push(n as u8 | 128);
            n >>= 7;
        }
        self.0.push(n as u8);
    }
    fn int(&mut self, field: usize, n: usize) {
        self.varint(field << 3);
        self.varint(n);
    }
    fn fixed(&mut self, field: usize, n: u64) {
        self.varint((field << 3) | 1);
        self.0.extend_from_slice(&n.to_le_bytes());
    }
    fn bytes(&mut self, field: usize, bytes: &[u8]) {
        self.varint((field << 3) | 2);
        self.varint(bytes.len());
        self.0.extend_from_slice(bytes);
    }
    fn text(&mut self, field: usize, value: &str) {
        self.bytes(field, value.as_bytes());
    }
    fn nested(&mut self, field: usize, fill: impl FnOnce(&mut Message)) {
        let mut inner = Message::default();
        fill(&mut inner);
        self.bytes(field, &inner.0);
    }
    fn attribute(&mut self, field: usize, key: &str, value: &str) {
        self.nested(field, |kv| {
            kv.text(1, key);
            kv.nested(2, |v| v.text(1, value));
        });
    }
    fn send(self, signal: &'static str) {
        if let Some(tx) = EXPORTER.get() {
            let _ = tx.try_send((signal, self.0));
        }
    }
}

fn envelope(resource: &Message, payload: &[u8]) -> Vec<u8> {
    let mut request = Message::default();
    request.nested(1, |batch| {
        batch.bytes(1, &resource.0);
        batch.nested(2, |scope| {
            scope.nested(1, |s| s.text(1, "fretline.audio"));
            scope.bytes(2, payload);
        });
    });
    request.0
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos() as u64
}

type Labels<'a> = &'a [(&'static str, &'a str)];

fn duration(name: &str, elapsed: Duration, labels: Labels) {
    const BOUNDS: [f64; 15] = [
        0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1., 2., 5., 10., 30., 60., 300., 600.,
    ];
    let mut metric = Message::default();
    metric.text(1, name);
    metric.text(3, "s");
    let end = now();
    let seconds = elapsed.as_secs_f64();
    metric.nested(9, |histogram| {
        histogram.int(2, 1);
        histogram.nested(1, |point| {
            for &(k, v) in labels {
                point.attribute(9, k, v);
            }
            point.fixed(2, end.saturating_sub(elapsed.as_nanos() as u64));
            point.fixed(3, end);
            point.fixed(4, 1);
            point.fixed(5, seconds.to_bits());
            let bucket = BOUNDS.partition_point(|&b| b < seconds);
            for i in 0..=BOUNDS.len() {
                point.fixed(6, u64::from(i == bucket));
            }
            for bound in BOUNDS {
                point.fixed(7, bound.to_bits());
            }
        });
    });
    metric.send("metrics");
}

fn counter(name: &str, value: u64, labels: Labels) {
    let mut metric = Message::default();
    metric.text(1, name);
    metric.nested(7, |sum| {
        sum.int(2, 1);
        sum.int(3, 1);
        sum.nested(1, |point| {
            for &(k, v) in labels {
                point.attribute(7, k, v);
            }
            point.fixed(3, now());
            point.fixed(6, value);
        });
    });
    metric.send("metrics");
}

fn span(name: &str, elapsed: Duration, ok: bool, labels: Labels, parent: Option<&str>) -> String {
    let mut trace = Uuid::new_v4();
    let id = Uuid::new_v4();
    let mut span = Message::default();
    if let Some(parent) = parent {
        let parts: Vec<_> = parent.split('-').collect();
        if let ["00", t, p, "01"] = parts.as_slice()
            && t.len() == 32
            && p.len() == 16
            && let Ok(parsed) = Uuid::parse_str(t)
            && let Ok(previous) = u64::from_str_radix(p, 16)
            && !parsed.is_nil()
            && previous != 0
        {
            trace = parsed;
            span.bytes(4, &previous.to_be_bytes());
        }
    }
    let end = now();
    span.bytes(1, trace.as_bytes());
    span.bytes(2, &id.as_bytes()[..8]);
    span.text(5, name);
    span.int(6, 1);
    span.fixed(7, end.saturating_sub(elapsed.as_nanos() as u64));
    span.fixed(8, end);
    for &(key, value) in labels {
        span.attribute(9, key, value);
    }
    span.nested(15, |status| status.int(3, if ok { 1 } else { 2 }));
    span.send("traces");
    format!(
        "00-{}-{}-01",
        trace.simple(),
        &id.simple().to_string()[..16]
    )
}

fn outcome(ok: bool) -> &'static str {
    if ok { "ok" } else { "error" }
}

pub fn stage<T, E>(
    name: &'static str,
    cached: Option<bool>,
    f: impl FnOnce() -> Result<T, E>,
) -> Result<T, E> {
    if !managed() {
        return f();
    }
    let start = Instant::now();
    let result = f();
    let elapsed = start.elapsed();
    let mut labels = vec![("stage", name), ("outcome", outcome(result.is_ok()))];
    if let Some(hit) = cached {
        labels.push(("cached", if hit { "true" } else { "false" }));
        counter(
            "fretline.cache.lookups",
            1,
            &[
                ("cache", "notes"),
                ("result", if hit { "hit" } else { "miss" }),
            ],
        );
    }
    duration("fretline.audio.duration", elapsed, &labels);
    span(name, elapsed, result.is_ok(), &labels, None);
    result
}

pub async fn http(req: Request, next: Next) -> Response {
    if !managed() {
        return next.run(req).await;
    }
    let endpoint = req
        .extensions()
        .get::<MatchedPath>()
        .map(|route| route.as_str().split('/').nth(1).unwrap_or(""))
        .unwrap_or("unknown")
        .to_owned();
    let start = Instant::now();
    let mut response = next.run(req).await;
    let elapsed = start.elapsed();
    let status = response.status().as_u16().to_string();
    let labels = [("endpoint", endpoint.as_str()), ("status", status.as_str())];
    duration("fretline.http.duration", elapsed, &labels);
    if let Some(size) = response
        .headers()
        .get("content-length")
        .and_then(|v| v.to_str().ok()?.parse().ok())
    {
        counter("fretline.http.response.size", size, &labels);
    }
    if matches!(endpoint.as_str(), "run" | "load") {
        let name = if endpoint == "run" {
            "analysis.submit"
        } else {
            "audio.import"
        };
        let parent = span(name, elapsed, response.status().is_success(), &labels, None);
        if let Ok(value) = parent.parse() {
            response.headers_mut().insert("traceparent", value);
        }
    }
    response
}

fn timing(data: &Value) -> Option<(&str, Duration, bool)> {
    let action = data["action"].as_str()?;
    let ms = data["ms"].as_f64()?;
    let ok = data["ok"].as_bool()?;
    if !matches!(
        action,
        "open"
            | "import"
            | "youtube"
            | "split"
            | "tab"
            | "render"
            | "synthesize"
            | "export"
            | "play.mix"
            | "play.tab"
            | "play.stem"
            | "switch"
            | "cached_tab"
            | "metronome"
    ) || !(0.0..=3_600_000.).contains(&ms)
    {
        return None;
    }
    Some((action, Duration::from_secs_f64(ms / 1000.), ok))
}

pub async fn ui(headers: HeaderMap, Json(data): Json<Value>) -> Response {
    use axum::response::IntoResponse;
    if managed()
        && headers
            .get("content-length")
            .and_then(|v| v.to_str().ok()?.parse::<usize>().ok())
            .is_some_and(|n| n <= 256)
        && let Some((action, elapsed, ok)) = timing(&data)
    {
        let labels = [("action", action), ("outcome", outcome(ok))];
        duration("fretline.ui.duration", elapsed, &labels);
        let parent = headers.get("traceparent").and_then(|h| h.to_str().ok());
        if parent.is_some() || !ok || matches!(action, "open" | "export" | "synthesize") {
            span(&format!("ui.{action}"), elapsed, ok, &labels, parent);
        }
        return StatusCode::NO_CONTENT.into_response();
    }
    (
        StatusCode::BAD_REQUEST,
        Json(json!({"error":"Invalid timing."})),
    )
        .into_response()
}

pub async fn playback_error() -> Json<Value> {
    if managed() {
        counter("fretline.playback.errors", 1, &[]);
        let mut log = Message::default();
        log.fixed(1, now());
        log.int(2, 17);
        log.text(3, "ERROR");
        log.nested(5, |v| v.text(1, "Playback failed"));
        log.send("logs");
    }
    Json(json!({}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_local_aspire_http() {
        for address_text in [
            "http://localhost:4318",
            "http://127.0.0.1:4318/",
            "http://[::1]:4318",
        ] {
            assert!(address(address_text).unwrap().ip().is_loopback());
        }
        for invalid in [
            "http://example.org",
            "http://localhost:4318@elsewhere",
            "http://name@localhost:4318",
            "file:///private",
            "http://localhost/private",
        ] {
            assert!(address(invalid).is_err());
        }
    }
    #[test]
    fn only_known_actions_and_bounded_times() {
        assert_eq!(
            timing(&json!({"action":"tab","ms":420,"ok":true})),
            Some(("tab", Duration::from_millis(420), true))
        );
        for invalid in [
            json!({"action":"private.wav","ms":0,"ok":true}),
            json!({"action":"open","ms":true,"ok":true}),
            json!({"action":"open","ms":3600001,"ok":true}),
            json!({"action":"open","ms":0,"ok":"yes"}),
        ] {
            assert!(timing(&invalid).is_none());
        }
    }
}
