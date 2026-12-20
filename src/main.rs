mod analysis;
mod audio;
mod codex;
mod detection;
mod http;
mod mega;
mod requests;
mod studio;
mod tablature;
mod telemetry;
mod youtube;

use anyhow::{Context, Result, ensure};
use std::{env, fs, path::PathBuf};
use tokio::net::TcpListener;

fn directory(name: &str, default: &str) -> PathBuf {
    env::var_os(name)
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(default))
}

#[tokio::main]
async fn main() -> Result<()> {
    telemetry::configure()?;
    let parent = env::args().any(|arg| arg == "--parent");
    let port: u16 = env::var("FRETLINE_PORT")
        .unwrap_or_else(|_| "7861".into())
        .parse()
        .context("Invalid FRETLINE_PORT")?;
    ensure!(
        port != 0 || parent,
        "FRETLINE_PORT must be an integer from 1 to 65535."
    );
    let session = directory("FRETLINE_SESSION", ".session");
    fs::create_dir_all(&session)?;
    let lease = fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(session.join("studio.lock"))?;
    lease
        .try_lock()
        .context("This session is in use by another studio.")?;
    let listener = TcpListener::bind(("127.0.0.1", port)).await?;
    let (studio, worker) = studio::Studio::start(session, directory("FRETLINE_MODELS", ".models"))?;
    let url = format!("http://{}", listener.local_addr()?);
    println!("{url}");
    let shutdown = async move {
        if parent {
            let _ = tokio::task::spawn_blocking(|| std::io::stdin().read_line(&mut String::new()))
                .await;
        } else {
            let _ = tokio::signal::ctrl_c().await;
        }
    };
    axum::serve(listener, http::router(studio))
        .with_graceful_shutdown(shutdown)
        .await?;
    worker
        .join()
        .map_err(|_| anyhow::anyhow!("Inference worker failed"))?;
    Ok(())
}
