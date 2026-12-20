use anyhow::{Context, Result, bail, ensure};
use serde::Deserialize;
use std::{path::Path, time::Duration};
use tokio::process::Command;
use url::Url;

const INVALID: &str =
    "Paste a link to one YouTube video, such as youtube.com/watch?v=… or youtu.be/….";
const LIMITS: &str =
    "Choose a recorded video between 1 second and 10 minutes with audio under 300 MB.";
const FAILED: &str =
    "YouTube import failed. Check your connection and try another link or a local file.";
const MAX: u64 = 300 * 1024 * 1024;

fn video_id(link: &str) -> Result<String> {
    ensure!((1..=4096).contains(&link.len()), INVALID);
    let link = link.trim();
    let url = if link.contains("://") {
        Url::parse(link)
    } else {
        Url::parse(&format!("https://{link}"))
    }
    .context(INVALID)?;
    ensure!(
        matches!(url.scheme(), "https" | "http")
            && url.username().is_empty()
            && url.password().is_none()
            && url.port().is_none(),
        INVALID
    );
    let path = url.path().trim_end_matches('/');
    let id = match url.host_str() {
        Some("youtu.be" | "www.youtu.be") => path.strip_prefix('/').context(INVALID)?.to_owned(),
        Some("youtube.com" | "www.youtube.com" | "m.youtube.com" | "music.youtube.com") => {
            if path == "/watch" {
                url.query_pairs()
                    .find(|(k, _)| k == "v")
                    .context(INVALID)?
                    .1
                    .into_owned()
            } else {
                ["/shorts/", "/embed/", "/live/"]
                    .iter()
                    .find_map(|prefix| path.strip_prefix(prefix))
                    .context(INVALID)?
                    .to_owned()
            }
        }
        _ => bail!(INVALID),
    };
    ensure!(
        id.len() == 11
            && id
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-')),
        INVALID
    );
    Ok(id)
}

#[derive(Deserialize)]
#[serde(rename_all = "PascalCase")]
struct Video {
    title: String,
    duration: String,
    formats: Option<Vec<Stream>>,
}
#[derive(Deserialize)]
#[serde(rename_all = "PascalCase")]
struct Stream {
    itag: u32,
    size: u64,
    bitrate: u64,
    mime_type: String,
}

impl Video {
    fn stream(&self) -> Result<u32> {
        let duration = self.duration.strip_suffix('s').context(LIMITS)?;
        let (min, sec) = duration.split_once('m').unwrap_or(("0", duration));
        let seconds = min.parse::<u32>().context(LIMITS)? as f64 * 60.0
            + sec.parse::<f64>().context(LIMITS)?;
        ensure!((1.0..=600.0).contains(&seconds), LIMITS);
        self.formats
            .iter()
            .flatten()
            .filter(|s| s.itag != 0 && s.mime_type.starts_with("audio/") && s.size <= MAX)
            .max_by_key(|s| (s.mime_type.starts_with("audio/webm"), s.bitrate))
            .map(|s| s.itag)
            .context(LIMITS)
    }
}

fn command(action: &str) -> Command {
    let mut process =
        Command::new(std::env::var_os("FRETLINE_YOUTUBEDR").unwrap_or_else(|| "youtubedr".into()));
    #[cfg(windows)]
    process.creation_flags(0x08000000);
    process.arg(action).kill_on_drop(true);
    process
}

async fn run(cmd: &mut Command) -> Result<Vec<u8>> {
    let result = cmd
        .output()
        .await
        .context("Install youtubedr to import a YouTube video, or load a local file.")?;
    if result.status.success() {
        return Ok(result.stdout);
    }
    let error = String::from_utf8_lossy(&result.stderr).to_ascii_lowercase();
    if ["sign in", "private video", "members-only"]
        .iter()
        .any(|x| error.contains(x))
    {
        bail!("YouTube requires sign-in for this request. Load an audio file instead.");
    }
    if error.contains("unavailable") || error.contains("not available") {
        bail!("YouTube didn't make this audio available. Try another public video or load a file.");
    }
    bail!(FAILED)
}

pub async fn fetch(link: &str, source: &Path) -> Result<String> {
    let id = video_id(link)?;
    let url = format!("https://www.youtube.com/watch?v={id}");
    tokio::time::timeout(Duration::from_secs(180), async {
        let info = run(command("info").args(["--format", "json", &url])).await?;
        let video: Video = serde_json::from_slice(&info).context(FAILED)?;
        let tag = video.stream()?.to_string();
        run(command("download")
            .args(["--quality", &tag, "--directory"])
            .arg(source.parent().context(FAILED)?)
            .arg("--filename")
            .arg(source.file_name().context(FAILED)?)
            .arg(&url))
        .await?;
        let bytes = tokio::fs::metadata(source).await.context(FAILED)?.len();
        ensure!((1..=MAX).contains(&bytes), LIMITS);
        Ok(if video.title.is_empty() {
            "YouTube audio".into()
        } else {
            video.title
        })
    })
    .await
    .context("YouTube timed out. Try again or load an audio file.")?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn one_video_only() {
        for link in [
            "https://www.youtube.com/watch?v=abc_123-XYZ&list=PLtest",
            "youtu.be/abc_123-XYZ?si=hi",
            "https://music.youtube.com/watch?v=abc_123-XYZ",
            "http://m.youtube.com/shorts/abc_123-XYZ",
            "https://www.youtube.com/embed/abc_123-XYZ",
        ] {
            assert_eq!(video_id(link).unwrap(), "abc_123-XYZ");
        }
        for link in [
            "",
            "youtube.com/playlist?list=PLtest",
            "youtube.com.example.org/watch?v=abc_123-XYZ",
            "http://user@youtu.be/abc_123-XYZ",
            "ftp://youtu.be/abc_123-XYZ",
            "youtu.be/abc_123-XYZ/extra",
            "youtu.be/wrong-length",
        ] {
            assert!(video_id(link).is_err());
        }
    }
    #[test]
    fn selects_audio_and_checks_duration_and_size() {
        let mut video: Video = serde_json::from_str(
            r#"{"Title":"Test","Duration":"10m0s","Formats":[
            {"Itag":1,"Size":200,"Bitrate":999,"MimeType":"video/webm"},
            {"Itag":2,"Size":300,"Bitrate":400,"MimeType":"audio/mp4"},
            {"Itag":3,"Size":400,"Bitrate":300,"MimeType":"audio/webm; codecs=opus"}]}"#,
        )
        .unwrap();
        assert_eq!(video.stream().unwrap(), 3);
        video.duration = "10m1s".into();
        assert!(video.stream().is_err());
        video.duration = "1s".into();
        for stream in video.formats.as_mut().unwrap() {
            stream.size = MAX + 1;
        }
        assert!(video.stream().is_err());
    }
}
