using System.Diagnostics;
using System.Globalization;
using System.Text.Json;
using Microsoft.Playwright;

string Option(string name, string fallback)
{
    int index = Array.IndexOf(args, "--" + name);
    return index < 0 ? fallback : args[index + 1];
}

int compareAt = Array.IndexOf(args, "--compare");
bool compare = compareAt >= 0;
bool wait = args.Contains("--wait"), reuse = args.Contains("--reuse");
var variants = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
if (compare)
{
    if (args.Contains("--host")) throw new ArgumentException("Choose --compare or --host.");
    foreach (string spec in args.Skip(compareAt + 1).TakeWhile(s => !s.StartsWith("--", StringComparison.Ordinal)))
    {
        string[] fields = spec.Split('=', 2);
        string name = fields[0].ToLowerInvariant();
        if (fields.Length != 2 || string.IsNullOrWhiteSpace(name) || name is "wait" or "reuse" ||
            !variants.TryAdd(name, Path.GetFullPath(fields[1])))
            throw new ArgumentException($"Expected a unique MODE=PATH after --compare. Got {spec}.");
    }
    if (variants.Count == 0) throw new ArgumentException("Supply --compare python=PATH dotnet=PATH rust=PATH.");
    if ((wait || reuse) && !variants.ContainsKey("release"))
        throw new ArgumentException("The --wait and --reuse variants require release=PATH.");
    if (wait) variants.Add("wait", variants["release"]);
    if (reuse) variants.Add("reuse", variants["release"]);
}
else
{
    if (wait || reuse) throw new ArgumentException("Use --compare release=PATH with --wait or --reuse.");
    variants.Add("rust", Path.GetFullPath(Option("host", "target/release/fretline.exe")));
}
foreach (string path in variants.Values)
    if (!File.Exists(path)) throw new FileNotFoundException("Build the selected host before measuring it.", path);
var models = Path.GetFullPath(Option("models", ".models"));
var output = Directory.CreateDirectory(Option("output", $".session/verify-{DateTime.Now:yyyyMMdd-HHmmss-ffffff}"));
int trials = int.Parse(Option("trials", compare ? "5" : "1"), CultureInfo.InvariantCulture);

