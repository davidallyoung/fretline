use anyhow::{Result, ensure};
use hound::{SampleFormat, WavReader, WavSpec, WavWriter};
use std::{
    fs::File,
    io::{BufWriter, Write},
    path::Path,
};

pub fn read(path: &Path) -> Result<Vec<[f32; 2]>> {
    let mut wav = WavReader::open(path)?;
    let spec = wav.spec();
    ensure!(
        spec.sample_rate == 44100 && matches!(spec.channels, 1 | 2),
        "Expected mono or stereo 44.1 kHz WAV"
    );
    let mut out = Vec::with_capacity(wav.duration() as usize);
    let mut push = |samples: &mut dyn Iterator<Item = hound::Result<f32>>| -> Result<()> {
        while let Some(left) = samples.next() {
            let left = left?;
            let right = if spec.channels == 1 {
                left
            } else {
                samples
                    .next()
                    .ok_or_else(|| anyhow::anyhow!("Partial WAV frame"))??
            };
            ensure!(left.is_finite() && right.is_finite(), "Nonfinite audio");
            out.push([left, right]);
        }
        Ok(())
    };
    match spec.sample_format {
        SampleFormat::Float => push(&mut wav.samples::<f32>())?,
        SampleFormat::Int => {
            let scale = 2_f32.powi(1 - spec.bits_per_sample as i32);
            push(&mut wav.samples::<i32>().map(|v| v.map(|n| n as f32 * scale)))?;
        }
    }
    Ok(out)
}

#[cfg(test)]
pub fn write_float(path: &Path, samples: &[[f32; 2]]) -> Result<()> {
    write_float_samples(path, samples.as_flattened(), 2)
}

pub fn write_part(path: &Path, samples: &[f32]) -> Result<()> {
    write_float_samples(path, samples, 1)
}

fn write_float_samples(path: &Path, samples: &[f32], channels: u16) -> Result<()> {
    let mut writer = WavWriter::create(
        path,
        WavSpec {
            channels,
            sample_rate: 44100,
            bits_per_sample: 32,
            sample_format: SampleFormat::Float,
        },
    )?;
    for &s in samples {
        writer.write_sample(s)?;
    }
    writer.finalize()?;
    Ok(())
}

pub fn write_position(path: &Path, mono: &mut [f32]) -> Result<()> {
    let mut writer = WavWriter::create(
        path,
        WavSpec {
            channels: 2,
            sample_rate: 44100,
            bits_per_sample: 16,
            sample_format: SampleFormat::Int,
        },
    )?;
    for sample in mono {
        let pcm = (*sample * 32768.).floor() as i16;
        writer.write_sample(pcm)?;
        writer.write_sample(pcm)?;
        *sample = pcm as f32 / 32768.;
    }
    writer.finalize()?;
    Ok(())
}

#[cfg(test)]
pub use write24 as write;

pub fn write24(path: &Path, samples: &[[f32; 2]]) -> Result<()> {
    let size = u32::try_from(samples.len() * 6)?;
    let mut wav = BufWriter::new(File::create(path)?);
    wav.write_all(b"RIFF")?;
    wav.write_all(&(size + 36).to_le_bytes())?;
    wav.write_all(b"WAVEfmt \x10\0\0\0\x01\0\x02\0")?;
    wav.write_all(&44100u32.to_le_bytes())?;
    wav.write_all(&(44100u32 * 6).to_le_bytes())?;
    wav.write_all(b"\x06\0\x18\0data")?;
    wav.write_all(&size.to_le_bytes())?;
    for &s in samples.as_flattened() {
        let pcm = (s * 2147483648.).round_ties_even() as i32;
        wav.write_all(&pcm.to_le_bytes()[1..])?;
    }
    wav.flush()?;
    Ok(())
}

pub fn mono(path: &Path, channel: &str) -> Result<Vec<f32>> {
    Ok(read(path)?
        .into_iter()
        .map(|[l, r]| match channel {
            "0" => l,
            "1" => r,
            _ => (l + r) * 0.5,
        })
        .collect())
}

#[test]
fn stereo_roundtrip() -> Result<()> {
    let folder = tempfile::tempdir()?;
    let file = folder.path().join("sample.wav");
    let samples = [[-1., 0.5], [-0.25, 0.]];
    for writer in [write24, write_float] {
        writer(&file, &samples)?;
        assert_eq!(read(&file)?, samples);
        assert_eq!(mono(&file, "both")?, [-0.25, -0.125]);
    }
    Ok(())
}
