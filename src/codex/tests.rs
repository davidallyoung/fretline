use super::*;
use base64::prelude::*;
use std::{
    collections::HashSet,
    fs,
    sync::{Barrier, Condvar, atomic::AtomicUsize},
    thread,
    time::Duration,
};

fn setup(seconds: usize) -> Result<tempfile::TempDir> {
    let temp = tempfile::tempdir()?;
    let folder = temp.path().join("mega");
    fs::create_dir(&folder)?;
    let mut stereo = vec![[0., 0.]; seconds * 44100];
    for i in (0..seconds).step_by(14) {
        stereo[i * 44100 + 22050][1] = 0.4;
    }
    audio::write(&folder.join("private-title.wav"), &stereo)?;
    Ok(temp)
}

fn job(temp: &tempfile::TempDir, channel: &str, capo: i32, previous: Option<&Job>) -> Result<Job> {
    let stems = json!({"private-title":{"codexSessions":1}});
    let data = json!({"part":"private-title","sendStem":true,"channel":channel,"capo":capo});
    Job::new(temp.path(), stems.as_object().unwrap(), &data, previous)
}

#[test]
fn full_stem_consent_and_channel() -> Result<()> {
    let temp = setup(1)?;
    let stems = json!({"private-title":{"codexSessions":1},"drums":{}});
    for invalid in [
        json!({}),
        json!({"sendStem":1}),
        json!({"sendStem":true,"startMs":0}),
        json!({"sendStem":true,"endMs":100}),
        json!({"sendStem":true,"part":"drums"}),
        json!({"sendStem":true,"channel":"left"}),
    ] {
        let mut data = json!({"part":"private-title","channel":"both"});
        data.as_object_mut()
            .unwrap()
            .extend(invalid.as_object().unwrap().clone());
        assert!(Job::new(temp.path(), stems.as_object().unwrap(), &data, None).is_err());
    }
    let silent = job(&temp, "0", 0, None)?;
    silent.execute(1, &|_, _| panic!("silent channel was sent"));
    assert_eq!(
        silent.status(),
        json!({"error":"Codex found no clear notes on this stem.","resumable":false})
    );
    let right = job(&temp, "1", 2, None)?;
    right.execute(1, &|samples, prompt| {
        assert_eq!(samples.len(), 44100);
        assert!(!prompt.contains("private-title"));
        assert!(prompt.contains("[42, 47, 52, 57, 61, 66]"));
        Ok((
            "[[10,42,6,0],[25,47,5,0],[210,44,6,2],[950,43,6,1]]".into(),
            "model".into(),
        ))
    });
    let status = right.status();
    assert_eq!(status["ready"], true);
    let groups = status["groups"].as_array().unwrap();
    assert_eq!(groups.len(), 3);
    assert_eq!(groups[0]["notes"][0]["end"], 0.21);
    assert_eq!(groups[2]["notes"][0]["end"], 1.);
    Ok(())
}

#[test]
fn invalid_notes_never_replace_local_results() -> Result<()> {
    let temp = setup(1)?;
    for invalid in [
        "not JSON",
        "[[999,40,6,0],[1,41,6,1]]",
        "[[1000,40,6,0]]",
        "[[1,40,6,0],[3,41,6,1]]",
        "[[1,41,6,0]]",
        "[[0,40,0,0]]",
        "[[5,40,6,false]]",
        "[[5,65,6,25]]",
        "[[-1,40,6,0]]",
    ] {
        let current = job(&temp, "both", 0, None)?;
        current.execute(1, &|_, _| Ok((invalid.into(), "model".into())));
        assert_eq!(
            current.status(),
            json!({"error":"Codex returned invalid notes for this section.","resumable":false})
        );
    }
    Ok(())
}

#[test]
fn reconcile_jitter_near_section_cut() -> Result<()> {
    let temp = setup(28)?;
    for delta in [10, -10] {
        let current = job(&temp, "both", 0, None)?;
        let calls = AtomicUsize::new(0);
        current.execute(1, &|_, _| {
            let answer = if calls.fetch_add(1, Ordering::Relaxed) == 0 {
                format!("[[100,40,6,0],[{},45,5,0]]", 14000 + delta)
            } else {
                format!("[[{},45,5,0],[780,46,5,1]]", 500 - delta)
            };
            Ok((answer, "model".into()))
        });
        let status = current.status();
        let notes: Vec<_> = status["groups"]
            .as_array()
            .unwrap()
            .iter()
            .flat_map(|g| g["notes"].as_array().unwrap())
            .collect();
        assert_eq!(
            notes
                .iter()
                .map(|n| n["pitch"].as_i64().unwrap())
                .collect::<Vec<_>>(),
            [40, 45, 46]
        );
        assert_eq!(notes[1]["end"], 14.28);
    }
    Ok(())
}

