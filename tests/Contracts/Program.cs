using System.Diagnostics;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text.Json;

var directory = Directory.CreateTempSubdirectory("Fretline-");
var session = directory.FullName;
using var reference = JsonDocument.Parse(typeof(Program).Assembly.GetManifestResourceStream("baseline.json")!);
var expected = reference.RootElement;
var host = args.Length == 2 && args[0] == "--host" ? args[1] : "target/release/fretline.exe";
bool dll = host.EndsWith(".dll", StringComparison.OrdinalIgnoreCase);
var launch = new ProcessStartInfo(dll ? "dotnet" : Path.GetFullPath(host))
{
    UseShellExecute = false, RedirectStandardInput = true, RedirectStandardOutput = true,
    Environment = { ["FRETLINE_PORT"] = "0", ["FRETLINE_SESSION"] = session, ["FRETLINE_ASPIRE"] = "0" }
};
if (dll) launch.ArgumentList.Add(host);
launch.ArgumentList.Add("--parent");
Saved.Seed(session);
using var process = Process.Start(launch)!;
using var client = new HttpClient();
try
{
    var url = await process.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromMinutes(2));
    Require(url?.StartsWith("http://127.0.0.1:") == true, "Private studio failed to start");
    client.BaseAddress = new Uri(url!);
    var initial = await Wait("demo");
    Match("completed wait", await Api("/status/demo?wait=1"), initial);
    Match("demo tab", initial.GetProperty("tab"), expected.GetProperty("initial").GetProperty("tab"));
    var demo = await Api("/demo");
    Match("demo mix", demo.GetProperty("mix"), expected.GetProperty("demo").GetProperty("mix"));
    Require((await Api("/ready")).GetProperty("ready").GetBoolean(), "Not ready");
    await Api("/load", 403, HttpMethod.Post);
    await Api("/track/demo", 403, HttpMethod.Delete);
    client.DefaultRequestHeaders.Host = "example.invalid";
    await Api("/demo", 403);
    client.DefaultRequestHeaders.Host = null;
    client.DefaultRequestHeaders.Add("X-Fretline", "local");
    await Post("/playback-error", new { }, 200);
    await Post("/ui-timing", new { action = "unknown", ms = 5, ok = true });
    await Post("/ui-timing", new { action = new string('a', 256) });
    Check("playlist", await Post("/load", new { url = "https://youtube.com/playlist?list=example" }));
    Check("missing", await Api("/load", 400, HttpMethod.Post, new ByteArrayContent([])));
    Check("malformed", await Upload("invalid wave"u8.ToArray(), 400));
    Check("consent", await Post("/codex/demo", new { part = "keys" }));
    Check("codex", await Post("/codex/demo", new { part = "keys", sendStem = true }));
    Check("job", await Api("/codex/demo/absent", 404));
    Check("job", await Api("/codex/demo/absent", 404, HttpMethod.Delete));
    using var absent = await client.GetAsync("/audio/demo/mega/absent");
    Require((int)absent.StatusCode == 404, "Unknown stem");
    var mix = await Download("/audio/demo/mix");
    Digest("mixDigest", mix);
    var keys = await Download("/audio/demo/mega/keys");
    Require(keys.Length == 44 + 16 * 44100 * 6, "Expected 16 seconds of stereo PCM24");
    await Saved.Check(client, session);
    var loaded = await Upload(mix);
    string id = loaded.GetProperty("id").GetString()!;
    Require(Guid.TryParseExact(id, "N", out _), "Invalid upload ID");
    Require(loaded.GetProperty("title").ValueKind == JsonValueKind.Null, "Unexpected file title");
    Match("uploaded mix", loaded.GetProperty("mix"), expected.GetProperty("loaded").GetProperty("mix"));
    Digest("uploadDigest", await Download($"/audio/{id}/mix"));
    string run = "/run/" + id;
    var standard = new { mode = "tab", part = "keys" };
    var split = new { mode = "split" };
    Check("unsplit", await Post(run, standard));
    await Post(run, split, 202);
    Check("busy", await Post(run, split, 409));
    var progress = await Api("/status/" + id + "?wait=1").WaitAsync(TimeSpan.FromSeconds(5));
    Require(progress.TryGetProperty("ready", out _) ||
        progress.GetProperty("progress").GetDouble() is >= 0 and <= 100, "Waiting status lost split progress");
    var stems = (await Wait(id, true)).GetProperty("versions").GetProperty("mega");
    var baseline = expected.GetProperty("split").GetProperty("versions").GetProperty("mega");
    Require(stems.EnumerateObject().Count() == baseline.EnumerateObject().Count(), "Stem count");
    double maxError = 0;
    foreach (var property in baseline.EnumerateObject())
    {
        var (name, part) = (property.Name, property.Value);
        var observed = stems.GetProperty(name);
        foreach (var field in part.EnumerateObject().Where(p => p.Name != "wave"))
            Match(name + " " + field.Name, observed.GetProperty(field.Name), field.Value);
        var wave = observed.GetProperty("wave");
        var original = part.GetProperty("wave");
        Require(wave.GetArrayLength() == original.GetArrayLength(), name);
        foreach (var (a, b) in wave.EnumerateArray().Zip(original.EnumerateArray()))
            maxError = Math.Max(maxError, Math.Abs(a.GetDouble() - b.GetDouble()));
    }
    Console.WriteLine($"Maximum waveform difference {maxError:F6}");
    Require(maxError <= .001001, "Stem waveform changed by more than one display step");
    Check("duplicate", await Post(run, split, 409));
    object[] invalid = [
        new { model = "other" }, new { detector = "other" }, new { threshold = .4 },
        new { tuning = new int[5] }, new { tuning = new object[] {40,40,40,40,40,true} },
        new { capo = true }, new { capo = 13 }, new { part = "absent" }, new { positions = new { } },
        new { positions = new int[][] { [0] } }, new { positions = new int[][] { [1,0],[1,1] } },
        new { positions = new int[][] { [0,22] } }
    ];
    for (int i = 0; i < invalid.Length; i++)
    {
        var request = JsonSerializer.SerializeToNode(standard)!.AsObject();
        foreach (var option in JsonSerializer.SerializeToElement(invalid[i]).EnumerateObject())
            request[option.Name] = System.Text.Json.Nodes.JsonNode.Parse(option.Value.GetRawText());
        Match($"invalid option {i}", await Post(run, request), expected.GetProperty("rejected")[i]);
    }
    await Post(run, Array.Empty<int>());
    await Post(run, new { mode = "tab", part = "keys", channel = "left" });
    foreach (var name in new[] { "default", "retuned", "high", "melody" })
    {
        var settings = expected.GetProperty(name).GetProperty("settings");
        await Post(run, new { mode = "tab", tuning = settings[0], capo = settings[1], channel = settings[2],
            part = settings[3], threshold = settings[4], detector = settings[6], positions = settings[7] }, 202);
        var completed = await Wait(id, true);
        Check(name, completed.GetProperty("tab"));
        Match("wait and poll", await Api("/status/" + id), completed);
    }
    foreach (string key in new[] { id, id, "demo" }) await Api("/track/" + key, 200, HttpMethod.Delete);
    Check("expired", await Api("/status/" + id, 404));
    Check("expired", await Api("/audio/" + id + "/mix", 404));
    string pending = (await Upload(mix)).GetProperty("id").GetString()!;
    await Post("/run/" + pending, split, 202);
    var waiting = Api("/status/" + pending + "?wait=1", 404);
    await Api("/track/" + pending, 200, HttpMethod.Delete);
    Check("expired", await waiting.WaitAsync(TimeSpan.FromSeconds(5)));
    await Api("/status/" + pending, 404);
    Require((await Api("/busy")).GetProperty("busy").GetBoolean(), "Released split must drain");
    var timeout = Stopwatch.StartNew();
    while ((await Api("/busy")).GetProperty("busy").GetBoolean() || Directory.Exists(Path.Combine(session, pending)))
    {
        Require(timeout.Elapsed.TotalMinutes < 5, "Cleanup timeout");
        await Task.Delay(100);
    }
    Console.WriteLine("Studio contracts passed including ranges, split, tabs, validation and deferred cleanup.");
}
finally
{
    process.StandardInput.Close();
    if (!process.WaitForExit(120000)) { process.Kill(true); await process.WaitForExitAsync(); }
    directory.Delete(true);
}
Require(process.ExitCode == 0, "Studio did not exit cleanly");

