use anyhow::{Context, Result, bail, ensure};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    fs::File,
    io::{BufReader, Read, Seek},
    path::Path,
};
use zip::ZipArchive;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Half,
    Float,
    Long,
}

struct Weight<'a> {
    name: &'a str,
    storage: &'a str,
    kind: Kind,
    shape: Vec<i64>,
    bytes: usize,
}

// Read the fixed protocol-2 tensor dictionary used by Mega and CREPE. Only
// string references can be recalled. No globals in a checkpoint are executed.
#[derive(Default)]
struct Index<'a> {
    data: &'a [u8],
    strings: HashMap<u32, &'a str>,
}

impl<'a> Index<'a> {
    fn take(&mut self, n: usize) -> Result<&'a [u8]> {
        self.data
            .split_off(..n)
            .context("Truncated tensor dictionary")
    }

    fn byte(&mut self) -> Result<u8> {
        Ok(self.take(1)?[0])
    }

    fn number(&mut self, op: u8) -> Result<u32> {
        Ok(match op {
            b'K' | b'q' | b'h' => self.byte()? as u32,
            b'M' => u16::from_le_bytes(self.take(2)?.try_into()?) as u32,
            b'J' | b'r' | b'j' => u32::from_le_bytes(self.take(4)?.try_into()?),
            _ => bail!("Unexpected tensor index opcode {op:02x}"),
        })
    }

    fn expect(&mut self, b: u8) -> Result<()> {
        ensure!(self.byte()? == b, "Unexpected tensor dictionary layout");
        Ok(())
    }

    fn memo(&mut self) -> Result<u32> {
        let op = self.byte()?;
        ensure!(matches!(op, b'q' | b'r'), "Expected memo");
        self.number(op)
    }

    fn text(&mut self) -> Result<&'a str> {
        let op = self.byte()?;
        let len = match op {
            b'h' | b'j' => {
                let key = self.number(op)?;
                return self
                    .strings
                    .get(&key)
                    .copied()
                    .context("Unknown tensor reference");
            }
            b'X' => self.number(b'J')? as usize,
            b'c' => {
                self.data
                    .iter()
                    .enumerate()
                    .filter(|(_, c)| **c == b'\n')
                    .nth(1)
                    .context("Invalid tensor type")?
                    .0
                    + 1
            }
            _ => bail!("Expected tensor name, got {op:02x}"),
        };
        let value = std::str::from_utf8(self.take(len)?)?;
        let key = self.memo()?;
        self.strings.insert(key, value);
        Ok(value)
    }

    fn dimensions(&mut self) -> Result<Vec<i64>> {
        let mut dims = Vec::new();
        let variable = self.data.first() == Some(&b'(');
        if variable {
            self.byte()?;
        }
        loop {
            let op = self.byte()?;
            match op {
                b't' if variable => break,
                b')' if dims.is_empty() => return Ok(dims),
                0x85..=0x87 if dims.len() == (op - 0x84) as usize => break,
                _ => dims.push(self.number(op)? as i64),
            }
        }
        self.memo()?;
        Ok(dims)
    }

    fn ordered_dict(&mut self) -> Result<()> {
        ensure!(
            self.text()? == "collections\nOrderedDict\n",
            "Expected ordered dictionary"
        );
        self.expect(b')')?;
        self.expect(b'R')?;
        self.memo()?;
        Ok(())
    }

    fn weight(&mut self) -> Result<Weight<'a>> {
        let name = self.text()?;
        ensure!(
            self.text()? == "torch._utils\n_rebuild_tensor_v2\n",
            "Expected tensor"
        );
        self.expect(b'(')?;
        self.expect(b'(')?;
        ensure!(self.text()? == "storage", "Expected tensor storage");
        let (kind, width) = match self.text()? {
            "torch\nHalfStorage\n" => (Kind::Half, 2),
            "torch\nFloatStorage\n" => (Kind::Float, 4),
            "torch\nLongStorage\n" => (Kind::Long, 8),
            _ => bail!("Unsupported tensor type"),
        };
        let storage = self.text()?;
        self.text()?;
        let op = self.byte()?;
        let size = self.number(op)? as i64;
        self.expect(b't')?;
        self.memo()?;
        self.expect(b'Q')?;
        self.expect(b'K')?;
        self.expect(0)?;
        let shape = self.dimensions()?;
        let strides = self.dimensions()?;
        ensure!(shape.len() == strides.len(), "Invalid tensor strides");
        let mut n: i64 = 1;
        for (&dim, stride) in shape.iter().zip(strides).rev() {
            ensure!(stride == n || dim == 1, "Noncontiguous tensor");
            n = n.checked_mul(dim).context("Oversized tensor")?;
        }
        ensure!(n == size, "Unexpected tensor size");
        self.expect(0x89)?;
        self.ordered_dict()?;
        self.expect(b't')?;
        self.memo()?;
        self.expect(b'R')?;
        self.memo()?;
        Ok(Weight {
            name,
            storage,
            kind,
            shape,
            bytes: n as usize * width,
        })
    }
}

