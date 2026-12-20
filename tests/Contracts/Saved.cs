using System.IO.Compression;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json.Nodes;

internal static class Saved
{
    private static Stream Fixture(string name) =>
        typeof(Saved).Assembly.GetManifestResourceStream(name) ?? throw new FileNotFoundException(name);

    private static byte[] Silence()
    {
        const int rate = 44100, bytes = rate * 2 * 2 * 2;
        using var output = new MemoryStream();
        using var wav = new BinaryWriter(output);
        wav.Write("RIFF"u8);
        wav.Write(bytes + 36);
        wav.Write("WAVEfmt "u8);
        wav.Write(16);
        wav.Write((short)1);
        wav.Write((short)2);
        wav.Write(rate);
        wav.Write(rate * 4);
        wav.Write((short)4);
        wav.Write((short)16);
        wav.Write("data"u8);
        wav.Write(bytes);
        wav.Write(new byte[bytes]);
        return output.ToArray();
    }

    internal static void Seed(string session)
    {
        string current = Path.Combine(session, "current");
        if (Directory.Exists(current)) throw new InvalidOperationException("Use a fresh temporary session.");
        string stems = Directory.CreateDirectory(Path.Combine(current, "mega")).FullName;
        static void Extract(string name, string path)
        {
            using var data = new BrotliStream(Fixture(name + ".wav.br"), CompressionMode.Decompress);
            using var file = File.Open(path, FileMode.CreateNew);
            data.CopyTo(file);
        }
        Extract("repicks", Path.Combine(current, "mix.wav"));
        Extract("repicks-guitar", Path.Combine(stems, "electric-guitar.wav"));
        File.WriteAllBytes(Path.Combine(stems, "acoustic-guitar.wav"), Silence());
    }

    private static void Compare(JsonNode? actual, JsonNode? expected, string path)
    {
        if (JsonNode.DeepEquals(actual, expected)) return;
        if (actual is JsonObject obj && expected is JsonObject reference &&
            obj.Count == reference.Count && reference.All(p => obj.ContainsKey(p.Key)))
        {
            foreach (var (key, value) in reference) Compare(obj[key], value, path + "." + key);
            return;
        }
        if (actual is JsonArray list && expected is JsonArray items && list.Count == items.Count)
        {
            for (int i = 0; i < items.Count; i++) Compare(list[i], items[i], $"{path}[{i}]");
            return;
        }
        if (actual is JsonValue a && expected is JsonValue b && a.TryGetValue<double>(out double x) &&
            b.TryGetValue<double>(out double y) && Math.Abs(x - y) < 1e-10) return;
        throw new InvalidDataException($"Restored session differs at {path}.");
    }

    internal static async Task Check(HttpClient client, string session)
    {
        using var fixture = Fixture("saved.json");
        var original = (await JsonNode.ParseAsync(fixture))!;
        async Task<JsonNode> Get(string path) => await client.GetFromJsonAsync<JsonNode>(path)
            ?? throw new InvalidDataException($"Empty response at {path}.");

        async Task<JsonNode> Start(string path, object body)
        {
            using var reply = await client.PostAsJsonAsync(path, body);
            if (reply.StatusCode != HttpStatusCode.Accepted)
                throw new InvalidDataException($"Expected 202 at {path}, got {await reply.Content.ReadAsStringAsync()}.");
            return (await reply.Content.ReadFromJsonAsync<JsonNode>())!;
        }

        async Task<JsonNode> Wait(string path)
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(2));
            while (true)
            {
                var status = await Get(path);
                if (status["ready"]?.GetValue<bool>() == true || status["error"] != null) return status;
                if (status["stage"] == null) throw new InvalidDataException($"Missing stage at {path}.");
                await Task.Delay(50, timeout.Token);
            }
        }

        string current = Path.Combine(session, "current");
        foreach (string stem in new[] { "mix", "mega/electric-guitar" })
        {
            byte[] actual = await client.GetByteArrayAsync("/audio/current/" + stem);
            if (!actual.AsSpan().SequenceEqual(File.ReadAllBytes(Path.Combine(current, stem + ".wav"))))
                throw new InvalidDataException($"Expected the generated {stem} fixture.");
        }

        var resume = await Get("/resume");
        if ((string?)resume["device"] is not ("CPU" or "CUDA")) throw new InvalidDataException("Unknown device.");
        original["resume"]!["device"] = (string?)resume["device"];
        Compare(resume, original["resume"], "resume");
        Compare(await Wait("/status/current"), original["initial"], "initial");
        foreach (string detector in new[] { "chords", "melody" })
        {
            await Start("/run/current", new { mode = "tab", part = "electric-guitar", detector });
            var result = await Wait("/status/current");
            Compare(result["tab"], original[detector], detector);
            var tab = result["tab"]!;
            var notes = tab["groups"]!.AsArray().SelectMany(g => g!["notes"]!.AsArray()).ToArray();
            foreach (var note in notes)
            {
                int tuning = (int)tab["settings"]![0]![6 - (int)note!["string"]!]!;
                if (tuning + (int)tab["settings"]![1]! + (int)note["fret"]! != (int)note["pitch"]!)
                    throw new InvalidDataException("Fret does not match its sounding pitch.");
            }
            // Repicks has four bars, each with four sixteenths and two longer notes.
            int hits = 0;
            int[] roots = [52, 55, 59, 52];
            for (int bar = 0; bar < roots.Length; bar++)
                foreach (double beat in new[] { 0, .125, .25, .375, .5, 1.5 })
                {
                    double start = .25 + 2 * bar + beat;
                    int pitch = roots[bar] + (beat == .5 ? 7 : 0);
                    if (notes.Any(n => (int)n!["pitch"]! == pitch && Math.Abs((double)n["start"]! - start) <= .05)) hits++;
                }
            Console.WriteLine($"Repicks {detector}: {hits}/24 pitches within 50 ms.");
            if (hits < 12) throw new InvalidDataException("Missed too many repicks.");
        }

        // Codex short-circuits silent sections locally. Verify the complete WAV before requesting a job.
        byte[] silence = await client.GetByteArrayAsync("/audio/current/mega/acoustic-guitar");
        if (!silence.AsSpan().SequenceEqual(Silence())) throw new InvalidDataException("Expected the silent test stem.");
        var job = await Start("/codex/current", new { part = "acoustic-guitar", channel = "both", sendStem = true });
        string route = "/codex/current/" + (string)job["job"]!;
        Compare(await Wait(route), original["silent"], "silent");
        using var stopped = await client.DeleteAsync(route);
        stopped.EnsureSuccessStatusCode();
        Compare(await stopped.Content.ReadFromJsonAsync<JsonNode>(), original["silent"], "stopped");
        using var release = await client.DeleteAsync("/track/current");
        release.EnsureSuccessStatusCode();
        Compare(await Get("/resume"), resume, "resume");
        Compare((await Wait("/status/current"))["tab"], original["melody"], "retained tab");
    }
}