static void Require(bool ok, string name)
{
    if (!ok) throw new InvalidDataException(name);
}

void Check(string name, JsonElement actual) => Match(name, actual, expected.GetProperty(name));
void Digest(string name, byte[] data) => Require(Convert.ToHexStringLower(SHA256.HashData(data)) ==
    expected.GetProperty(name).GetString(), name);
static void Match(string name, JsonElement actual, JsonElement baseline) =>
    Require(JsonElement.DeepEquals(actual, baseline), $"Changed response for {name}");

async Task<JsonElement> Api(string path, int code = 200, HttpMethod? method = null, HttpContent? content = null)
{
    using var request = new HttpRequestMessage(method ?? HttpMethod.Get, path) { Content = content };
    using var response = await client.SendAsync(request);
    Require((int)response.StatusCode == code, $"{path} expected {code}, received {response.StatusCode}");
    var data = await response.Content.ReadFromJsonAsync<JsonElement>();
    if (code >= 400) Require(!string.IsNullOrEmpty(data.GetProperty("error").GetString()), "Missing error");
    return data;
}

Task<JsonElement> Post(string path, object body, int code = 400) =>
    Api(path, code, HttpMethod.Post, JsonContent.Create(body));
Task<JsonElement> Upload(byte[] wav, int code = 200) =>
    Api("/load", code, HttpMethod.Post, new MultipartFormDataContent { { new ByteArrayContent(wav), "file", "mix.wav" } });

async Task<JsonElement> Wait(string key, bool longPoll = false)
{
    var timer = Stopwatch.StartNew();
    while (timer.Elapsed.TotalMinutes < 5)
    {
        var result = await Api("/status/" + key + (longPoll ? "?wait=1" : ""));
        if (result.TryGetProperty("error", out var message)) throw new Exception(message.GetString());
        if (result.TryGetProperty("ready", out var ready) && ready.GetBoolean()) return result;
        Require(result.GetProperty("progress").GetDouble() is >= 0 and <= 100, "Invalid progress");
        if (!longPoll) await Task.Delay(100);
    }
    throw new TimeoutException(key);
}

async Task<byte[]> Download(string path)
{
    byte[] full = await client.GetByteArrayAsync(path);
    foreach (var range in new[] { "32-63", "-17", full.Length + "-" })
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, path);
        request.Headers.Range = System.Net.Http.Headers.RangeHeaderValue.Parse("bytes=" + range);
        using var response = await client.SendAsync(request);
        if (range.EndsWith('-')) Require((int)response.StatusCode == 416, path);
        else
        {
            var segment = await response.Content.ReadAsByteArrayAsync();
            Require((int)response.StatusCode == 206 &&
                segment.SequenceEqual(range == "-17" ? full[^17..] : full[32..64]), "Incorrect bytes for " + path);
        }
    }
    return full;
}