pub(super) fn verify(path: &Path, digest: &[u8; 32]) -> Result<File> {
    let mut file = File::open(path).with_context(|| format!("Opening {}", path.display()))?;
    let mut hash = Sha256::new();
    let mut buf = vec![0; 1024 * 1024];
    loop {
        let n = file.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hash.update(&buf[..n]);
    }
    ensure!(
        &hash.finalize()[..] == digest,
        "Invalid checkpoint {}",
        path.display()
    );
    file.rewind()?;
    Ok(file)
}

pub fn read(
    path: &Path,
    digest: &[u8; 32],
    mut load: impl FnMut(&str, &[i64], Kind, &[u8]) -> Result<()>,
) -> Result<()> {
    let file = verify(path, digest)?;
    let mut buf = Vec::new();
    let mut zip = ZipArchive::new(BufReader::new(file))?;
    let prefix = zip
        .file_names()
        .flatten()
        .find_map(|s| s.strip_suffix("/data.pkl").map(str::to_owned))
        .context("Missing weight index")?;
    let mut data = Vec::new();
    zip.by_name(&format!("{prefix}/data.pkl"))?
        .read_to_end(&mut data)?;
    let mut index = Index {
        data: &data,
        ..Default::default()
    };
    ensure!(index.take(2)? == [0x80, 2], "Expected protocol 2");
    index.ordered_dict()?;
    while index.data.first() == Some(&b'(') {
        index.byte()?;
        while index.data.first() != Some(&b'u') {
            let w = index.weight()?;
            let mut entry = zip.by_name(&format!("{prefix}/data/{}", w.storage))?;
            ensure!(
                entry.size() == w.bytes as u64,
                "Wrong weight size for {}",
                w.name
            );
            if buf.len() < w.bytes {
                buf.resize(w.bytes, 0);
            }
            entry.read_exact(&mut buf[..w.bytes])?;
            load(w.name, &w.shape, w.kind, &buf[..w.bytes])?;
        }
        index.byte()?;
    }
    ensure!(
        matches!(index.byte()?, b'}' | b'.'),
        "Unexpected weight metadata"
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn refuses_corrupted_weights_before_loading_tensors() -> Result<()> {
        let file = tempfile::NamedTempFile::new()?;
        std::fs::write(file.path(), b"corrupted checkpoint")?;
        let result = read(file.path(), &[0; 32], |_, _, _, _| {
            panic!("unverified weights")
        });
        assert!(
            result
                .unwrap_err()
                .to_string()
                .contains("Invalid checkpoint")
        );
        Ok(())
    }

    #[test]
    fn refuses_unknown_globals_and_truncated_indices() {
        for data in [
            b"cunknown\nglobal\nq\x00)Rq\x01".as_slice(),
            b"X\xff\xff\xff\xff",
        ] {
            let mut index = Index {
                data,
                ..Default::default()
            };
            assert!(index.ordered_dict().is_err());
        }
    }
}