#[test]
fn stop_and_resume_require_matching_settings() -> Result<()> {
    let temp = setup(28)?;
    let original = job(&temp, "both", 0, None)?;
    original.execute(1, &|_, _| {
        original.stop();
        Ok(("[[200,40,6,0]]".into(), "model".into()))
    });
    assert_eq!(original.status(), json!({"stopped":true,"resumable":true}));
    for capo in [0, 1] {
        let current = job(&temp, "both", capo, Some(&original))?;
        let calls = AtomicUsize::new(0);
        current.execute(1, &|_, _| {
            calls.fetch_add(1, Ordering::Relaxed);
            Ok(("[]".into(), "model".into()))
        });
        if capo == 0 {
            assert_eq!(calls.load(Ordering::Relaxed), 1);
            assert_eq!(current.status()["groups"][0]["time"], 0.2);
        } else {
            assert_eq!(calls.load(Ordering::Relaxed), 2);
        }
    }
    Ok(())
}

#[test]
fn parallel_failure_preserves_in_flight_result() -> Result<()> {
    let temp = setup(28)?;
    let original = job(&temp, "both", 0, None)?;
    let barrier = Barrier::new(2);
    original.execute(2, &|samples, _| {
        barrier.wait();
        if samples[22050] > 0. {
            anyhow::bail!("Section failed");
        }
        Ok(("[[800,40,6,0]]".into(), "model".into()))
    });
    assert_eq!(
        original.status(),
        json!({"error":"Section failed","resumable":true})
    );
    let resumed = job(&temp, "both", 0, Some(&original))?;
    resumed.execute(2, &|samples, _| {
        assert!(samples[22050] > 0.);
        Ok(("[[500,40,6,0]]".into(), "model".into()))
    });
    let status = resumed.status();
    assert_eq!(status["groups"][0]["time"], 0.5);
    assert_eq!(status["groups"][1]["time"], 14.3);
    Ok(())
}

#[test]
fn defaults_to_six_workers_and_bounds_overrides() {
    assert_eq!(worker_count(None), 6);
    assert_eq!(worker_count(Some("")), 6);
    for n in 1..=12 {
        assert_eq!(worker_count(Some(&n.to_string())), n);
    }
    for invalid in ["0", "-1", "13", "invalid"] {
        assert_eq!(worker_count(Some(invalid)), 1);
    }
}

#[test]
fn six_workers_overlap_and_drain_seven_sections() -> Result<()> {
    let temp = setup(7 * 14)?;
    let current = job(&temp, "both", 0, None)?;
    let threads = Mutex::new(HashSet::new());
    let gate = Condvar::new();
    let calls = AtomicUsize::new(0);
    current.execute(worker_count(None), &|_, _| {
        calls.fetch_add(1, Ordering::Relaxed);
        let mut seen = threads.lock().unwrap();
        seen.insert(thread::current().id());
        gate.notify_all();
        let (seen, _) = gate
            .wait_timeout_while(seen, Duration::from_secs(5), |s| s.len() < 6)
            .unwrap();
        ensure!(seen.len() == 6, "Expected six simultaneous workers");
        Ok(("[[1000,40,6,0]]".into(), "model".into()))
    });
    let status = current.status();
    assert_eq!(status["ready"], true, "{status}");
    assert_eq!(threads.into_inner().unwrap().len(), 6);
    assert_eq!(calls.load(Ordering::Relaxed), 7);
    assert_eq!(status["groups"].as_array().unwrap().len(), 7);
    Ok(())
}

#[test]
fn invalid_notes_retry_after_later_sections_in_song_order() -> Result<()> {
    let temp = setup(42)?;
    let current = job(&temp, "both", 0, None)?;
    let calls = AtomicUsize::new(0);
    current.execute(1, &|clip, _| {
        let answer = match calls.fetch_add(1, Ordering::Relaxed) {
            0 => "[[500,42,6,0]]",
            1 => "[[1000,45,5,0]]",
            2 => "[[1000,50,4,0]]",
            3 => {
                assert!(clip[22050] > 0.);
                assert_eq!(current.status()["completed"], 2);
                "[[500,40,6,0]]"
            }
            _ => panic!("unexpected extra session"),
        };
        Ok((answer.into(), "model".into()))
    });
    assert_eq!(calls.load(Ordering::Relaxed), 4);
    let status = current.status();
    assert_eq!(status["ready"], true);
    assert_eq!(status["groups"][0]["time"], 0.5);
    assert_eq!(status["groups"][1]["time"], 14.5);
    assert_eq!(status["groups"][2]["time"], 28.5);
    Ok(())
}