if (trials < 1) throw new ArgumentOutOfRangeException(nameof(trials));
Console.WriteLine($"Evidence: {output.FullName}");
await using var log = new StreamWriter(File.Open(Path.Combine(output.FullName, "results.jsonl"), FileMode.CreateNew, FileAccess.Write, FileShare.Read));
using var playwright = await Playwright.CreateAsync();
await using var browser = await playwright.Chromium.LaunchAsync(new() { Channel = "chrome", Headless = true });
var fingerprints = new Dictionary<string,string>();
using var baseline = JsonDocument.Parse(File.ReadAllText("tests/Contracts/Fixtures/baseline.json"));
var reference = baseline.RootElement;
var modes = variants.Keys.ToArray();
// Rotate a balanced Latin square so every build runs in every slot once per cycle.
for (int i = 1; i <= trials; i++)
for (int slot = 0; slot < modes.Length; slot++)
{
    int offset = slot % 2 == 0 ? -slot / 2 : (slot + 1) / 2;
    if ((i - 1) / modes.Length % 2 == 1 && modes.Length % 2 == 1) offset = -offset;
    string mode = modes[(i - 1 + offset + modes.Length) % modes.Length];
    string host = variants[mode];
    bool repeat = reuse && mode is ("release" or "reuse");
    var session = output.CreateSubdirectory(Guid.NewGuid().ToString("N"));
    var metrics = new Dictionary<string, object> { ["trial"] = i, ["side"] = mode, ["order"] = slot + 1, ["chrome"] = browser.Version };
    try
    {
        foreach (string phase in new[] { "empty", "cached" })
        {
            var page = await browser.NewPageAsync(new() { ViewportSize = new() { Width = 1440, Height = 990 } });
            await page.AddInitScriptAsync(scriptPath: Path.Combine(AppContext.BaseDirectory, "probe.js"));
            var errors = new List<string>();
            page.PageError += (_, error) => errors.Add(error);
            page.Response += (_, response) =>
            {
                if (response.Status >= 400) errors.Add($"{response.Status} {response.Url}");
            };
            bool dll = host.EndsWith(".dll", StringComparison.OrdinalIgnoreCase);
            var info = new ProcessStartInfo(dll ? "dotnet" : host)
            {
                RedirectStandardInput = true, RedirectStandardOutput = true, UseShellExecute = false,
                CreateNoWindow = true,
                Environment =
                {
                    ["FRETLINE_PORT"] = "0", ["FRETLINE_MODELS"] = models,
                    ["FRETLINE_SESSION"] = session.FullName, ["FRETLINE_ASPIRE"] = "0"
                }
            };
            if (dll) info.ArgumentList.Add(host);
            if (mode == "python")
            {
                info.WorkingDirectory = Path.GetFullPath(Option("python-root", "."));
                info.ArgumentList.Add("-u");
                info.ArgumentList.Add("-c");
                info.ArgumentList.Add(ReferenceHost.Command);
            }
            else info.ArgumentList.Add("--parent");
            if (compare) info.Environment["FRETLINE_KEEP_MEGA"] = mode == "reuse" ? "1" : "0";
            var clock = Stopwatch.StartNew();
            using var process = Process.Start(info) ?? throw new InvalidOperationException("Host did not launch.");
            try
            {
                var url = await process.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromMinutes(3));
                if (!Uri.TryCreate(url, UriKind.Absolute, out var uri) || uri.Scheme != "http" || uri.Host != "127.0.0.1")
                    throw new InvalidOperationException($"Expected a loopback URL from the studio. Got {url}.");
                metrics[phase + "_listen_ms"] = clock.Elapsed.TotalMilliseconds;
                _ = process.StandardOutput.ReadToEndAsync();
                using var client = new HttpClient { BaseAddress = uri };
                await page.GotoAsync(mode == "wait" ? new Uri(uri, "/?wait=1").AbsoluteUri : url);
                await Workflow.Frame(page, Workflow.Rendered);
                metrics[phase + "_open_ms"] = clock.Elapsed.TotalMilliseconds;
                Console.WriteLine($"Trial {i}, {mode}, {phase} studio open in {clock.ElapsedMilliseconds} ms");
                await Workflow.CheckDemo(page, client, metrics);
                if (phase == "cached")
                {
                    await Workflow.Run(page, client, metrics, Path.Combine(session.FullName, "demo", "mix.wav"),
                        compare ? null : output.FullName, repeat);
                    if (!compare && i == 1) await Smoke.Run(page, output.FullName, errors);
                    string fingerprint = string.Join("/", new[] { "demo", "status", "capo", "keys", "device" }.Select(k => metrics[k]));
                    fingerprints.TryAdd(mode, fingerprint);
                    if (fingerprints[mode] != fingerprint) throw new InvalidDataException("Audio, tab or device changed across trials.");
                    if (compare) await ReferenceHost.Validate(client, session.FullName, reference, metrics);
                }
                if (errors.Count != 0) throw new InvalidDataException(string.Join(Environment.NewLine, errors));
            }
            catch
            {
                if (!page.IsClosed) await page.ScreenshotAsync(new() { Path = Path.Combine(output.FullName, "failed.png"), FullPage = true });
                throw;
            }
            finally
            {
                try { await page.CloseAsync(); }
                finally
                {
                    process.StandardInput.Close();
                    if (!process.WaitForExit(60_000))
                    {
                        process.Kill(entireProcessTree: true);
                        await process.WaitForExitAsync();
                    }
                }
            }
            if (process.ExitCode != 0) throw new InvalidOperationException($"Studio exited with {process.ExitCode}.");
        }
    }
    catch (Exception ex)
    {
        metrics["error"] = ex.Message;
        throw;
    }
    finally
    {
        await log.WriteLineAsync(JsonSerializer.Serialize(metrics));
        await log.FlushAsync();
        session.Delete(recursive: true);
    }
}
