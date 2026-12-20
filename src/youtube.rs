use anyhow::{Context, Result, bail, ensure};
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

async fn download(executable: &Path, deno: &Path, url: &str, source: &Path) -> Result<String> {
    ensure!(
        deno.is_file(),
        "Missing Deno. Run tools/Setup.ps1 to restore YouTube imports."
    );
    let mut runtime = std::ffi::OsString::from("deno:");
    runtime.push(deno);
    // Keep the user's directory out of the output template, which interprets percent signs.
    let mut command = Command::new(executable);
    #[cfg(windows)]
    command.creation_flags(0x08000000);
    let output = command
        .stdin(std::process::Stdio::null())
        .kill_on_drop(true)
        .current_dir(source.parent().context(FAILED)?)
        .arg("--js-runtimes")
        .arg(runtime)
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
        .args(["--", url])
        .output()
        .await
        .context("Could not start yt-dlp. Run tools/Setup.ps1 to restore YouTube imports.")?;
    ensure!(output.status.success(), "{}", failure(&output.stderr));
    downloaded_title(&output.stdout)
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
        let executable = match std::env::var_os("FRETLINE_YTDLP") {
            Some(path) => {
                ensure!(
                    Path::new(&path).is_absolute(),
                    "Use an absolute path for FRETLINE_YTDLP."
                );
                path.into()
            }
            None => std::path::absolute(models.join("yt-dlp.exe"))?,
        };
        let deno = std::path::absolute(models.join("deno.exe"))?;
        let title = download(&executable, &deno, &url, source).await?;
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

    #[tokio::test]
    async fn missing_downloader_reports_the_setup_command() {
        let temp = tempfile::tempdir().unwrap();
        let source = temp.path().join("source");
        let deno = temp.path().join("deno.exe");
        let executable = temp.path().join("yt-dlp.exe");
        let url = "https://youtu.be/abc_123-XYZ";
        let missing = download(&executable, &deno, url, &source)
            .await
            .unwrap_err();
        assert!(missing.to_string().contains("Missing Deno"));
        std::fs::File::create(&deno).unwrap();
        let result = download(&executable, &deno, url, &source).await;
        assert!(result.unwrap_err().to_string().contains("tools/Setup.ps1"));
        assert!(!source.exists());
    }
}