#[test]
fn persistent_invalid_notes_leave_a_resumable_gap() -> Result<()> {
    let temp = setup(56)?;
    let original = job(&temp, "both", 0, None)?;
    let calls = AtomicUsize::new(0);
    original.execute(2, &|clip, _| {
        calls.fetch_add(1, Ordering::Relaxed);
        let answer = if clip[22050] > 0. {
            "bad"
        } else {
            "[[1000,40,6,0]]"
        };
        Ok((answer.into(), "model".into()))
    });
    let status = original.status();
    assert_eq!(calls.load(Ordering::Relaxed), 5);
    assert_eq!(status["ready"], true);
    assert_eq!(status["resumable"], true);
    assert_eq!(status["missing"], json!([1]));
    assert_eq!(status["groups"].as_array().unwrap().len(), 3);
    assert_eq!(status["groups"][0]["time"], 14.5);
    let resumed = job(&temp, "both", 0, Some(&original))?;
    resumed.execute(2, &|clip, _| {
        assert!(clip[22050] > 0.);
        Ok(("[[500,40,6,0]]".into(), "model".into()))
    });
    assert_eq!(resumed.status()["groups"].as_array().unwrap().len(), 4);
    assert!(resumed.status().get("missing").is_none());
    Ok(())
}

#[test]
fn stop_during_invalid_reply_prevents_new_sessions() -> Result<()> {
    let temp = setup(42)?;
    let current = job(&temp, "both", 0, None)?;
    let calls = AtomicUsize::new(0);
    current.execute(1, &|_, _| match calls.fetch_add(1, Ordering::Relaxed) {
        0 => Ok(("[[500,40,6,0]]".into(), "model".into())),
        1 => {
            current.stop();
            Ok(("invalid".into(), "model".into()))
        }
        _ => panic!("started another section after stop"),
    });
    assert_eq!(current.status(), json!({"stopped":true,"resumable":true}));
    Ok(())
}

#[tokio::test]
async fn wrong_model_or_effort_stops_before_audio() {
    for (model, effort) in [("other", "low"), ("gpt-6.3-astra", "high")] {
        let replies = format!(
            "{}\n{}",
            json!({"id":1,"result":{}}),
            json!({"id":2,"result":{"model":model,"reasoningEffort":effort,"thread":{"id":"session"}}})
        );
        let mut sent = vec![];
        let result = session::exchange(
            replies.as_bytes(),
            &mut sent,
            Path::new("temporary"),
            &[0.2; 441],
            "transcribe",
            "",
        )
        .await;
        assert!(result.is_err());
        let sent = std::str::from_utf8(&sent).unwrap();
        assert!(sent.contains("thread/start"));
        assert!(!sent.contains("turn/start"));
    }
}

async fn protocol(tool: &str, calls: usize, effort: &str) -> Result<Vec<Value>> {
    let mut messages = vec![
        json!({"id":1,"result":{}}),
        json!({"id":2,"result":{"model":"gpt-6.3-astra","reasoningEffort":"low","thread":{"id":"session"}}}),
    ];
    for i in 0..calls {
        messages.push(json!({"id":4+i,"method":"item/tool/call","params":{"tool":tool,"arguments":{"centers_ms":[300]}}}));
    }
    messages.push(
        json!({"method":"item/completed","params":{"item":{"type":"agentMessage","text":"[]"}}}),
    );
    messages.push(json!({"method":"turn/completed","params":{"turn":{"status":"completed"}}}));
    let lines = messages
        .into_iter()
        .map(|v| v.to_string())
        .collect::<Vec<_>>()
        .join("\n");
    let mut input = vec![];
    let answer = session::exchange(
        lines.as_bytes(),
        &mut input,
        Path::new("temporary"),
        &vec![0.2; 44100],
        "transcribe",
        effort,
    )
    .await?;
    assert_eq!(answer, ("[]".into(), "gpt-6.3-astra".into()));
    Ok(std::str::from_utf8(&input)?
        .lines()
        .map(serde_json::from_str)
        .collect::<serde_json::Result<_>>()?)
}

#[tokio::test]
async fn isolated_session_with_bounded_tools() -> Result<()> {
    let messages = protocol("spectrum", 1, "").await?;
    let params = &messages[2]["params"];
    assert_eq!(params["model"], "gpt-6.3-astra");
    assert_eq!(params["config"]["model_reasoning_effort"], "low");
    assert_eq!(params["ephemeral"], true);
    assert_eq!(params["isolatedDynamicTools"], true);
    assert_eq!(params["environments"], json!([]));
    assert_eq!(params["sandbox"], "read-only");
    assert_eq!(
        params["dynamicTools"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v["name"].as_str().unwrap())
            .collect::<Vec<_>>(),
        ["energy_changes", "spectrum", "partials"]
    );
    let url = messages[3]["params"]["input"][1]["url"].as_str().unwrap();
    let clip = BASE64_STANDARD.decode(url.strip_prefix("data:audio/wav;base64,").unwrap())?;
    assert_eq!(clip.len(), 32044);
    let spec = hound::WavReader::new(clip.as_slice())?.spec();
    assert_eq!((spec.channels, spec.sample_rate), (1, 16000));
    assert_eq!(messages[4]["result"]["success"], true);
    assert!(protocol("shell", 1, "low").await.is_err());
    assert!(protocol("spectrum", 25, "low").await.is_err());
    assert!(protocol("spectrum", 1, "high").await.is_err());
    Ok(())
}
