using System.Net.Http.Json;
using System.Text.Json;

internal static class ReferenceHost
{
    private static JsonElement? originalTab, capoTab;
    internal static void CompareTab(System.Text.Json.Nodes.JsonNode first, System.Text.Json.Nodes.JsonNode second)
    {
        var plain = JsonSerializer.SerializeToElement(first);
        var capo = JsonSerializer.SerializeToElement(second);
        originalTab ??= plain;
        capoTab ??= capo;
        if (!JsonElement.DeepEquals(plain, originalTab.Value) || !JsonElement.DeepEquals(capo, capoTab.Value))
            throw new InvalidDataException("Balanced tab or capo tab differs between runs.");
    }

    // Runs exclusively in the separate historical checkout when benchmarking Python.
    internal const string Command = """
        import os, sys, logging, threading
        from pathlib import Path
        from fretline import paths
        paths.SESSION_DIR = Path(os.environ["FRETLINE_SESSION"])
        paths.MODELS_DIR = Path(os.environ["FRETLINE_MODELS"])
        from fretline.web import app
        logging.getLogger("werkzeug").setLevel(logging.WARNING)
        with app.own_session(paths.SESSION_DIR), app.StudioServer("127.0.0.1", 0, app.app) as server:
            app.prepare()
            print("http://127.0.0.1:" + str(server.server_port), flush=True)
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            sys.stdin.readline()
            server.shutdown()
            thread.join()
            app.worker.shutdown()
            for track in app.tracks.values():
                if track.folder:
                    track.folder.cleanup()
        """;

    private static readonly Dictionary<string,byte[]> audio = new();
    private static double? ComparePcm(string name, byte[] wav)
    {
        const int frames = 16 * 44100;
        if (wav.Length != 44 + frames * 6 || !wav.AsSpan(36,4).SequenceEqual("data"u8))
            throw new InvalidDataException("Expected stereo PCM24 for " + name);
        audio.TryAdd(name, wav);
        var original = audio[name];
        if (wav.AsSpan().SequenceEqual(original)) return null;

        static int Sample(byte[] bytes, int offset) =>
            (bytes[offset] << 8 | bytes[offset+1] << 16 | bytes[offset+2] << 24) >> 8;
        double signal = 0, difference = 0;
        for (int offset = 44; offset < wav.Length; offset += 3)
        {
            double reference = Sample(original, offset);
            double delta = Sample(wav, offset) - reference;
            signal += reference * reference;
            difference += delta * delta;
        }
        if (difference == 0) return null;
        double ratio = 10 * Math.Log10(signal / difference);
        if (ratio < 80) throw new InvalidDataException($"Changed {name} samples ({ratio:F1} dB).");
        return ratio;
    }

    internal static async Task Validate(HttpClient client,string session,JsonElement reference,Dictionary<string,object> metrics)
    {
        var status = await client.GetFromJsonAsync<JsonElement>("/status/demo");
        var expected = reference.GetProperty("initial");
        if (!JsonElement.DeepEquals(status.GetProperty("tab"),expected.GetProperty("tab")))
            throw new InvalidDataException("Demo tab differs from Python.");
        var stems = status.GetProperty("versions").GetProperty("mega");
        var original = expected.GetProperty("versions").GetProperty("mega");
        if (stems.EnumerateObject().Count()!=original.EnumerateObject().Count())
            throw new InvalidDataException("Wrong number of stems.");
        double max = 0;
        var ratios = new List<double>();
        foreach(var stem in original.EnumerateObject())
        {
            var data = await client.GetByteArrayAsync("/audio/demo/mega/" + stem.Name);
            if (ComparePcm(stem.Name, data) is double db) ratios.Add(db);
            var observed = stems.GetProperty(stem.Name);
            foreach(var field in stem.Value.EnumerateObject().Where(p=>p.Name!="wave"))
                if (!JsonElement.DeepEquals(field.Value,observed.GetProperty(field.Name)))
                    throw new InvalidDataException("Stem metadata changed for "+stem.Name);
            var a=observed.GetProperty("wave");
            var b=stem.Value.GetProperty("wave");
            if(a.GetArrayLength()!=b.GetArrayLength()) throw new InvalidDataException("Waveform length changed.");
            foreach(var (x,y) in a.EnumerateArray().Zip(b.EnumerateArray()))
                max=Math.Max(max,Math.Abs(x.GetDouble()-y.GetDouble()));
        }
        if (max > .001001) throw new InvalidDataException("Stem waveform differs by more than one display step.");
        metrics["max_wave_delta"] = max;
        metrics["exact_stems"] = stems.EnumerateObject().Count() - ratios.Count;
        if (ratios.Count > 0)
        {
            metrics["min_signal_delta_db"] = ratios.Min();
            metrics["max_signal_delta_db"] = ratios.Max();
        }
        var wav=await client.GetByteArrayAsync("/audio/demo/mega/keys");
        if(!wav.AsSpan().SequenceEqual(File.ReadAllBytes(Path.Combine(session,"demo","mega","keys.wav"))))
            throw new InvalidDataException("Downloaded Keys differs from disk.");
    }
}
