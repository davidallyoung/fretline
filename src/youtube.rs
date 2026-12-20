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

fn command(executable: &Path) -> Command {
    let mut process = Command::new(executable);
    #[cfg(windows)]
    process.creation_flags(0x08000000);
    process
        .stdin(std::process::Stdio::null())
        .kill_on_drop(true);
    process
}

async fn run(cmd: &mut Command) -> Result<Vec<u8>> {
    let result = cmd.output().await.context(
        "Check the YouTube helper path or run tools/Setup.ps1 -WithYouTube. You can also load a local file.",
    )?;
    if result.status.success() {
        return Ok(result.stdout);
    }
    bail!(failure(&result.stderr))
}

fn failure(stderr: &[u8]) -> &'static str {
    let error = String::from_utf8_lossy(stderr).to_ascii_lowercase();
    if ["sign in", "private video", "members-only"]
        .iter()
        .any(|x| error.contains(x))
    {
        return "YouTube requires sign-in for this request. Load an audio file instead.";
    }
    if error.contains("403 forbidden")
        || error.contains("403: forbidden")
        || error.contains("status code: 403")
    {
        return "YouTube declined the audio download. Check for a helper update or load a local file.";
    }
    if error.contains("unavailable") || error.contains("not available") {
        return "YouTube didn't make this audio available. Try another public video or load a file.";
    }
    FAILED
}

async fn youtubedr(executable: &Path, url: &str, source: &Path) -> Result<String> {
    let info = run(command(executable).args(["info", "--format", "json", url])).await?;
    let video: Video = serde_json::from_slice(&info).context(FAILED)?;
    let tag = video.stream()?.to_string();
    run(command(executable)
        .args(["download", "--quality", &tag, "--directory"])
        .arg(source.parent().context(FAILED)?)
        .arg("--filename")
        .arg(source.file_name().context(FAILED)?)
        .arg(url))
    .await?;
    Ok(video.title)
}

async fn yt_dlp(executable: &Path, url: &str, source: &Path) -> Result<String> {
    // Keep the user's directory out of the output template, which interprets percent signs.
    let output = run(command(executable)
        .current_dir(source.parent().context(FAILED)?)
        .args([
            "--ignore-config",
            "--no-plugin-dirs",
            "--no-cache-dir",
            "--no-playlist",
            "--no-progress",
            "--no-simulate",
            "--encoding",
            "utf-8",
            "--fixup",
            "never",
            "--socket-timeout",
            "15",
            "--retries",
            "1",
            "--extractor-retries",
            "1",
            "--fragment-retries",
            "1",
            "--max-filesize",
            "300M",
            "--match-filters",
            "duration >= 1 & duration <= 600 & !is_live & !is_upcoming",
            "--format",
            "bestaudio[ext=webm]/bestaudio[ext=m4a]/bestaudio",
            "--print",
            "after_move:%(title)j",
            "--output",
        ])
        .arg(source.file_name().context(FAILED)?)
        .args(["--", url]))
    .await?;
    downloaded_title(&output)
}

fn downloaded_title(output: &[u8]) -> Result<String> {
    // A recording rejected by the duration filter can still yield a successful exit.
    ensure!(!output.trim_ascii().is_empty(), LIMITS);
    serde_json::from_slice(output).context(FAILED)
}

pub async fn fetch(link: &str, source: &Path, models: &Path) -> Result<String> {
    let id = video_id(link)?;
    let url = format!("https://www.youtube.com/watch?v={id}");
    tokio::time::timeout(Duration::from_secs(180), async {
        let installed = models.join("yt-dlp.exe");
        let title = if let Some(path) = std::env::var_os("FRETLINE_YTDLP") {
            let path = Path::new(&path);
            ensure!(
                path.is_absolute(),
                "Use an absolute path for FRETLINE_YTDLP."
            );
            yt_dlp(path, &url, source).await?
        } else if let Some(path) = std::env::var_os("FRETLINE_YOUTUBEDR") {
            youtubedr(Path::new(&path), &url, source).await?
        } else if installed.is_file() {
            yt_dlp(&std::path::absolute(installed)?, &url, source).await?
        } else {
            youtubedr(Path::new("youtubedr"), &url, source).await?
        };
        let bytes = tokio::fs::metadata(source).await.context(FAILED)?.len();
        ensure!((1..=MAX).contains(&bytes), LIMITS);
        Ok(if title.trim().is_empty() {
            "YouTube audio".into()
        } else {
            title
        })
    })
    .await
    .context("YouTube timed out. Try again or load an audio file.")?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reads_only_one_completed_download() {
        assert_eq!(
            downloaded_title("\"Guitar \\\"solo\\\" 🎸\"\r\n".as_bytes()).unwrap(),
            "Guitar \"solo\" 🎸"
        );
        assert_eq!(downloaded_title(b"\n").unwrap_err().to_string(), LIMITS);
        assert!(downloaded_title(b"\"first\"\n\"second\"").is_err());
        assert!(downloaded_title(b"unexpected output").is_err());
    }

    #[test]
    fn distinguishes_restrictions_without_exposing_helper_output() {
        assert!(failure(b"Sign in first").contains("sign-in"));
        assert!(failure(b"unexpected status code: 403").contains("declined"));
        assert!(failure(b"HTTP Error 403: Forbidden").contains("declined"));
        assert_eq!(failure(b"HTTP error for private-song-403"), FAILED);
    }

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
